"""Persistent internal OCR work, with a durable receipt before publication."""
import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from ..errors import ConfigurationError

from PySide6.QtCore import QObject


class OcrQueueTexts(QObject):
    pass


class OcrQueue:
    def __init__(self, cache_path):
        self.cache_path = Path(cache_path)
        self.path = self.cache_path.with_suffix('.ocr-queue.sqlite')

    @contextmanager
    def database(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as database, database:
            database.execute('CREATE TABLE IF NOT EXISTS job (id INTEGER PRIMARY KEY, data TEXT NOT NULL)')
            database.execute('''CREATE TABLE IF NOT EXISTS files
                (position INTEGER PRIMARY KEY, source TEXT NOT NULL UNIQUE, options TEXT NOT NULL,
                 output TEXT NOT NULL DEFAULT '', digest TEXT NOT NULL DEFAULT '')''')
            yield database

    def load(self):
        if not self.path.exists():
            return None, ()
        with self.database() as database:
            job = database.execute('SELECT data FROM job WHERE id=1').fetchone()
            if job is None:
                return None, ()
            entries = database.execute('SELECT source, options FROM files ORDER BY position')
            return json.loads(job[0]), tuple((source, json.loads(options)) for source, options in entries)

    def save(self, job, files):
        with self.database() as database:
            if not database.execute('INSERT OR IGNORE INTO job VALUES (1, ?)', (json.dumps(job),)).rowcount:
                raise ConfigurationError(OcrQueueTexts.tr("First resume or discard the open OCR."))
            database.executemany('INSERT INTO files(position,source,options) VALUES (?,?,?)', (
                (position, source, json.dumps(options)) for position, (source, options) in enumerate(files)
            ))

    def expect_output(self, source, output, digest):
        with self.database() as database:
            if not database.execute('UPDATE files SET output=?, digest=? WHERE source=?',
                                    (str(output), digest, source)).rowcount:
                raise ConfigurationError(OcrQueueTexts.tr("The OCR queue has changed."))

    def published_output(self, source):
        from .recovery import identity
        from .replacement import digest

        with self.database() as database:
            entry = database.execute('SELECT output,digest FROM files WHERE source=?', (source,)).fetchone()
        if entry and entry[0]:
            path = Path(entry[0])
            try:
                identity(path)
                if digest(path) == entry[1]:
                    return str(path)
            except (ConfigurationError, OSError):
                pass
        return ''

    def finish(self, source, result=None):
        if result is not None:
            from ..pdf_audit.cache import AuditCache

            # Keep the result available after restarting, even when the GUI
            # never receives the worker signal.
            with closing(AuditCache(self.cache_path)) as cache:
                cache.save_ocr(result)
        with self.database() as database:
            database.execute('DELETE FROM files WHERE source=?', (source,))
            database.execute('DELETE FROM job WHERE NOT EXISTS (SELECT 1 FROM files)')

    def discard(self):
        if self.path.exists():
            with self.database() as database:
                database.execute('DELETE FROM files')
                database.execute('DELETE FROM job')

    def try_lock(self):
        from PySide6.QtCore import QLockFile

        lock = QLockFile(str(self.path) + '.lock')
        lock.setStaleLockTime(0)
        return lock if lock.tryLock(0) else None
