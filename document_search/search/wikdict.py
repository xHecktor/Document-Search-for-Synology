"""Local, independently installed WikDict language pairs."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import os
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.request import Request, urlopen

from PySide6.QtCore import QObject

from ..config.legacy_names import WIKDICT_SOURCE_DATE
from ..errors import ConfigurationError, UserCancelled

SOURCE = 'https://download.wikdict.com/dictionaries/sqlite/2/'
SOURCE_DATE = ' · data of '  # between the address and the date in ``origin`` of a database
LICENSE = 'WikDict / Wiktionary · CC BY-SA 4.0 · https://creativecommons.org/licenses/by-sa/4.0/'
# Bidirectional SQLite exports from wikdict-gen, src/helper.py (supported_langs).
class WikDictTexts(QObject):
    pass


SUPPORTED = frozenset('bg ca cs da el en es et fi fr ga id it ja ku la lt mg nl no pl pt ru sv tr zh'.split())


def source_date(url, opener=urlopen):
    with opener(Request(url, method='HEAD'), timeout=10) as response:
        try:
            return parsedate_to_datetime(response.headers.get('Last-Modified', '')).date().isoformat()
        except (ValueError, TypeError, OverflowError):
            return ''


def origin_text(origin):
    """``origin`` of a database for the window; called when shown."""
    rows = []
    for line in origin.replace(WIKDICT_SOURCE_DATE, SOURCE_DATE).splitlines():
        url, separator, value = line.partition(SOURCE_DATE)
        #: %1 address of a dictionary, %2 the date of its data.
        rows.append(WikDictTexts.tr("%1 · data of %2").replace('%2', value).replace('%1', url) if separator else line)
    return '\n'.join(rows)


def source_versions(origin):
    """Return the source date recorded for each downloaded direction."""
    versions = {}
    for line in origin.replace(WIKDICT_SOURCE_DATE, SOURCE_DATE).splitlines():
        url, separator, value = line.partition(SOURCE_DATE)
        if separator:
            try:
                versions[url] = datetime.fromisoformat(value).date().isoformat()
            except ValueError:
                continue
    return versions


MAX_DOWNLOAD = 256 * 1024 * 1024


def local_db(path):
    connection = sqlite3.connect(path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)
    try:
        connection.execute('PRAGMA trusted_schema=OFF')
    except sqlite3.Error:
        connection.close()
        raise
    return connection


@dataclass(frozen=True)
class TranslationSense:
    terms: tuple[str, ...]
    description: str = ''
    number: int | None = None
    importance: float | None = None

    def __iter__(self):
        return iter(self.terms)


# 2 = with rows without an assigned meaning (``is_good = 0``); read older pairs in again.
PAIR_VERSION = 2


def _sense_row(source, row):
    """Row for the table ``senses`` from one of the downloaded file, or ``None`` if it is unusable."""
    position, word, text, score, number, description, importance, good = row
    if not isinstance(word, str) or not isinstance(text, str) or not 0 < len(word) <= 80 or not 0 < len(text) <= 4096:
        return None
    return (source, word.casefold(), text, score if isinstance(score, (int, float)) else 0,
            position, number, description if isinstance(description, str) else '',
            importance if isinstance(importance, (int, float)) else None,
            None if good is None else int(bool(good)))


class WikDict:
    def __init__(self, root):
        self.root = Path(root)
        self._file_lock = Lock()

    @contextmanager
    def _read_pair(self, path):
        # Windows allows replacing and deleting only after the reader is closed.
        with self._file_lock, closing(local_db(path)) as db:
            yield db

    def path(self, language):
        if language == 'de' or not re.fullmatch('[a-z]{2,3}', language):
            raise ConfigurationError(lambda: WikDictTexts.tr("Invalid WikDict language pair."))
        return self.root / f'de-{language}.sqlite3'

    def metadata(self, language):
        try:
            with self._read_pair(self.path(language)) as db:
                return db.execute('SELECT installed, license, origin FROM metadata').fetchone()
        except sqlite3.Error:
            return None

    def status(self, language):
        row = self.metadata(language)
        return row[0] if row else ''

    def details(self, language):
        row = self.metadata(language)
        if not row:
            return None
        path = self.path(language)
        try:
            return (*row, path.stat().st_size)
        except OSError:
            return None

    def needs_reimport(self, language):
        """Older pairs: columns are missing, or the rows without an assigned
        meaning (``is_good = 0``) are missing; newer pairs carry ``user_version``."""
        try:
            with self._read_pair(self.path(language)) as db:
                columns = {row[1] for row in db.execute('PRAGMA table_info(senses)')}
                if not columns:
                    return False
                version = db.execute('PRAGMA user_version').fetchone()[0]
                return bool({'sense', 'sense_num', 'importance', 'is_good'} - columns) or version < PAIR_VERSION
        except sqlite3.Error:
            return False

    def reimport_if_needed(self, language, cancelled, opener=urlopen):
        if self.needs_reimport(language):
            self.install(language, cancelled, opener)
        return self.details(language)

    def headword(self, language, word):
        try:
            with self._read_pair(self.path(language)) as db:
                return {row[0] for row in db.execute(
                    'SELECT DISTINCT language FROM senses WHERE word=? AND language IN (?, ?)',
                    (word.casefold(), 'de', language))}
        except sqlite3.Error:
            return set()

    def headwords(self, language):
        """Words of the foreign language of a pair (direction foreign language → German), in lower case."""
        try:
            with self._read_pair(self.path(language)) as db:
                return tuple(word for word, in db.execute(
                    'SELECT DISTINCT word FROM senses WHERE language=?', (language,)))
        except sqlite3.Error:
            return ()

    def check_update(self, language, origin, date_request=source_date):
        urls = [SOURCE + name + '.sqlite3' for name in (f'de-{language}', f'{language}-de')]
        installed = source_versions(origin)
        dates = {}
        for url in urls:
            try:
                if stamp := date_request(url):
                    dates[url] = stamp
            except OSError:
                continue
        newer = any(url in installed and date > installed[url] for url, date in dates.items())
        return max(dates.values(), default=''), newer

    def remove(self, language):
        with self._file_lock:
            self.path(language).unlink(missing_ok=True)

    def senses(self, word, source, target):
        return tuple(sense.terms for sense in self.meanings(word, source, target))

    def meanings(self, word, source, target):
        path = self.path(target if source == 'de' else source)
        try:
            with self._read_pair(path) as db:
                columns = {row[1] for row in db.execute('PRAGMA table_info(senses)')}
                fields = ', '.join(field if field in columns else 'NULL'
                                   for field in ('sense', 'sense_num', 'importance'))
                order = 'importance DESC, score DESC, position' if 'importance' in columns else 'score DESC, position'
                good = ' AND (is_good IS NULL OR is_good != 0)' if 'is_good' in columns else ''
                rows = db.execute(f'SELECT translations, {fields} FROM senses '
                                  f'WHERE language=? AND word=?{good} ORDER BY {order} LIMIT 20',
                                  (source, word.casefold()))
                return tuple(TranslationSense(
                    tuple(value.strip() for value in text.split(' | ') if value.strip()),
                    description or '', number, importance,
                ) for text, description, number, importance in rows)
        except sqlite3.Error:
            return ()

    def unverified(self, word, source, target):
        """Translations without meaning information (WikDict ``is_good = 0``), by score."""
        path = self.path(target if source == 'de' else source)
        try:
            with self._read_pair(path) as db:
                columns = {row[1] for row in db.execute('PRAGMA table_info(senses)')}
                if 'is_good' not in columns:
                    return ()
                rows = db.execute('SELECT translations FROM senses WHERE language=? AND word=? AND is_good = 0 '
                                  'ORDER BY score DESC, position LIMIT 20', (source, word.casefold()))
                terms = {}
                for text, in rows:
                    for value in text.split(' | '):
                        if value.strip():
                            terms.setdefault(value.strip().casefold(), value.strip())
                return tuple(terms.values())
        except sqlite3.Error:
            return ()

    def install(self, language, cancelled, opener=urlopen):
        target = self.path(language)
        self.root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix='wikdict-', dir=self.root) as directory:
            root = Path(directory)
            staged = root / 'pair.sqlite3'
            with closing(sqlite3.connect(staged)) as db, db:
                db.executescript(
                    'CREATE TABLE metadata(installed TEXT, license TEXT, origin TEXT);'
                    'CREATE TABLE senses(language TEXT, word TEXT, translations TEXT, score REAL, position INTEGER,'
                    'sense_num INTEGER, sense TEXT, importance REAL, is_good INTEGER);'
                    'CREATE INDEX sense_word ON senses(language, word, importance DESC, score DESC, position);'
                    f'PRAGMA user_version = {PAIR_VERSION};'
                )
                origins = []
                for source, destination in (('de', language), (language, 'de')):
                    url = SOURCE + f'{source}-{destination}.sqlite3'

                    downloaded = root / 'source.sqlite3'
                    if cancelled.is_set():
                        raise UserCancelled()
                    with opener(url, timeout=30) as response, downloaded.open('wb') as output:
                        if not response.url.startswith('https://download.wikdict.com/'):
                            raise ConfigurationError(lambda: WikDictTexts.tr("Unexpected WikDict download destination."))
                        headers = getattr(response, 'headers', {})
                        try:
                            stamp = parsedate_to_datetime(headers.get('Last-Modified', '')).date().isoformat()
                        except (ValueError, TypeError, OverflowError):
                            stamp = ''
                        origins.append(f'{url}{SOURCE_DATE}{stamp}' if stamp else url)
                        size = 0
                        while chunk := response.read(1024 * 1024):
                            if cancelled.is_set():
                                raise UserCancelled()
                            size += len(chunk)
                            if size > MAX_DOWNLOAD:
                                raise ConfigurationError(lambda: WikDictTexts.tr("The WikDict file exceeds the size limit."))
                            output.write(chunk)
                    self.import_direction(db, downloaded, source, cancelled)
                    downloaded.unlink()
                db.execute('INSERT INTO metadata VALUES (?, ?, ?)',
                           (datetime.now(timezone.utc).date().isoformat(), LICENSE, '\n'.join(origins)))
            with self._file_lock:
                if cancelled.is_set():
                    raise UserCancelled()
                os.replace(staged, target)
        return self.status(language)

    @staticmethod
    def import_direction(output, path, source, cancelled):
        try:
            with closing(local_db(path)) as incoming:
                if incoming.execute('PRAGMA quick_check(1)').fetchone() != ('ok',):
                    raise ConfigurationError(lambda: WikDictTexts.tr("The WikDict file is damaged."))
                relation = incoming.execute(
                    "SELECT type, sql FROM sqlite_schema WHERE name='translation'").fetchone()
                if not relation or relation[0] != 'table' or not relation[1].upper().startswith('CREATE TABLE'):
                    raise ConfigurationError(lambda: WikDictTexts.tr("The WikDict file contains no translation table."))
                columns = {row[1] for row in incoming.execute('PRAGMA table_info(translation)')}
                fields = ', '.join(field if field in columns else 'NULL'
                                   for field in ('sense_num', 'sense', 'importance', 'is_good'))
                # Also rows without an assigned meaning (``is_good = 0``); they are read
                # separately (``unverified``), ``meanings`` still returns only the assigned ones.
                rows = incoming.execute(
                    f'SELECT rowid, written_rep, trans_list, score, {fields} FROM translation')
                batch = []
                count = 0
                for row in rows:
                    if cancelled.is_set():
                        raise UserCancelled()
                    sense = _sense_row(source, row)
                    if sense is None:
                        continue
                    batch.append(sense)
                    count += 1
                    if len(batch) >= 2000:
                        output.executemany('INSERT INTO senses VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', batch)
                        batch.clear()
                output.executemany('INSERT INTO senses VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', batch)
                if not count:
                    raise ConfigurationError(lambda: WikDictTexts.tr("The WikDict file contains no usable translations."))
        except sqlite3.Error as error:
            raise ConfigurationError(lambda: WikDictTexts.tr("Unknown WikDict data format.")) from error
