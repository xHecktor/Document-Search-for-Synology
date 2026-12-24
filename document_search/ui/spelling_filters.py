"""Result filter "Spelling" for spellings in filenames and in content.

"as searched", below it the group rows "in filenames" (spellings of the search word) and "in content"
(kinds that were found) as in the Photos section (``FacetChoices(group_rows=True, tristate=True)``):
a check mark on the group selects all entries below it. All check marks of the section count as "or".
A group only with findings, the section only when one of the two finds something; collapsed with
"searching …" while the search runs.
"""
from PySide6.QtCore import QObject, Qt, Signal

from .facet_choices import FacetChoices
from .kit import Section


class SpellingFilterTexts(QObject):
    pass


# Keys of the rows; the labels are built in the interface language when shown.
AS_SEARCHED = 'as_searched'
NAME, CONTENT = 'name', 'content'
CONTENT_PREFIX = 'content:'  # as results_filter_proxy.CONTENT_PREFIX


def title():
    return SpellingFilterTexts.tr('Spelling')


def group_label(key):
    """Group rows: spellings in filenames and kinds found in content."""
    return {NAME: SpellingFilterTexts.tr('in filenames'), CONTENT: SpellingFilterTexts.tr('in content')}[key]


def kind_label(kind):
    """Kind of a spelling found in content (``content_spellings``), in the interface language."""
    from ..search import content_spellings as spellings

    labels = {
        spellings.SPLIT: SpellingFilterTexts.tr('split'),
        spellings.LINE_END: SpellingFilterTexts.tr('split at end of line'),
        spellings.STORED: SpellingFilterTexts.tr('umlaut stored differently'),
        spellings.LIGATURE: SpellingFilterTexts.tr('ligature'),
        spellings.L_FOR_I: SpellingFilterTexts.tr('l instead of i'),
        spellings.I_FOR_L: SpellingFilterTexts.tr('i instead of l'),
    }
    for umlaut in spellings.SPELLED:
        for written in (spellings.SPELLED[umlaut], spellings.BASE_LETTER[umlaut]):
            #: Kind of spelling: %1 is written in place of the umlaut %2, as in "ae instead of ä".
            labels[f'{written} instead of {umlaut}'] = SpellingFilterTexts.tr('%1 instead of %2').replace(
                '%1', written).replace('%2', umlaut)
    return labels.get(kind, kind)


def key_label(key):
    """Label of a row: "as searched", a spelling from file names (the word itself) or a kind in content."""
    if key == AS_SEARCHED:
        return SpellingFilterTexts.tr('as searched')
    if key.startswith(CONTENT_PREFIX):
        return kind_label(key[len(CONTENT_PREFIX):])
    return key


def known_keys():
    """Keys whose label is interface text (spellings from file names are the words themselves)."""
    from ..search import content_spellings as spellings

    return (AS_SEARCHED, *(CONTENT_PREFIX + kind for kind in (*spellings.kind_order(), spellings.LINE_END)))


def keys_for_labels(labels):
    """Keys for row labels as a test plan names them in German (test run); other labels stay as they are."""
    from ..i18n import in_german

    german = in_german(lambda: {key_label(key): key for key in known_keys()}, SpellingFilterTexts)
    return [german.get(label, label) for label in labels]


def group_keys_for_labels(labels):
    """Keys of group rows a test plan names in German (test run)."""
    from ..i18n import in_german

    german = in_german(lambda: {group_label(key): key for key in (NAME, CONTENT)}, SpellingFilterTexts)
    return [german.get(label, label) for label in labels]


def german_title():
    """The section title in German, as test plans name it (test run)."""
    from ..i18n import in_german

    return in_german(title, SpellingFilterTexts)


def group_row(choices, key):
    return choices.entries[key].layout().itemAt(0).widget()


class SpellingFilters(QObject):
    """ "Spelling" section: ``section`` belongs in the sidebar; ``changed`` reports the check marks
    (keys: ``as_searched``, a spelling from filenames, ``content:<kind>``)."""
    changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.section = Section(title(), flat=True, collapsible=True, expanded=True, summary_wrap=True)
        self.plain = FacetChoices(search_label=SpellingFilterTexts.tr('Spellings'), label_captions=True)
        self.groups = FacetChoices(expandable=True, tristate=True, group_rows=True)
        self.members = {NAME: FacetChoices(search_label=SpellingFilterTexts.tr('Spellings in filenames'),
                                           label_captions=True),
                        CONTENT: FacetChoices(search_label=SpellingFilterTexts.tr('Spellings in content'),
                                              label_captions=True)}
        self.section.add(self.plain)
        self.section.add(self.groups)
        self.groups.sync({}, order=(NAME, CONTENT), labels=self.group_labels_shown())
        for key, choices in self.members.items():
            self.groups.bodies[key].layout().addWidget(choices)
            row = group_row(self.groups, key)
            row.set_expanded(True)
            row.checkbox.clicked.connect(lambda _checked=False, key=key: self.choose_group(key))
            choices.changed.connect(self.emit_changed)
        self.plain.changed.connect(self.emit_changed)
        self.labels = {}
        self.section.hide()

    # Display ------------------------------------------------------------------------
    def show(self, summary, counts):
        """``summary`` ``None``: no section; text: collapsed with the text; empty: numbers per row.
        ``counts``: ``dict(plain=…, name=…, content=…, order=…)`` with ``{key: number}``."""
        section = self.section
        if summary is None or summary:
            self.sync({})
            if summary is None:
                section.hide()
                return
            section.show()
            section.set_summary(summary)
            section.set_expanded(False)
            return
        section.show()
        section.set_summary('')
        self.sync(counts)
        section.set_expanded(True)

    def sync(self, counts):
        selected = set(self.checked_values())
        plain = counts.get('plain', {})
        self.labels = {key: key_label(key) for part in ('plain', NAME, CONTENT) for key in counts.get(part, {})}
        self.plain.sync(plain, tuple(key for key in selected if key in plain), labels=self.labels, order=tuple(plain))
        totals = {}
        for key, choices in self.members.items():
            values = counts.get(key, {})
            order = counts.get('order', {}).get(key) or sorted(values, key=lambda item: (-values[item], item))
            choices.sync(values, tuple(item for item in selected if item in values), labels=self.labels,
                         order=tuple(order))
            if values:
                totals[key] = sum(values.values())
        blocked = self.groups.blockSignals(True)
        self.groups.sync(totals, (), labels=self.group_labels_shown(), order=(NAME, CONTENT), update_selection=False)
        self.groups.blockSignals(blocked)
        self.update_group_states()

    @staticmethod
    def group_labels_shown():
        return {key: group_label(key) for key in (NAME, CONTENT)}

    def update_group_states(self):
        for key, choices in self.members.items():
            if key not in self.groups.entries:
                continue
            box = group_row(self.groups, key).checkbox
            available = set(choices.available)
            checked = set(choices.checked_values()) & available
            state = (Qt.CheckState.Checked if available and checked == available
                     else Qt.CheckState.PartiallyChecked if checked else Qt.CheckState.Unchecked)
            if box.checkState() != state:
                blocked = box.blockSignals(True)
                box.setTristate(True)
                box.setCheckState(state)
                box.blockSignals(blocked)

    # Check marks ------------------------------------------------------------------------
    def choose_group(self, key):
        """Click on "in filenames" or "in content": select all entries, or clear them when all are selected."""
        choices = self.members[key]
        available = [item for item in choices.checkboxes if item in choices.available]
        clear = bool(available) and all(choices.checkboxes[item].isChecked() for item in available)
        for item in available:
            box = choices.checkboxes[item]
            if box.isChecked() == clear:
                blocked = box.blockSignals(True)
                box.setChecked(not clear)
                box.blockSignals(blocked)
        self.emit_changed()

    def emit_changed(self):
        self.update_group_states()
        self.changed.emit(self.checked_values())

    def all_choices(self):
        return (self.plain, *self.members.values())

    def checked_values(self):
        return tuple(key for choices in self.all_choices() for key in choices.checked_values()
                     if key in choices.available)

    def clear(self):
        for choices in self.all_choices():
            choices.sync({}, ())
        self.update_group_states()

    # Test run -----------------------------------------------------------------------------------
    def label(self, key):
        return self.labels.get(key, key)

    def counts_by_key(self):
        """``{key: number}`` of all visible entries (without group rows)."""
        return {key: int(choices.numbers[key].text()) for choices in self.all_choices()
                for key in choices.checkboxes if key in choices.available}

    def group_keys(self):
        """Visible group rows (``name``, ``content``)."""
        return [key for key in (NAME, CONTENT) if key in self.groups.available]

    def set_checked_keys(self, keys):
        """Check exactly the rows with these keys (like one click per row)."""
        keys = set(keys)
        for choices in self.all_choices():
            for key, box in choices.checkboxes.items():
                wanted = key in choices.available and key in keys
                if box.isChecked() != wanted:
                    box.setChecked(wanted)
