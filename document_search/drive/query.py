"""Drive-only translation and bounded set algebra. Finder encoding is untouched."""
from PySide6.QtCore import QObject
from dataclasses import dataclass, replace
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import json
import re
from .api import DriveResult
from ..errors import ConfigurationError
from ..search.criteria import FIELDS, encode, field_name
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


def translate(query, directory=None):
    query = unified(query)
    warnings, unsupported = [], []
    text = getattr(query, 'search_text', query.text)
    tree = text_tree(text, warnings, legacy=getattr(query, 'legacy_text', None) is not None)
    if re.search(r"(?<!\\):", text):
        unsupported.append(DriveQueryTexts.tr("search field expression with a colon"))
    if any((query.content_all, query.content_any, query.content_none, query.content_phrase)):
        unsupported.append(DriveQueryTexts.tr("older separate content conditions"))
    def condition(row):
        if "group" in row:
            if row.get("negated"):
                unsupported.append(DriveQueryTexts.tr("excluded NAS group"))
                return ("leaf", {})
            return ("or", *(condition(dict(member)) for member in row["group"]))
        field, operator, value = row["field"], row["operator"], row["value"]
        def unsupported_row():
            unsupported.append(field_name(field))
            return ("leaf", {})
        if field not in SUPPORTED or operator == "not_between":
            return unsupported_row()
        if operator == "is_not":
            positive_row = dict(row, operator="exact" if field == "SYNOMDExtension" else "synology")
            return ("not", condition(positive_row))
        if field == "SYNOMDExtension":
            if operator == "synology":
                kinds = dict(dir="folder", file="file", document="document", image="image", audio="audio", video="video")
                if value in kinds:
                    return ("leaf", dict(file_type=kinds[value]))
                if value.startswith("type:"):
                    value = value[5:]
                else:
                    return unsupported_row()
            elif operator != "exact":
                return unsupported_row()
            endings = list(dict.fromkeys(v.lstrip(".").casefold() for v in re.split(r"[,;\s]+", value) if v))
            choices = tuple(("leaf", dict(file_type="custom", custom_file_type=ending)) for ending in endings)
            return choices[0] if len(choices) == 1 else ("or", *choices)
        if field == "SYNOMDOwnerUserID":
            if operator not in {"exact", "synology"}:
                return unsupported_row()
            users = (directory or {}).get("users", ())
            users = [user if isinstance(user, dict) else dict(name=user[0], uid=user[1]) for user in users]
            names = {str(user.get("name")) for user in users if str(user.get("uid")) == value and user.get("name")}
            if len(names) != 1:
                return unsupported_row()
            return ("leaf", dict(owner="custom", custom_owner=dict(type="user", name=names.pop())))
        wire = encode(row)
        match = re.fullmatch(r"\[([0-9.*]+) TO ([0-9.*]+)\]", wire.get("value", ""))
        if not match:
            return unsupported_row()
        result = {}
        if field == "SYNOMDFSSize":
            lower, upper = "min_size", "max_size"
        else:
            warnings.append(DriveQueryTexts.tr("Folders: the Drive index can differ from the displayed date"))
            result["time"] = "created_time" if field == "SYNOMDFSCreationDate" else "modified_time"
            lower, upper = "start_date", "end_date"
        for key, number, rounding in ((lower, match[1], ROUND_CEILING), (upper, match[2], ROUND_FLOOR)):
            if number != "*":
                result[key] = int(Decimal(number).to_integral_value(rounding=rounding))
        if field != "SYNOMDFSSize":
            result.setdefault("start_date", 0)
            result.setdefault("end_date", 2147483647)
        return ("leaf", result)
    conditions = [condition(thaw(row)) for row in query.extra_criteria]
    if query.kind != "all":
        conditions.append(("leaf", dict(file_type="folder" if query.kind == "directories" else "file")))
    return Translation(tree, tuple(conditions), tuple(dict.fromkeys(unsupported)), tuple(dict.fromkeys(warnings)))


def execute(api, translation, base, *, max_hits=None, progress=None, max_requests=100, stop=None):
    if translation.unsupported:
        return DriveResult((), False, DriveQueryTexts.tr("The “%1” filters are unavailable in Drive, results hidden").replace("%1", ", ".join(translation.unsupported)))
    cache, reasons, codes, kinds = {}, [], [], []
    def fetch(keyword, filters):
        values = dict(base, **filters, keyword=keyword)
        key = json.dumps(values, sort_keys=True, ensure_ascii=False)
        if key not in cache:
            result = api.search_pages(values, max_hits=max_hits, progress=progress if direct else None, stop=stop)
            if not result.complete:
                reasons.append(result.reason)
                codes.append(result.code)
                kinds.append(result.kind)
            cache[key] = {hit.doc_id: hit for hit in result.hits}
        return cache[key]
    def intersect(left, right):
        return {key: value for key, value in left.items() if key in right}
    def eval_text(tree, filters, anchor=""):
        if not has_not(tree):
            return fetch(combine_text(anchor, positive(tree) or ""), filters)
        if tree[0] == "not":
            left = fetch(anchor, filters)
            right = eval_text(tree[1], filters, anchor)
            return {key: value for key, value in left.items() if key not in right}
        if tree[0] == "and":
            narrowed = combine_text(anchor, positive(tree) or "")
            return intersect(eval_text(tree[1], filters, narrowed), eval_text(tree[2], filters, narrowed))
        return eval_text(tree[1], filters, anchor) | eval_text(tree[2], filters, anchor)
    def eval_conditions(remaining, filters):
        if not remaining:
            return eval_text(translation.tree, filters)
        node, *tail = remaining
        if node[0] == "leaf":
            # Conflicting dimensions need intersection, never overwrite a filter.
            if any(k in filters and filters[k] != v for k, v in node[1].items()):
                return intersect(eval_conditions(tail, filters), eval_conditions(tail, dict(filters, **node[1])))
            return eval_conditions(tail, dict(filters, **node[1]))
        if node[0] == "not":
            left = eval_conditions(tail, filters)
            right = eval_conditions([node[1], *tail], filters)
            return {key: value for key, value in left.items() if key not in right}
        result = {}
        for member in node[1:]:
            result.update(eval_conditions([member, *tail], filters))
        return result
    direct = not has_not(translation.tree) and all(node[0] == "leaf" for node in translation.conditions)
    combined = {}
    for node in translation.conditions:
        if node[0] == "leaf":
            direct = direct and not any(k in combined and combined[k] != v for k, v in node[1].items())
            combined.update(node[1])
    with api.request_budget(max_requests):
        rows = eval_conditions(list(translation.conditions), {})
    hits = tuple(rows.values())
    if max_hits is not None and len(hits) > max_hits:
        reasons.append(DriveQueryTexts.tr("result limit reached, narrow the search"))
        hits = hits[:max_hits]
    return DriveResult(hits, not reasons, "; ".join(dict.fromkeys(reasons)), next((code for code in codes if code is not None), None),
                       next((kind for kind in kinds if kind), ""))
