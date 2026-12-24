"""File-backed indexes for the desktop vocabulary. Only the worker imports entire sources."""
from collections.abc import Mapping
from contextlib import closing, contextmanager
from functools import cached_property, lru_cache
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from .. import console_process


class IndexedWords(Mapping):
    """Read individual entries without loading the table or sharing a SQLite connection."""

    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def db(self):
        uri = self.path.resolve().as_uri() + '?mode=ro&immutable=1'
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute('PRAGMA trusted_schema=OFF')
            yield db

    def meta(self, name):
        with self.db() as db:
            return json.loads(db.execute('SELECT value FROM metadata WHERE key=?', (name,)).fetchone()[0])

    @cached_property
    def count(self):
        return self.meta('count')

    def __len__(self):
        return self.count

    def __iter__(self):
        with self.db() as db:
            for word, in db.execute('SELECT word FROM words ORDER BY word'):
                yield word

    def __contains__(self, key):
        with self.db() as db:
            return db.execute('SELECT 1 FROM words WHERE word=?', (key,)).fetchone() is not None

    def __getitem__(self, key):
        with self.db() as db:
            row = db.execute('SELECT value FROM words WHERE word=?', (key,)).fetchone()
        if row is None:
            raise KeyError(key)
        return json.loads(row[0])

    def values_for(self, keys):
        keys = tuple(keys)
        placeholders = ','.join('?' for _ in keys)
        with self.db() as db:
            return dict(db.execute(f'SELECT word, value FROM words WHERE word IN ({placeholders})', keys))

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default


class OpenThesaurusWords(IndexedWords):
    def __getitem__(self, key):
        return super().__getitem__(key)[0]

    def matching_words(self, needle):
        with self.db() as db:
            return {word for word, in db.execute(
                'SELECT word FROM words WHERE instr(search_text, ?)', (needle,))}

    def search_texts(self):
        """Wort und Begriffe je Wort klein (Auftrag 44 Runde 2, 6: Filter im Speicher statt SQL je Taste)."""
        with self.db() as db:
            return dict(db.execute('SELECT word, search_text FROM words'))

    def senses(self, key):
        try:
            return tuple(map(tuple, super().__getitem__(key)[1]))
        except KeyError:
            return ()


class HunspellAffixes:
    """Read the rules for a specific prefix or suffix, without loading the full affix file."""

    def __init__(self, stems, kind):
        self.stems = stems
        self.kind = kind
        self.lookup = lru_cache(maxsize=4096)(self.read)

    def get(self, edge, default=()):
        return self.lookup(edge) or default

    def read(self, edge):
        with self.stems.db() as db:
            row = db.execute('SELECT rules FROM affixes WHERE kind=? AND edge=?',
                             (self.kind, edge)).fetchone()
        return json.loads(row[0]) if row else ()


class HunspellStems(IndexedWords):
    """Stämme mit Flags; seit Teil S nur noch für Wortformen (``derives_suffix``)."""

    def __getitem__(self, key):
        return frozenset(super().__getitem__(key))


def index_path(directory, kind, paths):
    fingerprints = []
    for path in paths:
        path = Path(path).resolve()
        stat = path.stat()
        fingerprints.append((str(path), stat.st_size, stat.st_mtime_ns))
    digest = hashlib.sha256(json.dumps((6 if kind == 'hunspell' else 4, fingerprints)).encode()).hexdigest()
    return Path(directory) / f'{kind}-{digest}.sqlite3'


def missing_index(directory, source):
    """Whether ``prepare_indexes`` would have to build this ``(kind, paths)``."""
    try:
        return not index_path(directory, *source).is_file()
    except OSError:
        return False


def prepare_indexes(directory, sources, cancelled):
    """Start one worker for all missing indexes, and return only ready paths."""
    targets = {}
    jobs = []
    for kind, paths in sources:
        paths = tuple(map(Path, paths))
        try:
            target = index_path(directory, kind, paths)
        except OSError:
            continue
        targets[kind, paths] = target
        if not target.is_file():
            jobs.append((kind, [str(path) for path in paths], str(target)))
    if not jobs or cancelled.is_set():
        return {key: path for key, path in targets.items() if path.is_file()}
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='vocabulary-worker-', dir=directory) as temporary:
        request = Path(temporary) / 'request.json'
        request.write_text(json.dumps(jobs), encoding='utf-8')
        command = ([sys.executable, '--vocabulary-worker', str(request)]
                   if getattr(sys, 'frozen', False) else
                   [sys.executable, '-m', 'document_search.search.vocabulary_index', str(request)])
        cwd = None if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]
        with console_process.popen(command, cwd=cwd, purpose='vocabulary_index',
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL) as worker:
            while worker.poll() is None:
                if cancelled.wait(.05):
                    worker.terminate()
                    break
    return {key: path for key, path in targets.items() if path.is_file()}


def write_index(kind, paths, target):
    from .mythes import MyThes, SpellingDictionary
    from .related_terms import Thesaurus

    metadata = {}
    if kind == 'open':
        lookup, senses = Thesaurus.parse_open_thesaurus(paths[0].read_text(encoding='utf-8-sig'))
        entries = ((word, (terms, senses.get(word, ()))) for word, terms in lookup.items())
    elif kind == 'mythes':
        entries = MyThes('', *paths).iter_senses()
    else:
        spellings = {}
        words, rules, restrictions = SpellingDictionary('', *paths).parse_lexicon(spellings=spellings)
        from itertools import chain
        alphabet = sorted({char for word in chain(words, (rule[3] for rule in rules))
                           for char in word if char.isalpha()})
        metadata.update(restrictions=restrictions, alphabet=alphabet)
        entries = ((word, sorted(flags)) for word, flags in words.items())

    with closing(sqlite3.connect(target)) as connection, connection:
        connection.executescript('CREATE TABLE words(word TEXT PRIMARY KEY, value TEXT, search_text TEXT) WITHOUT ROWID;'
                                 'CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;')
        connection.executemany('INSERT INTO words VALUES (?, ?, ?)', (
            (word, json.dumps(value, ensure_ascii=False),
             (word + ' ' + ' '.join(value[0])).casefold() if kind == 'open' else json.dumps(sorted(spellings.get(word, ())), ensure_ascii=False) if kind == 'hunspell' else None)
            for word, value in entries))
        if kind == 'hunspell':
            from collections import defaultdict
            by_edge = defaultdict(list)
            for affix, flag, strip, edge, pattern, cross in rules:
                by_edge[affix, edge].append((flag, strip, pattern, cross))
            connection.execute('CREATE TABLE affixes(kind TEXT, edge TEXT, rules TEXT, '
                               'PRIMARY KEY(kind, edge)) WITHOUT ROWID')
            connection.executemany('INSERT INTO affixes VALUES (?, ?, ?)', (
                (affix, edge, json.dumps(batch, ensure_ascii=False))
                for (affix, edge), batch in by_edge.items()))
        metadata['count'] = connection.execute('SELECT count(*) FROM words').fetchone()[0]
        connection.executemany('INSERT INTO metadata VALUES (?, ?)',
                               ((key, json.dumps(value, ensure_ascii=False)) for key, value in metadata.items()))


def run_worker(request):
    from ..errors import ConfigurationError

    request = Path(request)
    for kind, paths, target in json.loads(request.read_text(encoding='utf-8')):
        paths = tuple(map(Path, paths))
        target = Path(target)
        staged = request.with_name('index.sqlite3')
        try:
            write_index(kind, paths, staged)
            if target == index_path(target.parent, kind, paths) and not target.exists():
                staged.replace(target)
        except (OSError, ValueError, sqlite3.Error, ConfigurationError):
            # Some installed language packages can be broken. Keep the others usable.
            pass
        finally:
            staged.unlink(missing_ok=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(run_worker(sys.argv[1]))
