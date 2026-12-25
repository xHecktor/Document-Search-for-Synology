"""Word lists (FrequencyWords 2018) and suggestion search (SymSpell) per language.

Per chosen language one SQLite file with words, frequency (share per billion) and the
deletion variants of the prefixes (SymSpell, prefix 5, up to 2 errors). None of it is loaded into
memory at the start; ``Engine`` reads only the rows needed for each word.

Built once and again when the dictionary or the list changes, in a separate process
(packaged: ``SynologyDocumentSearch.exe --wordlist-worker job.json``, otherwise
``python -m document_search.search.wordlists job.json``); never through ``multiprocessing``.
German and English: full list, only words that occur at least three times and that
Hunspell accepts; other languages: the 50,000 most frequent ones. In addition the Hunspell stems with
frequency 1. The unfiltered list is in the table ``seen`` (rule C in ``spelling_correction``: never
replace automatically what is in it).
"""
from PySide6.QtCore import QObject
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time

from ..config.legacy_names import WORDLISTS_FOLDER

BUILDER_VERSION = 2  # 2: rows of deletes by length and in chunks
CHUNK = 512  # at most this many words per row of deletes
PREFIX = 5
DISTANCE = 2
FULL_MIN = 3
FULL_LANGUAGES = frozenset({'de', 'en'})
MAX_LIST = 64 * 1024 * 1024
# Fixed commit instead of ``master`` (all 24 checksums checked).
SOURCE_COMMIT = '525f9b560de45753a5ea01069454e72e9aa541c6'
BASE_URL = ('https://raw.githubusercontent.com/hermitdave/FrequencyWords/' + SOURCE_COMMIT
            + '/content/2018/{code}/{name}')
PROJECT_URL = 'https://github.com/hermitdave/FrequencyWords'
LICENSE_NAME = 'CC BY-SA 4.0'
LICENSE_URL = 'https://creativecommons.org/licenses/by-sa/4.0/'
ALIASES = {'nb': 'no', 'nn': 'no'}
# Fixed sources (state of 2018, unchangeable); SHA256 so that the build and test data see the same lists.
SOURCES = {
    'de': ('de_full.txt', 'a5fc13f4efaaf70fd9226d11295fd3cd4c2264852ee1fad22c0abaf64acec8dc'),
    'en': ('en_full.txt', '7fea67ab954e2c01df6c608c9826e594cf36f8823b3243554f88245fb75dc506'),
    'es': ('es_50k.txt', 'dcff3ad4316192f4dc4ff7d26e637c6ff314ef1ca0f3f720c5649018a71056c0'),
    'fr': ('fr_50k.txt', 'f81f7c570b6433764da99aa30f4dfb08d81c5926301377b709af23a13b1f9596'),
    'it': ('it_50k.txt', 'bb96cdcb56d28342c1e909db6b2525448b7767136b7e86a2ccc649a1be66fc19'),
    'nl': ('nl_50k.txt', '099bd0c27b514d54284360ad9ce2b4ef7b6903b22e848b67ab10f6aa2adb4baa'),
    'pt': ('pt_50k.txt', 'f97704382f97273ff59488b1885e7ac90d20f81fd92e5fbad3e3ce43633f495c'),
    'pl': ('pl_50k.txt', '50bf8d30d1ed4f5cedceb3e40e74d793ec6bec0f16d9f3dd0a2c9e313402e10f'),
    'ru': ('ru_50k.txt', '6095f507cc167488ec66ada5a85ac50433503a08ad24a07c6eabdf54352c4e7f'),
    'cs': ('cs_50k.txt', '1fb0576ef07cf5a543789d394cde1168573fc9e7adf427fd143249fd5547458d'),
    'da': ('da_50k.txt', '6a83e4deb5e38d873b1ccfb4be4fb25903878c07c8522af708027ac8b540c6b1'),
    'sv': ('sv_50k.txt', '566d0614a54f3c243bca4097c9bb824d46275abff31582157e73c166b7089500'),
    'no': ('no_50k.txt', 'd5808d8ec04603b765c09c06a03f0273ccf36bb35a3902287e56b7e7d872ca92'),
    'fi': ('fi_50k.txt', '8bc1d43dd54ea0c4432b1f6ae497759a332e984224819cf8a4f2337681c803b4'),
    'hu': ('hu_50k.txt', 'b765780a1277c3b1e326205c972b1ea1631732ec54ab489d13d21618ceab4fec'),
    'ro': ('ro_50k.txt', 'af4d7d1fc980ee7f988a5114dd34478dd5c7abd1e66a45c25a5da330f06faba5'),
    'tr': ('tr_50k.txt', '480192844e7fdfe9591bbf0b9cfbb96ed5751cfbba7024fd45d8cb7508e07d5c'),
    'el': ('el_50k.txt', '7ec8f6de52c38f36a04add5d1613b116aed576e10c5e3b40d0001e8572de978c'),
    'sk': ('sk_50k.txt', '10eddbcd086ff26a814a140e1d5b20a1ba0ee8b0870be1a9a09268ba7aeaa094'),
    'sl': ('sl_50k.txt', '00d9dc7a50726e99ab4d5bb50ce8087ce709a1416afad65a9dec0821c03ba442'),
    'hr': ('hr_50k.txt', '725f57e0bd122f46d8e358c3542a4e1d126e468075c5e4d6644fd0d21c47bbc3'),
    'bg': ('bg_50k.txt', 'b0faf13173216e0006ba548d57a621ae1df0fb3e888738df1b9ec09d210903c9'),
    'uk': ('uk_50k.txt', '881686fe66a168b79f6a9ee2f6cbbf944cfb12bfb7040913ef535cb29bd86ec9'),
    'ca': ('ca_50k.txt', '3140bdce43ae1cd40b2dfa2ec1291f4917f477ff7d0573e4b77c6f1bc1d3ffad'),
}
LICENSE_TEXT = """FrequencyWords 2018 (Hermit Dave), {name}
Source: {url}
Project: {project}
Content: frequency lists from OpenSubtitles2018 (http://opus.nlpl.eu/OpenSubtitles2018.php).
License of the content: Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0),
{license}
The list is stored unchanged; the app builds a filtered suggestion search from it locally
(Hunspell filter, frequency per billion) for the spelling check.
Downloaded: {date}. No search words are transmitted.
"""


def code_for(language):
    base = str(language).replace('_', '-').casefold().split('-')[0]
    return ALIASES.get(base, base)


def full_list(code):
    return code in FULL_LANGUAGES


def lists_folder(base):
    return Path(base) / WORDLISTS_FOLDER


def list_path(base, code):
    name = SOURCES[code][0]
    return lists_folder(base) / name


def digest(path):
    value = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            value.update(block)
    return value.hexdigest()


def list_ready(base, code):
    path = list_path(base, code)
    return path.is_file() and path.with_name(path.stem + '.LICENSE.txt').is_file()


def download_list(base, code, cancelled, *, opener=None):
    """Download the list and check it (SHA256), license file next to it; as with OpenThesaurus only
    public data, no search words."""
    import urllib.request

    if code not in SOURCES:
        raise OSError(f'There is no word list for {code}')
    if os.environ.get('SDS_WORDLISTS_OFFLINE') == '1' and opener is None:
        raise OSError('Downloading switched off in this environment (unit tests)')
    name, expected = SOURCES[code]
    target = list_path(base, code)
    if target.is_file() and digest(target) == expected and list_ready(base, code):
        return target
    url = BASE_URL.format(code=code, name=name)
    target.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={'User-Agent': 'SynologyDocumentSearch'})
    staged = target.with_suffix('.part')
    hasher = hashlib.sha256()
    size = 0
    with (opener or urllib.request.urlopen)(request, timeout=60) as response, open(staged, 'wb') as output:
        while True:
            if cancelled.is_set():
                break
            block = response.read(1 << 16)
            if not block:
                break
            size += len(block)
            if size > MAX_LIST:
                break
            hasher.update(block)
            output.write(block)
    if cancelled.is_set() or size > MAX_LIST or hasher.hexdigest() != expected:
        staged.unlink(missing_ok=True)
        if cancelled.is_set():
            return None
        raise OSError(f'Word list {name}: unexpected size or checksum')
    os.replace(staged, target)
    target.with_name(target.stem + '.LICENSE.txt').write_text(LICENSE_TEXT.format(
        name=name, url=url, project=PROJECT_URL, license=LICENSE_URL,
        date=datetime.now(timezone.utc).date().isoformat()), encoding='utf-8')
    return target


def remove_lists(base):
    import shutil
    folder = lists_folder(base)
    if folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)


def engine_path(cache, code, dictionary, affix, source):
    """Name of the suggestion search: changes with the dictionary, the list or the build rules."""
    parts = [BUILDER_VERSION, code, SOURCES.get(code, ('', ''))[1]]
    for path in (dictionary, affix, source):
        path = Path(path)
        try:
            info = path.stat()
            parts.append((str(path.resolve()), info.st_size, info.st_mtime_ns))
        except OSError:
            parts.append((str(path), -1, -1))
    value = hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:24]
    return Path(cache) / f'symspell-{code}-{value}.sqlite3'


def frequency_words(path):
    words = {}
    with open(path, encoding='utf-8', errors='replace') as stream:
        for line in stream:
            parts = line.split()
            if len(parts) == 2 and parts[0].isalpha() and parts[1].isdigit():
                word = parts[0].casefold()
                words[word] = words.get(word, 0) + int(parts[1])
    return words


def dictionary_stems(dictionary, affix):
    """Stems of a Hunspell ``.dic`` (lower case), encoding from ``SET`` of the ``.aff``."""
    encoding = 'iso-8859-1'
    with open(affix, 'rb') as stream:
        for line in stream:
            if line.startswith(b'SET '):
                encoding = line.split()[1].decode('ascii', 'replace')
                break
    try:
        import codecs
        codecs.lookup(encoding)
    except LookupError:
        encoding = 'iso-8859-1'
    stems = set()
    with open(dictionary, encoding=encoding, errors='replace') as stream:
        next(stream, '')
        for line in stream:
            line = line.strip()
            if not line:
                continue
            first = line.split(maxsplit=1)[0]
            stem = re.split(r'(?<!\\)/', first, maxsplit=1)[0].replace('\\/', '/')
            stems.add(stem.casefold())
    return stems


class Progress:
    """Progress of the build process as a small file (phase, percent)."""

    def __init__(self, path):
        self.path = Path(path) if path else None
        self.last = 0.0

    def __call__(self, phase, percent, *, force=False):
        if self.path is None:
            return
        now = time.monotonic()
        if not force and now - self.last < .25:
            return
        self.last = now
        staged = self.path.with_suffix('.tmp')
        staged.write_text(json.dumps({'phase': phase, 'percent': round(percent, 1)}), encoding='utf-8')
        try:
            os.replace(staged, self.path)
        except PermissionError:
            # Windows can refuse the replacement while the parent process reads the state.
            pass


def build(job, progress=None):
    """Build one language (runs in a separate process). ``job``: code, dictionary, affix, source, target."""
    from symspellpy import SymSpell

    from .hunspell import Speller

    progress = progress or Progress(None)
    started = time.perf_counter()
    code = job['code']
    progress('list', 1, force=True)
    raw = frequency_words(job['source'])
    if full_list(code):
        speller = Speller(job['affix'], job['dictionary'], language=code)
        kept = {}
        total = len(raw) or 1
        for number, (word, count) in enumerate(raw.items()):
            if number % 2000 == 0:
                progress('filter', 2 + 68 * number / total)
            if count >= FULL_MIN and len(word) >= 3 and speller.known(word):
                kept[word] = count
        speller.close()
        seen = [word for word, count in raw.items() if count >= FULL_MIN]
    else:
        kept = raw
        seen = list(raw)
    progress('build', 70, force=True)
    engine = SymSpell(max_dictionary_edit_distance=DISTANCE, prefix_length=PREFIX)
    amount = sum(kept.values()) or 1
    for number, (word, count) in enumerate(kept.items()):
        if number % 5000 == 0:
            progress('build', 70 + 12 * number / max(1, len(kept)))
        engine.create_dictionary_entry(word, max(2, int(count * 1e9 / amount)))
    stems = 0
    for stem in dictionary_stems(job['dictionary'], job['affix']):
        if len(stem) >= 3 and stem.isalpha() and stem not in kept:
            engine.create_dictionary_entry(stem, 1)
            stems += 1
    progress('write', 85, force=True)
    metadata = dict(version=BUILDER_VERSION, code=code, words=len(kept), stems=stems, listed=len(seen),
                    full=full_list(code), built=datetime.now(timezone.utc).isoformat())
    metadata = write_tables(Path(job['target']), engine._words.items(), engine._deletes.items(), seen, metadata,
                            progress=progress, started=started)
    progress('done', 100, force=True)
    return metadata


def delete_rows(deletes):
    """Rows of the table ``deletes``: per key separated by word length and in chunks of at most
    ``CHUNK`` words. So ``Engine.lookup`` reads only lengths within the error distance, and no single call
    (``split``, ``set.update``) holds the GIL for a whole long row."""
    for key, terms in deletes:
        by_length = {}
        for term in terms:
            by_length.setdefault(len(term), []).append(term)
        for length, group in by_length.items():
            for part, start in enumerate(range(0, len(group), CHUNK)):
                yield key, length, part, '\t'.join(group[start:start + CHUNK])


def write_tables(target, words, deletes, seen, metadata, *, progress=None, started=None):
    """Write the SQLite file of the suggestion search (atomically through a temporary file)."""
    progress = progress or Progress(None)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='wordlist-stage-', dir=target.parent) as folder:
        staged = Path(folder) / target.name
        with closing(sqlite3.connect(staged)) as connection:
            connection.executescript(
                'PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;'
                'CREATE TABLE words(term TEXT PRIMARY KEY, count INTEGER) WITHOUT ROWID;'
                'CREATE TABLE deletes(key TEXT, length INTEGER, part INTEGER, terms TEXT,'
                ' PRIMARY KEY(key, length, part)) WITHOUT ROWID;'
                'CREATE TABLE seen(term TEXT PRIMARY KEY) WITHOUT ROWID;'
                'CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;')
            connection.executemany('INSERT INTO words VALUES(?,?)', words)
            progress('write', 90, force=True)
            connection.executemany('INSERT INTO deletes VALUES(?,?,?,?)', delete_rows(deletes))
            progress('write', 96, force=True)
            connection.executemany('INSERT OR IGNORE INTO seen VALUES(?)', ((word,) for word in seen))
            metadata = dict(metadata, seconds=round(time.perf_counter() - started, 1) if started else None)
            connection.executemany('INSERT INTO metadata VALUES(?,?)',
                                   ((key, json.dumps(value)) for key, value in metadata.items()))
            connection.commit()
        with _engines_lock:
            _retire_engine(target.resolve())
            os.replace(staged, target)
    return metadata


def run_worker(request):
    """Entry point of the build process: ``request`` is a JSON file with the job."""
    request = Path(request)
    job = json.loads(request.read_text(encoding='utf-8'))
    result = request.with_name('result.json')
    try:
        metadata = build(job, Progress(request.with_name('progress.json')))
        result.write_text(json.dumps({'ok': True, **metadata}), encoding='utf-8')
        return 0
    except Exception as error:  # noqa: BLE001 - the parent process shows the message
        result.write_text(json.dumps({'ok': False, 'error': f'{type(error).__name__}: {error}'[:400]}),
                          encoding='utf-8')
        return 1


def worker_command(request):
    if getattr(sys, 'frozen', False):
        return [sys.executable, '--wordlist-worker', str(request)]
    return [sys.executable, '-m', 'document_search.search.wordlists', str(request)]


def run_build(job, cancelled, report=lambda phase, percent: None, *, command=None):
    """Start the build in a separate process and wait for it; ``report`` receives the progress."""
    from .. import console_process

    target = Path(job['target'])
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='wordlist-worker-', dir=target.parent) as temporary:
        request = Path(temporary) / 'request.json'
        request.write_text(json.dumps(job), encoding='utf-8')
        progress = request.with_name('progress.json')
        cwd = None if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2]
        options = {}
        if os.name == 'nt':
            options['creationflags'] = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
        with console_process.popen(command or worker_command(request), cwd=cwd, purpose='wordlist_build',
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, **options) as worker:
            while worker.poll() is None:
                if cancelled.wait(.2):
                    worker.terminate()
                    worker.wait(10)
                    return None
                try:
                    state = json.loads(progress.read_text(encoding='utf-8'))
                    report(state.get('phase', ''), float(state.get('percent', 0)))
                except (OSError, ValueError):
                    pass
        try:
            result = json.loads(request.with_name('result.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            result = {'ok': False, 'error': WordlistTexts.tr("The build process ended with code %1").replace('%1', str(worker.returncode))}
    if not result.get('ok') or not target.is_file():
        raise OSError(result.get('error') or "Build failed")
    return result


class Hit:
    __slots__ = ('term', 'distance', 'count')

    def __init__(self, term, distance, count):
        self.term, self.distance, self.count = term, distance, count

    def __repr__(self):
        return f'Hit({self.term!r}, {self.distance}, {self.count})'


def _distance():
    """Damerau OSA with an upper limit (-1 above it); editdistpy (C) from Python 3.11, otherwise symspellpy."""
    try:
        from editdistpy import damerau_osa

        return damerau_osa.distance
    except ImportError:
        from symspellpy.editdistance import DistanceAlgorithm, EditDistance

        return EditDistance(DistanceAlgorithm.DAMERAU_OSA).compare


class Engine:
    """SymSpell search from the SQLite file of a language; one connection per thread, read only."""

    def __init__(self, path, code=''):
        self.path = Path(path)
        self.code = code
        self.local = threading.local()
        self.distance = _distance()
        # All connections (one per thread), so that ``close`` can release the file.
        # On Windows an open SQLite file cannot be deleted (``WinError 32``).
        self.connections = []
        self.generation = 0
        self.lock = threading.RLock()
        self.retired = False

    def db(self):
        with self.lock:
            if self.retired:
                raise sqlite3.ProgrammingError("Suggestion search was released")
            held = getattr(self.local, 'db', None)
            if held is None or held[0] != self.generation:
                uri = self.path.resolve().as_uri() + '?mode=ro&immutable=1'
                connection = sqlite3.connect(uri, uri=True, check_same_thread=False)
                try:
                    connection.execute('PRAGMA trusted_schema=OFF')
                except sqlite3.Error:
                    connection.close()
                    raise
                self.connections.append(connection)
                held = self.local.db = (self.generation, connection)
            return held[1]

    @contextmanager
    def reading(self):
        with self.lock:
            yield None if self.retired else self.db()

    def close(self):
        """Close after running queries; later calls may open again."""
        with self.lock:
            self.generation += 1
            connections, self.connections = self.connections, []
            for connection in connections:
                connection.close()

    def retire(self):
        """Old work must not open this file again after its release."""
        with self.lock:
            self.retired = True
            self.close()

    def open(self):
        """Warm up: open the file and read the pages of the tables once."""
        with self.reading() as db:
            if db is not None:
                db.execute('SELECT count FROM words WHERE term=?', ('warmup',)).fetchone()
                db.execute('SELECT terms FROM deletes WHERE key=?', ('warmu',)).fetchone()
                db.execute('SELECT 1 FROM seen WHERE term=?', ('warmup',)).fetchone()
        return self

    def metadata(self):
        with self.reading() as db:
            return {} if db is None else {key: json.loads(value) for key, value in
                                          db.execute('SELECT key, value FROM metadata')}

    def count(self, word):
        with self.reading() as db:
            row = None if db is None else db.execute('SELECT count FROM words WHERE term=?', (word,)).fetchone()
        return row[0] if row else 0

    def __contains__(self, word):
        return self.count(word) > 0

    def listed(self, word):
        """Is ``word`` in the unfiltered list or in the suggestion search?"""
        with self.reading() as db:
            return db is not None and (db.execute('SELECT 1 FROM seen WHERE term=?', (word,)).fetchone() is not None
                                       or db.execute('SELECT 1 FROM words WHERE term=?', (word,)).fetchone() is not None)

    def lookup(self, word, max_distance=DISTANCE):
        """All words with at most ``max_distance`` errors (Damerau OSA), like SymSpell ``ALL``."""
        with self.reading() as db:
            return [] if db is None else self.lookup_in(db, word, max_distance)

    def lookup_in(self, db, word, max_distance):
        keys = {word[:PREFIX]}
        frontier = set(keys)
        for _ in range(max_distance):
            frontier = {item[:index] + item[index + 1:] for item in frontier if len(item) > 1
                        for index in range(len(item))}
            keys |= frontier
        keys = list(keys)
        candidates = set()
        lowest, highest = len(word) - max_distance, len(word) + max_distance
        # Only word lengths within the error distance, row by row (at most CHUNK words each);
        # sqlite releases the GIL between the rows.
        for start in range(0, len(keys), 500):
            chunk = keys[start:start + 500]
            for terms, in db.execute(f'SELECT terms FROM deletes WHERE key IN ({",".join("?" * len(chunk))}) '
                                     'AND length BETWEEN ? AND ?', (*chunk, lowest, highest)):
                candidates.update(terms.split('\t'))
        candidates.update(item for item in keys if lowest <= len(item) <= highest)
        candidates.add(word)
        candidates = [item for item in candidates if item]
        hits = []
        for start in range(0, len(candidates), 900):
            chunk = candidates[start:start + 900]
            for term, count in db.execute(f'SELECT term, count FROM words WHERE term IN ({",".join("?" * len(chunk))})',
                                          chunk):
                distance = self.distance(word, term, max_distance)
                if 0 <= distance <= max_distance:
                    hits.append(Hit(term, distance, count))
        return hits


_engines = {}
_engines_lock = threading.Lock()


def engine_for(path, code=''):
    """Shared ``Engine`` per file (one connection per thread)."""
    path = Path(path).resolve()
    with _engines_lock:
        engine = _engines.get(path)
        if engine is None:
            engine = _engines[path] = Engine(path, code)
        return engine


def _retire_engine(path):
    engine = _engines.pop(path, None)
    if engine is not None:
        engine.retire()
    return engine is not None


def release_engine_paths(paths):
    with _engines_lock:
        for path in paths:
            _retire_engine(Path(path).resolve())


def release_engines(folder):
    """Release the engines below ``folder`` before the test folder is deleted."""
    folder = Path(folder).resolve()
    with _engines_lock:
        return sum(_retire_engine(path) for path in list(_engines) if path.is_relative_to(folder))


STATES = ('waiting', 'loading', 'building', 'ready', 'error', 'no_list')


class WordlistTexts(QObject):
    pass


class Setup:
    """Builds all chosen languages one after another in a thread of its own.

    ``jobs``: ``[(language, SpellingDictionary)]``, main language first. The state per language
    is in ``states`` (only simple assignments; the interface reads it with a timer).
    Until a language is "ready", there is only known/unknown for it."""

    def __init__(self, base, cache, jobs, *, download=download_list, builder=run_build):
        self.base, self.cache = Path(base), Path(cache)
        self.jobs = list(jobs)
        self.download, self.builder = download, builder
        self.cancelled = threading.Event()
        self.thread = None
        self.started = None
        self.finished_at = None
        self.lock = threading.Lock()
        self.added = list(self.jobs)  # not yet taken by the thread; ``extend`` adds languages found later
        self.busy = False
        self.states = {code: self.new_state(code, item) for code, item in self.jobs}

    @staticmethod
    def new_state(code, item):
        return dict(language=item.language, state='waiting' if code in SOURCES else 'no_list',
                    percent=0.0, phase='', size=0, message='', duration_s=None, path='', full=full_list(code))

    def extend(self, jobs):
        """Take over languages found later without stopping the build. ``False``: a known language is gone or has
        other files, so only a new ``Setup`` fits."""
        jobs = list(jobs)
        files = {code: (item.dictionary, item.affix) for code, item in jobs}
        if any(files.get(code) != (item.dictionary, item.affix) for code, item in self.jobs):
            return False
        known = self.states
        extra = [(code, item) for code, item in jobs if code not in known]
        self.states = {code: known.get(code) or self.new_state(code, item) for code, item in jobs}
        self.jobs = jobs
        with self.lock:
            self.added += extra
            idle = bool(extra) and not self.busy
        if idle:
            self.start()
        return True

    def target(self, code, item):
        return engine_path(self.cache, code, item.dictionary, item.affix, list_path(self.base, code))

    def plan(self, jobs=None):
        """Report finished languages at once (without building); returns those still open."""
        pending = []
        for code, item in self.jobs if jobs is None else jobs:
            if code not in SOURCES:
                continue
            path = self.target(code, item) if list_ready(self.base, code) else None
            if path is not None and path.is_file():
                self.ready(code, path, 0.0)
            else:
                pending.append((code, item))
        return pending

    def ready(self, code, path, seconds):
        state = self.states[code]
        try:
            size = Path(path).stat().st_size
        except OSError:
            size = 0
        state.update(state='ready', percent=100.0, phase='', size=size, path=str(path), duration_s=seconds,
                     message='')

    def start(self):
        if self.started is None:
            self.started = time.monotonic()
        self.busy = True
        self.thread = threading.Thread(target=self.run, name='wordlist-setup', daemon=True)
        self.thread.start()
        return self

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def cancel(self):
        self.cancelled.set()

    def run(self):
        try:
            while True:
                with self.lock:
                    jobs, self.added = self.added, []
                    if not jobs or self.cancelled.is_set():
                        self.busy = False
                        return
                self.build(jobs)
        finally:
            self.finished_at = time.monotonic()

    def build(self, jobs):
        from .hunspell import library
        pending = self.plan(jobs)
        if pending and library() is None:
            for code, _ in pending:
                self.states[code].update(state='error', message=WordlistTexts.tr("Hunspell is missing; nothing can be built without it."))
            return
        for code, item in pending:
            if self.cancelled.is_set():
                return
            state = self.states[code]
            begin = time.monotonic()
            try:
                if not list_ready(self.base, code) or digest(list_path(self.base, code)) != SOURCES[code][1]:
                    state.update(state='loading', phase='download', percent=0.0)
                    if self.download(self.base, code, self.cancelled) is None:
                        return
                target = self.target(code, item)
                if not target.is_file():
                    state.update(state='building', phase='build', percent=0.0)

                    def report(phase, percent, state=state):
                        state.update(phase=phase, percent=percent)

                    job = dict(code=code, dictionary=str(item.dictionary), affix=str(item.affix),
                               source=str(list_path(self.base, code)), target=str(target))
                    if self.builder(job, self.cancelled, report) is None:
                        state.update(state='waiting', phase='', percent=0.0)
                        return
                self.ready(code, target, round(time.monotonic() - begin, 1))
                for old in self.cache.glob(f'symspell-{code}-*.sqlite3'):
                    if old != target:
                        try:
                            with _engines_lock:
                                _retire_engine(old.resolve())
                                old.unlink(missing_ok=True)
                        except OSError:
                            pass
            except Exception as error:  # noqa: BLE001 - message on the page "Programs and updates"
                state.update(state='error', phase='', message=str(error)[:300] or type(error).__name__)

    def ready_paths(self):
        return {code: Path(state['path']) for code, state in self.states.items()
                if state['state'] == 'ready' and state['path']}

    def summary(self):
        """For "Programs and updates" and the test run: ``(finished, total)``."""
        counted = [state for state in self.states.values() if state['state'] != 'no_list']
        return sum(state['state'] == 'ready' for state in counted), len(counted)


if __name__ == '__main__':
    raise SystemExit(run_worker(sys.argv[1]))
