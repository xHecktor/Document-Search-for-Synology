"""Pure one-level editor positions, never a persisted query or value snapshot.

Integers name existing editor widgets. Groups can contain only those leaf IDs;
the actual conditions and all input state stay in the widgets. Operations return
new positions atomically, or raise without touching the original structure.
"""

from dataclasses import dataclass, replace
from .criteria import MAX_GROUP

MAX_ROWS = 64


class StructureError(ValueError):
    pass


@dataclass(frozen=True)
class Group:
    key: int
    rows: tuple
    negated: bool = False
    explicit_negated: bool = False


def validate(entries):
    entries = tuple(entries)
    seen, count = set(), 0
    for entry in entries:
        key = entry.key if isinstance(entry, Group) else entry
        keys = (key, *entry.rows) if isinstance(entry, Group) else (key,)
        if isinstance(entry, Group) and not 2 <= len(entry.rows) <= MAX_GROUP:
            raise StructureError(f"Eine ODER-Gruppe braucht 2 bis {MAX_GROUP} Bedingungen.")
        if isinstance(entry, Group) and (type(entry.negated) is not bool or type(entry.explicit_negated) is not bool):
            raise StructureError("Ungültiger Gruppenausschluss.")
        for key in keys:
            if type(key) is not int or key <= 0 or key in seen:
                raise StructureError("Ungültige, doppelte oder verschachtelte Bedingung.")
            seen.add(key)
        count += len(entry.rows) if isinstance(entry, Group) else 1
    if count > MAX_ROWS:
        raise StructureError(f"Höchstens {MAX_ROWS} Bedingungen.")
    return entries


def locate(entries, key):
    for index, entry in enumerate(entries):
        if isinstance(entry, Group):
            if entry.key == key:
                return index, None
            if key in entry.rows:
                return index, entry.rows.index(key)
        elif entry == key:
            return index, None
    raise StructureError("Bedingung oder Gruppe nicht mehr vorhanden.")


def _slot(index, length):
    if type(index) is not int or not 0 <= index <= length:
        raise StructureError("Ungültige Zwischenspeicherposition.")


def remove(entries, key):
    entries = list(validate(entries))
    top, member = locate(entries, key)
    if member is None:
        entries.pop(top)
    else:
        group = entries[top]
        rows = tuple(row for row in group.rows if row != key)
        if len(rows) >= 2:
            entries[top] = replace(group, rows=rows)
        elif rows:
            if group.negated:
                raise StructureError("Die verbleibende Bedingung muss beim Auflösen ausgeschlossen bleiben.")
            entries[top] = rows[0]
        else:
            entries.pop(top)
    return validate(entries)


def insert(entries, entry, index, parent=None):
    entries = list(validate(entries))
    if parent is None:
        _slot(index, len(entries))
        entries.insert(index, entry)
    else:
        if isinstance(entry, Group):
            raise StructureError("ODER-Gruppen lassen sich nicht verschachteln.")
        top, member = locate(entries, parent)
        group = entries[top]
        if member is not None or not isinstance(group, Group):
            raise StructureError("Zwischenspeicher nur in einer vorhandenen ODER-Gruppe.")
        _slot(index, len(group.rows))
        entries[top] = replace(group, rows=group.rows[:index] + (entry,) + group.rows[index:])
    return validate(entries)


def move(entries, key, index, parent=None):
    """Insert before a slot in the *current* positions (before source removal)."""
    entries = validate(entries)
    top, member = locate(entries, key)
    source = entries[top]
    item = source if member is None else key
    if parent is not None:
        target, target_member = locate(entries, parent)
        group = entries[target]
        if target_member is not None or not isinstance(group, Group):
            raise StructureError("Zwischenspeicher nur in einer vorhandenen ODER-Gruppe.")
        if isinstance(item, Group):
            raise StructureError("ODER-Gruppen lassen sich nicht verschachteln.")
        _slot(index, len(group.rows))
        if member is not None and source.key == parent:
            rows = list(source.rows)
            rows.pop(member)
            rows.insert(index - (member < index), key)
            changed = list(entries)
            changed[top] = replace(source, rows=tuple(rows))
            return validate(changed)
        if len(group.rows) >= MAX_GROUP:
            raise StructureError(f"Eine ODER-Gruppe hat höchstens {MAX_GROUP} Bedingungen.")
    else:
        _slot(index, len(entries))
        index -= member is None and top < index
    return insert(remove(entries, key), item, index, parent)


def group(entries, keys, group_key):
    entries = validate(entries)
    keys = set(keys)
    if not 2 <= len(keys) <= MAX_GROUP:
        raise StructureError(f"Zum Gruppieren 2 bis {MAX_GROUP} Bedingungen markieren.")
    positions = [locate(entries, key) for key in keys]
    if any(member is not None or isinstance(entries[top], Group) for top, member in positions):
        raise StructureError("Nur normale Bedingungen der UND-Ebene gemeinsam gruppieren.")
    first = min(top for top, _ in positions)
    members = tuple(entry for entry in entries if type(entry) is int and entry in keys)
    result = []
    for index, entry in enumerate(entries):
        if index == first:
            result.append(Group(group_key, members))
        if isinstance(entry, Group) or entry not in keys:
            result.append(entry)
    return validate(result)


def dissolve(entries, key):
    entries = validate(entries)
    top, member = locate(entries, key)
    entry = entries[top]
    if member is not None or not isinstance(entry, Group):
        raise StructureError("Nur eine vorhandene ODER-Gruppe lässt sich auflösen.")
    if entry.negated:
        raise StructureError("Beim Auflösen einer ausgeschlossenen Gruppe müssen ihre Bedingungen negiert werden.")
    return validate(entries[:top] + entry.rows + entries[top+1:])
