"""Draft NAS filters behind the chip row; replaces the hidden NasSearchPanel.

Pure state with a change signal. Search words live only in the search field;
this object holds hit type, conditions and the fields older saved searches
bring along (syntax, content_*, fixed terms), so their request stays identical.
"""

from dataclasses import replace

from PySide6.QtCore import QObject, Signal

from ..search.nas_query import NasQuery


class NasFilterState(QObject):
    changed = Signal()
    directory_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.base = NasQuery()
        self.kind = "all"
        self.extra_criteria = ()
        self.directory = {}
        self.known = {}
        self.active_editor = None
        self.instant = set()

    def values(self, text, mode, expand=False):
        return replace(
            self.base,
            text=text,
            mode=mode,
            expand=expand,
            kind=self.kind,
            extra_criteria=tuple(dict(item) for item in self.extra_criteria),
        )

    def restore(self, query):
        from ..search.criteria_migration import unified

        query = unified(query)
        self.base = query
        self.kind = query.kind
        from ..search.nas_query import thaw

        self.extra_criteria = tuple(thaw(item) for item in query.extra_criteria)
        self.instant = set()
        self.changed.emit()

    def reset(self):
        self.restore(NasQuery())

    def set_kind(self, kind):
        if kind not in ("all", "files", "directories") or kind == self.kind:
            return
        self.kind = kind
        self.changed.emit()

    def set_conditions(self, conditions):
        self.extra_criteria = tuple(dict(item) for item in conditions)
        self.changed.emit()

    def add(self, condition):
        self.set_conditions(self.extra_criteria + (dict(condition),))

    def replace_at(self, index, condition):
        items = list(self.extra_criteria)
        items[index] = dict(condition)
        self.set_conditions(items)

    def remove_at(self, index):
        items = list(self.extra_criteria)
        del items[index]
        self.set_conditions(items)

    def group(self, indices):
        """Join plain conditions into one OR group at the first position."""
        from ..search.criteria import MAX_GROUP

        indices = sorted(set(indices))
        items = list(self.extra_criteria)
        members = [dict(items[i]) for i in indices]
        if not 2 <= len(members) <= MAX_GROUP or any("group" in m for m in members):
            return False
        group = {"group": members}
        result = [item for i, item in enumerate(items) if i not in indices]
        result.insert(indices[0], group)
        self.set_conditions(result)
        return True

    def ungroup(self, index):
        from ..search.criteria import complement
        items = list(self.extra_criteria)
        members = [dict(m) for m in items[index].get("group", ())]
        if not members:
            return
        if items[index].get("negated"):
            members = [complement(member) for member in members]
        items[index : index + 1] = members
        self.set_conditions(items)

    def remove_key(self, key):
        """Remove a non-criterion summary item: kind, content_* or syntax."""
        if key == "kind":
            self.set_kind("all")
            return
        if key == "labels":
            self.base = replace(self.base, labels=(), label_match="any", where="ordinary" if self.base.where == "mydrive" else self.base.where)
        elif key == 'photos':
            self.base = replace(self.base, photos=False, photo_tag='', photo_place='', photo_person='',
                                photo_concept='', photo_album='', photo_rating=0, photo_favorite=False)
        elif key == "where":
            self.base = replace(self.base, where="everywhere")
        elif key == "syntax":
            self.base = replace(self.base, syntax="simple", legacy_text=None)
        elif key in ("content_all", "content_any", "content_none", "content_phrase"):
            self.base = replace(self.base, **{key: ""})
        elif key == "exact_terms":
            self.base = replace(self.base, exact_terms=())
        else:
            return
        self.changed.emit()

    def set_photos(self, **filters):
        self.base = replace(self.base, photos=True, **filters)
        self.changed.emit()

    def set_exact_terms(self, terms):
        self.base = replace(self.base, exact_terms=tuple(terms))
        self.changed.emit()
