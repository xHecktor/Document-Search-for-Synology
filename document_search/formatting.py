"""Format display values using the system region, independently of translation."""

from decimal import Decimal, ROUND_HALF_UP, localcontext
from functools import lru_cache
import re

from PySide6.QtCore import QDate, QObject, QTime

from .i18n import date_display_format, date_region, number_region


class FormattingTexts(QObject):
    pass


@lru_cache(maxsize=32)
def _number_symbols(region):
    zero = ord(region.zeroDigit())
    digits = str.maketrans("0123456789", "".join(chr(zero + offset) for offset in range(10)))
    separator = region.groupSeparator()
    groups = region.toString(123456789012345).split(separator) if separator else []
    widths = (len(groups[-1]), len(groups[-2])) if len(groups) > 2 else ()
    return digits, separator, widths, region.negativeSign(), region.decimalPoint()


def _whole_digits(whole, region, grouping):
    # Qt applies the regional grouping thresholds and widths to machine-sized integers.
    if grouping and len(whole) < 19:
        return region.toString(int(whole))
    digits, separator, widths, _, _ = _number_symbols(region)
    if grouping and widths:
        width, repeated = widths
        groups = [whole[-width:]]
        prefix = whole[:-width]
        while prefix:
            groups.append(prefix[-repeated:])
            prefix = prefix[:-repeated]
        whole = separator.join(reversed(groups))
    return whole.translate(digits)


def number(value, decimals=0, *, grouping=True, trim=False, locale=None):
    """Render with half-up rounding. None keeps the available decimal places.

    A widget may supply its own locale. Other displays use the system region.
    """
    region = number_region() if locale is None else locale
    if type(value) is int and decimals in (0, None) and grouping and -(2**63) <= value < 2**63:
        return region.toString(value)

    amount = Decimal(str(value))
    if not amount.is_finite():
        return region.toString(float(amount))
    if decimals is not None:
        with localcontext() as context:
            context.prec = max(context.prec, amount.adjusted() + decimals + 2)
            amount = amount.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    whole, _, fraction = format(amount.copy_abs(), "f").partition(".")
    if trim:
        fraction = fraction.rstrip("0")
    digits, _, _, negative, decimal = _number_symbols(region)
    text = _whole_digits(whole, region, grouping)
    if fraction:
        text += decimal + fraction.translate(digits)
    return negative + text if amount.is_signed() else text


def exact_size(value):
    if value is None:
        return FormattingTexts.tr("Size unknown")
    if value == 1:
        return FormattingTexts.tr("1 byte")
    return FormattingTexts.tr("%1 bytes").replace("%1", number(value))


def file_size(value):
    if value is None or value < 1000:
        return exact_size(value)
    amount = Decimal(value)
    for unit in ("KB", "MB", "GB", "TB", "PB"):
        amount /= 1000
        if amount < 1000 or unit == "PB":
            # A rounded 1000 stays in its original unit and keeps the familiar four digits.
            shown = number(amount, 0 if unit == "KB" else 1, grouping=False)
            return f"{shown} {unit}"


def megabytes(value):
    return f"{number(Decimal(value) / 1000000, 1)} MB"


def _date(value, pattern):
    return date_region().toString(QDate(value.year, value.month, value.day), pattern)


def date_text(value):
    return _date(value, date_display_format())


def datetime_text(value, *, seconds=False, with_year=True):
    day = date_text(value) if with_year else day_month(value)
    return f"{day} {time_text(value, seconds=seconds)}"


@lru_cache(maxsize=32)
def _day_month_format(pattern):
    first, separator, last, tail = re.search(r"(dd|MM)(.*?)(dd|MM)(.*)$", pattern).groups()
    if "yyyy" in separator:
        separator = separator.split("yyyy", 1)[0]
    if "yyyy" in tail:
        suffix = "." if first == "dd" and separator == "." else ""
    else:
        suffix = tail
    return first + separator + last + suffix


def day_month(value):
    return _date(value, _day_month_format(date_display_format()))


def time_text(value, *, seconds=False):
    return date_region().toString(QTime(value.hour, value.minute, value.second),
                                  "HH:mm:ss" if seconds else "HH:mm")
