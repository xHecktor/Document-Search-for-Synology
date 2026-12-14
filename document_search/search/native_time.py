"""Own re-implementation of Universal Search's client-side keyword rewriting.

Universal Search does not send the typed text unchanged. Before every file search
its frontend (observed in Finder.js 1.9.0, verified live with the browser audit):

1. strips leading ``*`` from every space-separated word and drops empty words,
2. replaces the first ``:`` with a space,
3. runs a date parser (a "chrono" casual parser plus a 4-digit year parser) and
   moves each recognised date expression from the keyword into an OR-compound
   criterion: modification, creation or last-used date inside the range, or the
   expression text in the file name.

Only the expression families listed in ``SUPPORTED`` are reproduced. Everything
else is sent unchanged; the browser audit reports any remaining difference.
Times are interpreted in the local time zone of this computer, as in the browser.
Application requests protect explicit phrases, wildcard tokens and filename
field groups. The historical native rewrite remains available for browser audits.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
import re

from PySide6.QtCore import QObject

from .expression import Date, ExpressionError, Span, parse_expression


class NativeTimeTexts(QObject):
    pass

SUPPORTED = (
    "four_digit_year",
    "year_range",
    "casual_day",
    "year_month_day",
    "month_day_year",
    "month_name_year",
    "weekday",
    "time_ago",
    "merged_date_range",
)

# One example per supported family, shown and inserted by the search help.
# tests/test_native_time.py checks that every example is recognised.
# Example and meaning for the search help; the meaning is called when shown.
EXAMPLES = {
    "four_digit_year": ("2024", lambda: NativeTimeTexts.tr("a year")),
    "year_range": ("2019-2021", lambda: NativeTimeTexts.tr("several years")),
    "casual_day": ("yesterday", lambda: NativeTimeTexts.tr("today, yesterday, tomorrow")),
    "year_month_day": ("2024/05/03", lambda: NativeTimeTexts.tr("day as year/month/day")),
    "month_day_year": ("05/03/2024", lambda: NativeTimeTexts.tr("day as month/day/year")),
    "month_name_year": ("March 2024", lambda: NativeTimeTexts.tr("first day of a month")),
    "weekday": ("monday", lambda: NativeTimeTexts.tr("nearest weekday")),
    "time_ago": ("3 days ago", lambda: NativeTimeTexts.tr("days, weeks, months, hours ago")),
    "merged_date_range": ("today to tomorrow", lambda: NativeTimeTexts.tr("period between two dates")),
}
# Not recognised by the native parser; the help names them so nobody relies on them.
NOT_RECOGNISED = ("last week", "gestern")

MAX_TIMESTAMP = 2147483647
DATE_FIELDS = (
    "SYNOMDContentModificationDate",
    "SYNOMDFSCreationDate",
    "SYNOMDLastUsedDate",
)
# A rewrite that leaves a dangling or doubled && / || is not applied (native rule).
_ERROR_PATTERN = re.compile(r"(\|\||&&)\s*$|^\s*(\|\||&&)|(\|\||&&)\s*(\|\||&&)")
_FILENAME_GROUP = re.compile(r'(?<![\w\\])SYNOMDSearchFileName:\([^()"]+\)')
_YEAR = re.compile(
    r"(?:\W|^)(([0-9]{4})\s*(?:(?:-|~|to)\s*([0-9]{4}))?)(?:\W|$)",
    re.IGNORECASE | re.ASCII,
)
_CASUAL = re.compile(
    r"(\W|^)(now|today|tonight|last\s*night|(?:tomorrow|tmr|yesterday)\s*|tomorrow|tmr|yesterday)(?=\W|$)",
    re.IGNORECASE | re.ASCII,
)
_YMD = re.compile(
    r"(\W|^)([0-9]{4})[\-./]([0-9]{1,2})[\-./]([0-9]{1,2})(?=\W|$)",
    re.IGNORECASE | re.ASCII,
)
# "~" verified live: "2024/01/01~2024/12/31" became one range.
_RANGE_GAP = re.compile(r"^\s*(to|-|~)\s*$", re.IGNORECASE)
_MDY = re.compile(
    r"(\W|^)([0-1]?[0-9])[\-./]([0-3]?[0-9])[\-./]([0-9]{4})(?=\W|$)",
    re.IGNORECASE | re.ASCII,
)
_MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9, "october": 10,
    "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}
_MONTH_YEAR = re.compile(
    r"(\W|^)(("
    + "|".join(sorted(_MONTHS, key=len, reverse=True))
    + r")\.?(?:\s*,?\s*([0-9]{4}))?)(?=\W|$)",
    re.IGNORECASE | re.ASCII,
)
_WEEKDAYS = {
    "sunday": 6, "sun": 6, "monday": 0, "mon": 0, "tuesday": 1, "tues": 1,
    "tue": 1, "wednesday": 2, "wed": 2, "thursday": 3, "thurs": 3, "thur": 3,
    "thu": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5,
}
_WEEKDAY = re.compile(
    r"(\W|^)(" + "|".join(sorted(_WEEKDAYS, key=len, reverse=True)) + r")(?=\W|$)",
    re.IGNORECASE | re.ASCII,
)
_NUMBERS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
_AGO = re.compile(
    r"(\W|^)(([0-9]+|an?|one|two|three|four|five|six|seven|eight|nine|ten)\s*"
    r"(seconds?|secs?|minutes?|mins?|hours?|days?|weeks?|months?|years?)\s*"
    r"(?:ago|before|earlier))(?=\W|$)",
    re.IGNORECASE | re.ASCII,
)
_PARTS = ("year", "month", "day", "hour", "minute", "second")


@dataclass
class _Moment:
    known: dict
    implied: dict = field(default_factory=dict)

    def imply(self, part, value):
        if part not in self.known:
            self.implied[part] = value

    def get(self, part):
        return self.known.get(part, self.implied.get(part))

    def clone(self):
        return _Moment(dict(self.known), dict(self.implied))

    def timestamp(self):
        values = [self.get(p) for p in _PARTS]
        return int(round(datetime(*values).timestamp()))


@dataclass
class _Result:
    index: int
    text: str
    start: _Moment
    end: _Moment | None = None


def _day(moment_date, now):
    # Unknown time parts default to noon, as in the reference parser.
    return _Moment(
        dict(year=moment_date.year, month=moment_date.month, day=moment_date.day),
        dict(hour=12, minute=0, second=0),
    )


def _execute(pattern, extract, text, now):
    """Like the reference parser: each new search starts on the remaining substring,
    so ``^`` can match right after a previous result."""
    results, offset = [], 0
    while offset <= len(text):
        match = pattern.search(text[offset:])
        if not match:
            break
        result = extract(match, now)
        if result:
            result.index += offset
            results.append(result)
            next_offset = result.index + len(result.text)
        else:
            next_offset = offset + match.start() + 1
        offset = max(next_offset, offset + 1)
    return results


def _year(match, now):
    start, end = match.group(2), match.group(3)
    if int(start) < 1920 or int(start) > now.year:
        return None
    if end and (int(end) < 1920 or int(start) > int(end)):
        return None
    last = int(end or start)
    return _Result(
        match.start(),
        match.group(1),
        _Moment(dict(year=int(start), month=1, day=1), dict(hour=12, minute=0, second=0)),
        _Moment(dict(year=last, month=12, day=31, hour=23, minute=59, second=59)),
    )


def _casual(match, now):
    word = match.group(2).lower()
    index = match.start() + len(match.group(1))
    today = now.date()
    if word == "now":
        moment = _Moment(
            dict(
                year=now.year,
                month=now.month,
                day=now.day,
                hour=now.hour,
                minute=now.minute,
                second=now.second,
            )
        )
        return _Result(index, match.group(2), moment)
    if word.startswith(("tomorrow", "tmr")):
        day = today + timedelta(days=1)
    elif word.startswith("yesterday"):
        day = today - timedelta(days=1)
    elif re.fullmatch(r"last\s*night", word):
        day = today - timedelta(days=1) if now.hour > 6 else today
    else:  # today, tonight
        day = today
    return _Result(index, match.group(2), _day(day, now))


def _ymd(match, now):
    year, month, day = (int(match.group(i)) for i in (2, 3, 4))
    try:
        value = date(year, month, day)
    except ValueError:
        return None
    return _Result(
        match.start() + len(match.group(1)),
        match.group(0)[len(match.group(1)) :],
        _day(value, now),
    )


def _mdy(match, now):
    month, day, year = (int(match.group(i)) for i in (2, 3, 4))
    try:
        value = date(year, month, day)
    except ValueError:
        return None
    return _Result(
        match.start() + len(match.group(1)),
        match.group(0)[len(match.group(1)) :],
        _day(value, now),
    )


def _month_year(match, now):
    # Verified live: "March 2024" means 1 March 2024, a single day; without a year
    # ("March" on 16.10.2026) the nearest 1 March, here 2027.
    month = _MONTHS[match.group(3).lower()]
    if match.group(4):
        value = date(int(match.group(4)), month, 1)
    else:
        today = now.date()
        value = min(
            (date(today.year + shift, month, 1) for shift in (0, 1, -1)),
            key=lambda d: abs((d - today).days),
        )
    return _Result(match.start() + len(match.group(1)), match.group(2), _day(value, now))


def _weekday(match, now):
    # Verified live for a bare weekday: the nearest such day, past or future.
    offset = _WEEKDAYS[match.group(2).lower()] - now.weekday()
    if abs(offset - 7) < abs(offset):
        offset -= 7
    if abs(offset + 7) < abs(offset):
        offset += 7
    return _Result(
        match.start() + len(match.group(1)),
        match.group(2),
        _day(now.date() + timedelta(days=offset), now),
    )


def _add_months(value, months):
    month = value.month - 1 + months
    year, month = value.year + month // 12, month % 12 + 1
    for day in (value.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue


def _ago(match, now):
    word = match.group(3).lower()
    amount = _NUMBERS.get(word, None) if not word.isdigit() else int(word)
    unit = match.group(4).lower().rstrip("s")
    today = now.date()
    if unit in ("second", "sec", "minute", "min", "hour"):
        # Verified live: "5 hours ago" covers that whole minute (seconds 00-59).
        seconds = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600}[unit]
        moment = now - timedelta(seconds=seconds * amount)
        known = dict(
            year=moment.year,
            month=moment.month,
            day=moment.day,
            hour=moment.hour,
            minute=moment.minute,
        )
        if unit in ("second", "sec"):
            known["second"] = moment.second
        return _Result(
            match.start() + len(match.group(1)),
            match.group(2),
            _Moment(known, dict(second=0)),
        )
    if unit == "day":
        value = today - timedelta(days=amount)
    elif unit == "week":
        value = today - timedelta(days=7 * amount)
    elif unit == "month":
        value = _add_months(today, -amount)
    else:
        value = _add_months(today, -12 * amount)
    return _Result(match.start() + len(match.group(1)), match.group(2), _day(value, now))


def _remove_overlaps(results):
    kept = []
    for result in sorted(results, key=lambda r: r.index):
        if kept and result.index < kept[-1].index + len(kept[-1].text):
            if len(result.text) > len(kept[-1].text):
                kept[-1] = result
            continue
        kept.append(result)
    return kept


def _merge_ranges(results, text):
    merged = []
    for result in results:
        if merged and merged[-1].end is None and result.end is None:
            previous = merged[-1]
            gap = text[previous.index + len(previous.text) : result.index]
            if _RANGE_GAP.match(gap):
                start, end = previous.start, result.start
                if start.timestamp() > end.timestamp():
                    start, end = end, start
                merged[-1] = replace(
                    previous,
                    text=text[previous.index : result.index + len(result.text)],
                    start=start.clone(),
                    end=end.clone(),
                )
                continue
        merged.append(result)
    return merged


def parse_dates(text, now=None):
    now = now or datetime.now()
    results = _execute(_YEAR, _year, text, now)
    results += _execute(_CASUAL, _casual, text, now)
    results += _execute(_YMD, _ymd, text, now)
    results += _execute(_MDY, _mdy, text, now)
    results += _execute(_MONTH_YEAR, _month_year, text, now)
    results += _execute(_WEEKDAY, _weekday, text, now)
    results += _execute(_AGO, _ago, text, now)
    results = _merge_ranges(_remove_overlaps(results), text)
    for result in results:
        result.start.imply("hour", 0)
        if result.end is None:
            result.end = result.start.clone()
            for part, value in (("hour", 23), ("minute", 59), ("second", 59)):
                result.end.imply(part, value)
        else:
            for part, value in (("hour", 23), ("minute", 59), ("second", 59)):
                result.end.imply(part, value)
    return results


def construct_keyword(text):
    """Leading-star removal and first-colon replacement of the native frontend."""
    words = [re.sub(r"^\*+", "", word) for word in text.split(" ")]
    return " ".join(word for word in words if word).replace(":", " ", 1)


def _slice_left(text, count):
    return text[:count] if count > 0 else ""


def _slice_right(text, start):
    return text[max(len(text) + start, 0) :] if start < 0 else text[start:]


def native_rewrite(keyword, criteria=(), now=None):
    """Return ``(keyword, criteria_list)`` exactly as Universal Search would send."""
    criteria = list(criteria)
    text = construct_keyword(keyword)
    shift = 0
    for result in parse_dates(text, now):
        value = "[{} TO {}]".format(
            result.start.timestamp() if result.start else MAX_TIMESTAMP,
            result.end.timestamp() if result.end else MAX_TIMESTAMP,
        )
        matched = result.text.strip()
        position = result.index - shift
        candidate = _slice_left(text, position) + _slice_right(text, position).replace(
            matched, "", 1
        )
        if _ERROR_PATTERN.search(candidate):
            break
        text = candidate
        criteria.append(
            {
                "compound": [{"field": f, "value": value} for f in DATE_FIELDS]
                + [
                    {"field": "SYNOMDSearchFileName", "value": matched},
                    {"field": "SYNOMDWildcard", "value": matched},
                ]
            }
        )
        # Same offset bookkeeping as the reference implementation.
        shift += result.index + len(matched) - 1
    return text, criteria


def quote_spans(text, expression=None, *, legacy=False):
    """Return the escape-aware ranges of phrases, including unfinished ones."""
    expression = expression if expression is not None else parse_expression(text, legacy=legacy)
    for diagnostic in expression.diagnostics:
        if diagnostic.code == 'empty_phrase' or (legacy and diagnostic.code == 'quote_completed'):
            raise ExpressionError(diagnostic)
    return [(token.span.start, token.span.end) for token in expression.tokens if token.kind == 'PHRASE']


def _filename_spans(text, quotes=None, *, legacy=False):
    groups = list(_FILENAME_GROUP.finditer(text))
    if not groups:
        return []
    if quotes is None:
        quotes = quote_spans(text, legacy=legacy)
    return [group.span() for group in groups if not any(a <= group.start() < b for a, b in quotes)]


def _literal_spans(text, expression, *, legacy=False):
    quotes = quote_spans(text, expression, legacy=legacy)
    groups = [] if legacy else [(span.start, span.end) for span in expression.groups()]
    return _merge_spans(quotes + _filename_spans(text, quotes) + groups)


def _merge_spans(spans):
    merged = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            start, end = merged[-1][0], max(end, merged.pop()[1])
        merged.append((start, end))
    return merged


def _transform_outside_spans(text, spans, transform):
    if not spans:
        return transform(text)
    pieces, saved, position, counter = [], [], 0, 0
    for start, end in spans:
        marker = f'\ue000sdsq{counter}\ue001'
        while marker in text:
            counter += 1
            marker = f'\ue000sdsq{counter}\ue001'
        counter += 1
        pieces.extend((text[position:start], marker))
        saved.append((marker, text[start:end]))
        position = end
    pieces.append(text[position:])
    result = transform(''.join(pieces))
    for marker, value in saved:
        result = result.replace(marker, value)
    return result


def construct_search_keyword(text, *, legacy=False):
    """Apply native word construction outside phrases and parenthesized expressions."""
    expression = parse_expression(text, legacy=legacy)
    for diagnostic in expression.diagnostics:
        if diagnostic.code == 'separator_outside_call':
            raise ExpressionError(diagnostic)
    return _transform_outside_spans(text, _literal_spans(text, expression, legacy=legacy), construct_keyword)


def protected_spans(text, *, legacy=False):
    """Regions where date-shaped text is part of the keyword."""
    expression = parse_expression(text, legacy=legacy)
    literals = _literal_spans(text, expression, legacy=legacy)
    result = literals if legacy else literals + [(span.start, span.end) for span in expression.boolean_spans()]
    for word in re.finditer(r'\S+', text):
        index = word.start()
        while index < word.end():
            if text[index] == "\\":
                index += 2
                continue
            if text[index] in '*?' and not any(a <= index < b for a, b in literals):
                result.append(word.span())
                break
            index += 1
    return result


def search_rewrite(keyword, criteria=(), now=None, *, legacy=False):
    """Application rewrite, with literals and filename field groups protected from dates.

    The historical native frontend remains available as ``native_rewrite`` for
    browser parity audits. Ordinary free text keeps that exact implementation.
    Returns the applied date results too, so help explains the actual request.
    """
    now = now or datetime.now()
    criteria = list(criteria)
    text = construct_search_keyword(keyword, legacy=legacy)
    protected = protected_spans(text, legacy=legacy)
    results = parse_dates(text, now)
    if not protected:
        rewritten, extended = native_rewrite(keyword, criteria, now)
        if not legacy and len(extended) > len(criteria) and not _valid_expression(rewritten):
            return text, criteria, []
        return rewritten, extended, results[:len(extended) - len(criteria)]
    output, extended, applied, removed = text, list(criteria), [], 0
    # Parse the original text once. Masking phrases and parsing the fragments
    # would misread e.g. March 2024* as a new bare-month date.
    for result in results:
        matched = result.text.strip()
        start = text.find(matched, result.index)
        if start < 0:
            continue
        end = start + len(matched)
        if any(a < end and start < b for a, b in protected):
            continue
        candidate = output[:start - removed] + output[end - removed:]
        if _ERROR_PATTERN.search(candidate) or (not legacy and not _valid_expression(candidate)):
            break
        output = candidate
        removed += len(matched)
        applied.append(result)
        value = '[{} TO {}]'.format(
            result.start.timestamp() if result.start else MAX_TIMESTAMP,
            result.end.timestamp() if result.end else MAX_TIMESTAMP,
        )
        extended.append({
            'compound': [{'field': field, 'value': value} for field in DATE_FIELDS]
            + [{'field': 'SYNOMDSearchFileName', 'value': matched},
               {'field': 'SYNOMDWildcard', 'value': matched}]
        })
    return output, extended, applied


def _valid_expression(text):
    return not any(diagnostic.blocking for diagnostic in parse_expression(text).diagnostics)


def expression_dates(text, *, now=None, legacy=False):
    """Date criteria with their original source ranges, in input order."""
    _, _, results = search_rewrite(text, now=now, legacy=legacy)
    if not results:
        return
    protected = protected_spans(text, legacy=legacy)
    cursor = 0
    for result in results:
        matched = result.text.strip()
        pattern = re.compile(r'\s+'.join(re.escape(part) for part in matched.split()))
        for match in pattern.finditer(text, cursor):
            start, end = match.span()
            if any(a < end and start < b for a, b in protected):
                continue
            cursor = end
            yield Date(Span(start, end), match[0], datetime.fromtimestamp(result.start.timestamp()),
                       datetime.fromtimestamp(result.end.timestamp()))
            break


def native_request(text, compile_keyword, criteria=(), now=None, *, legacy=False):
    """Rewrite free text like Universal Search, protecting explicit literals.

    The native frontend rewrites what the user typed. Rewriting after our Boolean
    translation would leave fragments such as ``(Urlaub && )``. If the remaining
    text cannot be translated, the request is sent without date rewriting.
    """
    from ..errors import ConfigurationError

    criteria = list(criteria)
    rewritten, extended, _ = search_rewrite(text, criteria, now, legacy=legacy)

    def compile_text(keyword):
        # The filename group already uses NAS syntax, including in Boolean searches.
        return _transform_outside_spans(keyword, _filename_spans(keyword, legacy=legacy), compile_keyword)

    try:
        return compile_text(rewritten), extended
    except ConfigurationError:
        return compile_text(text), list(criteria)
