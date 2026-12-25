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
    rows=[];total=0
    try:
        header=bool(sample) and csv.Sniffer().has_header(sample)
    except csv.Error:
        header=False
    first=list(islice(reader,21))
    def numeric(value):
        try:float(value.replace(',','.'));return True
        except ValueError:return False
    if len(first)>1:
        for column,value in enumerate(first[0]):
            values=[row[column] for row in first[1:] if len(row)>column and row[column]]
            if values and not numeric(value) and all(numeric(v) for v in values):header=True
    headers=()
    for row in chain(first,reader):
        if not row:continue
        if not headers and header:
            headers=tuple(row);header=False;continue
        total+=1
        if len(rows) < MAX_ROWS:rows.append(tuple(row))
    columns=max([len(headers),*(len(row) for row in rows)],default=0)
    generated = range(len(headers), columns)
    headers = (*headers, *(f'Column {i + 1}' for i in generated))
    return TabularData(headers, tuple(rows), total, text[:2 * 1024 * 1024], frozenset(generated))
