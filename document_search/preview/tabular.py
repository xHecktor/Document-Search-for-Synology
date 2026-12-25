"""Bounded CSV/TSV presentation, retaining counts without retaining every row."""
import csv
from dataclasses import dataclass
import io
from itertools import islice,chain

from PySide6.QtCore import QObject

from ..formatting import number

MAX_ROWS = 10_000


class TabularTexts(QObject):
    pass


@dataclass(frozen=True)
class TabularData:
    headers: tuple
    rows: tuple
    total: int
    text: str
    generated_columns: frozenset[int] = frozenset()

    @property
    def notice(self):
        if self.total <= MAX_ROWS:
            return ""
        return TabularTexts.tr("First %1 of %2 rows").replace("%2", number(self.total)).replace("%1", number(MAX_ROWS))


def _numeric(value):
    try:
        float(value.replace(',', '.'))
    except ValueError:
        return False
    return True


def _has_header(sample, first):
    """Whether the first line names the columns: by the guess of ``csv`` or as a text above numbers only."""
    try:
        if sample and csv.Sniffer().has_header(sample):
            return True
    except csv.Error:
        pass
    for column, value in enumerate(first[0] if first else ()):
        values = [row[column] for row in first[1:] if len(row) > column and row[column]]
        if values and not _numeric(value) and all(map(_numeric, values)):
            return True
    return False


def parse_table(data, *, delimiter=None):
    try:
        text=data.decode('utf-8-sig')
    except UnicodeDecodeError:
        text=data.decode('cp1252')
    sample=text[:65536]
    try:
        dialect=csv.Sniffer().sniff(sample, delimiters=',;\t|') if delimiter is None else None
    except csv.Error:
        dialect=None
    reader=csv.reader(io.StringIO(text), dialect=dialect or csv.excel,
                      **({'delimiter':delimiter} if delimiter else {}))
    first = list(islice(reader, 21))
    header = _has_header(sample, first)
    headers, rows, total = (), [], 0
    for row in chain(first, reader):
        if not row:
            continue
        if header:
            headers, header = tuple(row), False
            continue
        total += 1
        if len(rows) < MAX_ROWS:
            rows.append(tuple(row))
    columns=max([len(headers),*(len(row) for row in rows)],default=0)
    generated = range(len(headers), columns)
    headers = (*headers, *(f'Column {i + 1}' for i in generated))
    return TabularData(headers, tuple(rows), total, text[:2 * 1024 * 1024], frozenset(generated))
