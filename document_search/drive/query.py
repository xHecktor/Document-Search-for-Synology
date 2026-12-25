"""Drive-only translation and bounded set algebra. Finder encoding is untouched."""
from PySide6.QtCore import QObject
from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import json
import re
from .api import DriveResult
from ..search.criteria import encode, field_name
from ..search.nas_query import thaw
from ..search.criteria_migration import unified
from ..search.expression import Group, Phrase, Word, parse_expression
from ..search.query import compile_word

class DriveQueryTexts(QObject):
    pass


SUPPORTED = {"SYNOMDExtension", "SYNOMDFSSize", "SYNOMDFSCreationDate", "SYNOMDContentModificationDate", "SYNOMDOwnerUserID"}


def text_tree(text, warnings, *, legacy=False):
    def convert(node):
        if node is None:
            return ("word", "")
        if isinstance(node, Word):
            return ("word", compile_word(node))
        if isinstance(node, Phrase):
            words = node.value.split()
            if len(words) > 1:
                warnings.append(DriveQueryTexts.tr("Phrase not exact in Drive, searched as words with AND"))
            words = [re.sub(r'([()!"&|+\-])', r'\\\1', word) for word in words]
            return ("word", "(" + " AND ".join(words) + ")")
        if isinstance(node, Group):
            return convert(node.child)
        head, *rest = node.arguments
        tree = convert(head)
        if node.operator == "NOT":
            return ("not", tree)
        for argument in rest:
            tree = (node.operator.lower(), tree, convert(argument))
        return tree

    return convert(parse_expression(text, legacy=legacy).require_valid().root)


def positive(tree):
    if tree[0] == "word":
        return tree[1]
    if tree[0] == "not":
        return None
    left, right = positive(tree[1]), positive(tree[2])
    if tree[0] == "or" and (left is None or right is None):
        return None
    if left is None:
        return right
    if right is None:
        return left
    return combine_text(left, right, tree[0])


def combine_text(left, right, operator="and"):
    if left == right:
        return left
    if not left or not right:
        return (left or right) if operator == "and" else ""
    return f'({left} {"AND" if operator == "and" else "OR"} {right})'


def has_not(tree):
    return tree[0] == "not" or tree[0] in {"and", "or"} and (has_not(tree[1]) or has_not(tree[2]))


@dataclass(frozen=True)
class Translation:
    tree: tuple
    conditions: tuple
    unsupported: tuple = ()
    warnings: tuple = ()


def _extension(operator, value):
    if operator == "synology":
        kinds = dict(dir="folder", file="file", document="document", image="image", audio="audio", video="video")
        if value in kinds:
            return ("leaf", dict(file_type=kinds[value]))
        if not value.startswith("type:"):
            return None
        value = value[5:]
    elif operator != "exact":
        return None
    endings = list(dict.fromkeys(v.lstrip(".").casefold() for v in re.split(r"[,;\s]+", value) if v))
    choices = tuple(("leaf", dict(file_type="custom", custom_file_type=ending)) for ending in endings)
    return choices[0] if len(choices) == 1 else ("or", *choices)


def _owner(operator, value, directory):
    if operator not in {"exact", "synology"}:
        return None
    users = (directory or {}).get("users", ())
    users = [user if isinstance(user, dict) else dict(name=user[0], uid=user[1]) for user in users]
    names = {str(user.get("name")) for user in users if str(user.get("uid")) == value and user.get("name")}
    if len(names) != 1:
        return None
    return ("leaf", dict(owner="custom", custom_owner=dict(type="user", name=names.pop())))


def _interval(row, warnings):
    match = re.fullmatch(r"\[([0-9.*]+) TO ([0-9.*]+)\]", encode(row).get("value", ""))
    if not match:
        return None
    if row["field"] == "SYNOMDFSSize":
        result, lower, upper = {}, "min_size", "max_size"
    else:
        warnings.append(DriveQueryTexts.tr("Folders: the Drive index can differ from the displayed date"))
        result = dict(time="created_time" if row["field"] == "SYNOMDFSCreationDate" else "modified_time")
        lower, upper = "start_date", "end_date"
    for key, number, rounding in ((lower, match[1], ROUND_CEILING), (upper, match[2], ROUND_FLOOR)):
        if number != "*":
            result[key] = int(Decimal(number).to_integral_value(rounding=rounding))
    if "time" in result:
        result.setdefault("start_date", 0)
        result.setdefault("end_date", 2147483647)
    return ("leaf", result)


def _condition(row, directory, unsupported, warnings):
    """The tree of one condition; what Drive does not know is named in ``unsupported`` and stays empty."""
    if "group" in row:
        if row.get("negated"):
            unsupported.append(DriveQueryTexts.tr("excluded NAS group"))
            return ("leaf", {})
        return ("or", *(_condition(dict(member), directory, unsupported, warnings) for member in row["group"]))
    field, operator = row["field"], row["operator"]
    result = None
    if field not in SUPPORTED or operator == "not_between":
        pass
    elif operator == "is_not":
        positive_row = dict(row, operator="exact" if field == "SYNOMDExtension" else "synology")
        result = ("not", _condition(positive_row, directory, unsupported, warnings))
    elif field == "SYNOMDExtension":
        result = _extension(operator, row["value"])
    elif field == "SYNOMDOwnerUserID":
        result = _owner(operator, row["value"], directory)
    else:
        result = _interval(row, warnings)
    if result is None:
        unsupported.append(field_name(field))
        return ("leaf", {})
    return result


def translate(query, directory=None):
    query = unified(query)
    warnings, unsupported = [], []
    text = getattr(query, 'search_text', query.text)
    tree = text_tree(text, warnings, legacy=getattr(query, 'legacy_text', None) is not None)
    if re.search(r"(?<!\\):", text):
        unsupported.append(DriveQueryTexts.tr("search field expression with a colon"))
    if any((query.content_all, query.content_any, query.content_none, query.content_phrase)):
        unsupported.append(DriveQueryTexts.tr("older separate content conditions"))
    conditions = [_condition(thaw(row), directory, unsupported, warnings) for row in query.extra_criteria]
    if query.kind != "all":
        conditions.append(("leaf", dict(file_type="folder" if query.kind == "directories" else "file")))
    return Translation(tree, tuple(conditions), tuple(dict.fromkeys(unsupported)), tuple(dict.fromkeys(warnings)))


class _Algebra:
    """Answer a tree of words and conditions with as few requests as possible; equal ones are sent once."""

    def __init__(self, api, base, options):
        self.api, self.base, self.options = api, base, options
        self.answers, self.failures = {}, []

    def fetch(self, keyword, filters):
        values = dict(self.base, **filters, keyword=keyword)
        key = json.dumps(values, sort_keys=True, ensure_ascii=False)
        if key not in self.answers:
            result = self.api.search_pages(values, **self.options)
            if not result.complete:
                self.failures.append(result)
            self.answers[key] = {hit.doc_id: hit for hit in result.hits}
        return self.answers[key]

    def text(self, tree, filters, anchor=""):
        """``anchor`` holds the words that every result needs; an exclusion is taken away from them."""
        if not has_not(tree):
            return self.fetch(combine_text(anchor, positive(tree) or ""), filters)
        if tree[0] == "not":
            return _without(self.fetch(anchor, filters), self.text(tree[1], filters, anchor))
        if tree[0] == "and":
            narrowed = combine_text(anchor, positive(tree) or "")
            return _common(self.text(tree[1], filters, narrowed), self.text(tree[2], filters, narrowed))
        return self.text(tree[1], filters, anchor) | self.text(tree[2], filters, anchor)

    def conditions(self, tree, remaining, filters):
        if not remaining:
            return self.text(tree, filters)
        (kind, *members), *tail = remaining
        if kind == "leaf":
            more = dict(filters, **members[0])
            # Conflicting dimensions need intersection, never overwrite a filter.
            if _conflicts(filters, members[0]):
                return _common(self.conditions(tree, tail, filters), self.conditions(tree, tail, more))
            return self.conditions(tree, tail, more)
        if kind == "not":
            return _without(self.conditions(tree, tail, filters), self.conditions(tree, [*members, *tail], filters))
        result = {}
        for member in members:
            result.update(self.conditions(tree, [member, *tail], filters))
        return result


def _common(left, right):
    return {key: value for key, value in left.items() if key in right}


def _without(left, right):
    return {key: value for key, value in left.items() if key not in right}


def _conflicts(filters, more):
    return any(key in filters and filters[key] != value for key, value in more.items())


def _is_single_request(translation):
    if has_not(translation.tree):
        return False
    combined = {}
    for kind, *members in translation.conditions:
        if kind != "leaf" or _conflicts(combined, members[0]):
            return False
        combined.update(members[0])
    return True


def execute(api, translation, base, *, max_hits=None, progress=None, max_requests=100, stop=None):
    if translation.unsupported:
        return DriveResult((), False, DriveQueryTexts.tr("The “%1” filters are unavailable in Drive, results hidden").replace("%1", ", ".join(translation.unsupported)))
    # Pages can only be shown early if nothing is taken away from them afterwards.
    algebra = _Algebra(api, base, dict(max_hits=max_hits, stop=stop,
                                       progress=progress if _is_single_request(translation) else None))
    with api.request_budget(max_requests):
        hits = tuple(algebra.conditions(translation.tree, list(translation.conditions), {}).values())
    reasons = [failure.reason for failure in algebra.failures]
    if max_hits is not None and len(hits) > max_hits:
        reasons.append(DriveQueryTexts.tr("result limit reached, narrow the search"))
        hits = hits[:max_hits]
    return DriveResult(hits, not reasons, "; ".join(dict.fromkeys(reasons)),
                       next((failure.code for failure in algebra.failures if failure.code is not None), None),
                       next((failure.kind for failure in algebra.failures if failure.kind), ""))
