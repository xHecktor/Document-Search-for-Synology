"""Find preview matches and map normalized characters back to the original text."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
import re
import unicodedata


_HYPHENS = "-‐‑‒–"
# PDFium uses U+FFFE for a hyphen suppressed at a line break.
_SPECIALS = re.compile(
    rf"[{_HYPHENS}][^\S\r\n]*[\r\n]+[^\S\r\n]*"
    r"|[\u00ad\ufffe]|(?:[^\S ]|  | [^\S ])\s*"
    r"|[^\s][\u0300-\u036f]+|[^\x00-\x7f]"
)
_REMOVED = frozenset("\u00ad\ufffe")
_LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"})


def _normalize(text):
    """Store offsets only where normalization changes the number of characters."""
    parts, positions, changes = [], [], []
    previous = shift = 0
    for part in _SPECIALS.finditer(text):
        start, end = part.span()
        parts.append(text[previous:start].lower())
        value = part[0]
        if value.isspace():
            folded = " "
        elif value in _REMOVED or value[0] in _HYPHENS and value[1:].isspace():
            folded = ""
        else:
            folded = unicodedata.normalize("NFC", value).translate(_LIGATURES).casefold()
        parts.append(folded)
        if len(folded) != len(value):
            positions.append(start - shift)
            shift += len(value) - len(folded)
            changes.append((end - shift, start, end, shift))
        previous = end
    parts.append(text[previous:].lower())
    return "".join(parts), positions, changes


def _source_offset(index, positions, changes, *, end=False):
    change = bisect_right(positions, index) - 1
    if change < 0:
        return index + int(end)
    limit, left, right, shift = changes[change]
    if index < limit:
        return right if end else left
    return index + shift + int(end)


def search_patterns(terms):
    patterns = {}
    for term in terms:
        word, _, _ = _normalize(term)
        word = word.strip()
        parts = []
        for index, character in enumerate(word):
            before = word[index - 1] if index else ""
            after = word[index + 1:index + 2]
            if character in _HYPHENS + " " and before.isalnum() and after.isalnum():
                parts.append(r"[-‐‑‒– ]?" if character in _HYPHENS else " ?")
            else:
                if before.isalnum() and character.isalnum():
                    parts.append(" ?")
                parts.append(re.escape(character))
        if parts:
            pattern = "".join(parts)
            if pattern not in patterns:
                patterns[pattern] = re.compile(pattern)
    return tuple(patterns.values())


def match_spans(text, patterns, limit=None):
    """Return original Python string spans in reading order, merging overlaps."""
    if not patterns:
        return []
    normalized, positions, changes = _normalize(text)
    spans = set()
    for pattern in patterns:
        for index, match in enumerate(pattern.finditer(normalized)):
            if limit is not None and index >= limit:
                break
            if match.start() < match.end():
                spans.add((_source_offset(match.start(), positions, changes),
                           _source_offset(match.end() - 1, positions, changes, end=True)))
    matches = []
    for start, end in sorted(spans, key=lambda span: (span[0], -span[1])):
        if not matches or start >= matches[-1][1]:
            matches.append((start, end))
        if len(matches) == limit:
            break
    return matches


def utf16_offsets(text):
    """Offsets for Qt text cursors, which index UTF-16 code units."""
    if not re.search(r'[\U00010000-\U0010ffff]', text):
        return range(len(text) + 1)
    offsets = [0]
    for character in text:
        offsets.append(offsets[-1] + (2 if ord(character) > 0xFFFF else 1))
    return offsets


@dataclass(frozen=True)
class MatchExcerpt:
    """Shared source text and offsets. Build only the excerpt currently displayed."""

    text: str
    spans: tuple[tuple[int, int], ...]
    active: int = 0
    pdf: bool = False

    def parts(self, context=1024):
        if not self.spans:
            return ((self.text, None),) if self.text else ()
        start, end = self.spans[self.active]
        left, right = max(0, start - context), min(len(self.text), end + context)
        parts = [("…", None)] if left else []
        first = max(0, bisect_left(self.spans, (left,)) - 1)
        for index in range(first, len(self.spans)):
            start, end = self.spans[index]
            if start >= right:
                break
            if end <= left:
                continue
            if start > left:
                parts.append((self.text[left:start], None))
            marker = "find_active" if index == self.active else "find_match"
            parts.append((self.text[max(start, left):min(end, right)], marker))
            left = end
        parts.append((self.text[left:right] + ("…" if right < len(self.text) else ""), None))
        if self.pdf:
            return tuple((value.replace("\ufffe", "-\n"), role) for value, role in parts)
        return tuple(parts)
