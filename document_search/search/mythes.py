"""Read thesauri shipped with installed LibreOffice language packages."""
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property, lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile

LANGUAGE_FILE = re.compile(r'th_([a-z]{2,3}(?:[_-][a-zA-Z0-9]+)*)\.dat', re.I)
MAX_INDEX = 32 * 1024 * 1024
MAX_LINE = 64 * 1024


@lru_cache(maxsize=8192)
def affix_pattern(pattern):
    try:
        return re.compile(pattern, re.I)
    except re.error:
        return None


def matches_affix(pattern, word):
    compiled = affix_pattern(pattern)
    return compiled is not None and compiled.search(word) is not None


def installation_roots():
    if os.name == 'nt':
        import winreg

        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
                try:
                    with winreg.OpenKey(hive, r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\soffice.exe',
                                        0, winreg.KEY_READ | view) as key:
                        executable, _ = winreg.QueryValueEx(key, None)
                    if isinstance(executable, str) and executable:
                        yield Path(executable).parent.parent
                except OSError:
                    pass
                try:
                    with winreg.OpenKey(hive, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',
                                        0, winreg.KEY_READ | view) as uninstall:
                        for index in range(winreg.QueryInfoKey(uninstall)[0]):
                            try:
                                with winreg.OpenKey(uninstall, winreg.EnumKey(uninstall, index)) as product:
                                    display_name, _ = winreg.QueryValueEx(product, 'DisplayName')
                                    if isinstance(display_name, str) and display_name.startswith('LibreOffice'):
                                        location, _ = winreg.QueryValueEx(product, 'InstallLocation')
                                        if isinstance(location, str) and location:
                                            yield Path(location)
                            except OSError:
                                continue
                except OSError:
                    continue
        for name in ('ProgramFiles', 'ProgramFiles(x86)', 'ProgramW6432'):
            if folder := os.environ.get(name):
                yield Path(folder) / 'LibreOffice'
    else:
        yield Path('/usr/share/libreoffice')
    if executable := shutil.which('soffice'):
        yield Path(executable).resolve().parent.parent


@dataclass(frozen=True)
class MyThes:
    language: str
    data: Path
    index: Path
    indexed_path: Path | None = None

    @cached_property
    def indexed_words(self):
        from .vocabulary_index import IndexedWords
        return IndexedWords(self.indexed_path)

    @cached_property
    def entries(self):
        if self.indexed_path is not None:
            return '', self.indexed_words
        try:
            if self.index.stat().st_size > MAX_INDEX:
                return '', {}
            with self.index.open('rb') as index:
                encoding = index.readline(128).strip().decode('ascii')
                count = int(index.readline(32))
                if not 0 <= count <= min(1_000_000, self.index.stat().st_size // 4):
                    return '', {}
                offsets = {}
                for _ in range(count):
                    line = index.readline(MAX_LINE).decode(encoding).rstrip('\r\n')
                    name, separator, offset = line.rpartition('|')
                    if not separator:
                        return '', {}
                    offsets[name.casefold()] = int(offset)
                return encoding, offsets
        except (OSError, ValueError, LookupError):
            return '', {}

    def contains(self, word):
        return word.casefold() in self.entries[1]

    def senses(self, word):
        if self.indexed_path is not None:
            return tuple(map(tuple, self.indexed_words.get(word.casefold(), ())))
        encoding, offsets = self.entries
        key = word.casefold()
        if key not in offsets:
            return ()
        try:
            with self.data.open('rb') as data:
                if data.readline(128).strip().decode('ascii').lower() == encoding.lower():
                    return self.read_senses(data, key, encoding, offsets[key])
        except (OSError, ValueError, LookupError):
            pass
        return ()

    @staticmethod
    def read_senses(data, key, encoding, offset):
        data.seek(offset)
        name, _, senses = data.readline(MAX_LINE).decode(encoding).strip().rpartition('|')
        if name.casefold() != key or not 0 <= int(senses) <= 500:
            return ()
        senses_found = []
        for _ in range(int(senses)):
            fields = data.readline(MAX_LINE).decode(encoding).strip().split('|')
            found = {}
            for term in fields[1:]:
                labels = re.findall(r'\(([^()]*)\)', term.casefold())
                if any(label.strip() in {'antonym', 'generic term', 'similar term'} for label in labels):
                    continue
                term = re.sub(r'\s*\([^)]*\)', '', term).strip()
                if term and len(term) <= 80 and term.casefold() != key:
                    found.setdefault(term.casefold(), term)
            senses_found.append(tuple(found.values()))
        return tuple(senses_found)

    def iter_senses(self):
        encoding, offsets = self.entries
        with self.data.open('rb') as data:
            if data.readline(128).strip().decode('ascii').lower() != encoding.lower():
                return
            for key, offset in offsets.items():
                try:
                    yield key, self.read_senses(data, key, encoding, offset)
                except (ValueError, LookupError):
                    yield key, ()

    def lookup(self, word):
        return tuple(dict.fromkeys(term for sense in self.senses(word) for term in sense))

    def license_text(self):
        try:
            files = sorted(self.data.parent.iterdir())
        except OSError:
            return ''
        for path in files:
            if path.name.lower().startswith(('license', 'copying', 'copyright', 'readme_th')):
                if path.suffix.lower() not in ('', '.txt', '.md'):
                    continue
                try:
                    if path.is_file() and path.stat().st_size <= 256 * 1024:
                        return path.read_text(encoding='utf-8-sig', errors='replace')
                except OSError:
                    continue
        return ''


from PySide6.QtCore import QObject


class MythesTexts(QObject):
    pass


# Names of dictionary languages and regions; called when shown.
LANGUAGES = {
    'de': lambda: MythesTexts.tr('German'), 'en': lambda: MythesTexts.tr('English'), 'fr': lambda: MythesTexts.tr('French'),
    'es': lambda: MythesTexts.tr('Spanish'), 'it': lambda: MythesTexts.tr('Italian'), 'nl': lambda: MythesTexts.tr('Dutch'),
    'pl': lambda: MythesTexts.tr('Polish'), 'pt': lambda: MythesTexts.tr('Portuguese'), 'ru': lambda: MythesTexts.tr('Russian'),
    'cs': lambda: MythesTexts.tr('Czech'),
}
REGIONS = {
    'us': lambda: MythesTexts.tr('USA'), 'gb': lambda: MythesTexts.tr('United Kingdom'), 'de': lambda: MythesTexts.tr('Germany'),
    'ch': lambda: MythesTexts.tr('Switzerland'), 'at': lambda: MythesTexts.tr('Austria'),
}


def language_name(code, *, detail=False):
    """Name of a dictionary language; ``detail=True`` adds region and code, ``detail='region'`` only the region."""
    language, _, suffix = code.partition('-')
    from PySide6.QtCore import QLocale
    locale = QLocale(code.replace('-', '_'))
    known = LANGUAGES.get(language)
    name = known() if known else locale.nativeLanguageName() or language
    if not detail:
        return name
    known = REGIONS.get(suffix.split('-')[0].lower())
    region = known() if known else locale.nativeTerritoryName()
    if detail == 'region':
        #: Dictionary language: %1 language, %2 region, as in "German (Switzerland)".
        return MythesTexts.tr('%1 (%2)').replace('%1', name).replace('%2', region) if suffix and region else name
    if suffix and region:
        #: Dictionary language: %1 language, %2 region, %3 code such as de-CH.
        return MythesTexts.tr('%1 (%2), %3').replace('%1', name).replace('%2', region).replace('%3', code)
    #: Dictionary language: %1 language, %2 code such as de.
    return MythesTexts.tr('%1, %2').replace('%1', name).replace('%2', code)


def _split_flags(value, flag_mode):
    if flag_mode == 'num':
        return value.split(',')
    if flag_mode == 'long':
        return [value[i:i + 2] for i in range(0, len(value), 2)]
    return list(value)


def _affix_rules(rules):
    """``(kind, flag, stripped, appended, condition, combines with the other kind)`` per rule."""
    result = []
    classes = {}
    for line in rules:
        parts = line.split()
        if len(parts) == 4 and parts[0] in {'PFX', 'SFX'}:
            classes[parts[0], parts[1]] = parts[2] == 'Y'
        if len(parts) < 5 or parts[0] not in {'PFX', 'SFX'}:
            continue
        kind, flag, strip, append, condition = parts[:5]
        append = append.split('/')[0]
        pattern = '^' + condition if kind == 'PFX' else condition + '$'
        result.append((kind, flag, '' if strip == '0' else strip.casefold(),
                       '' if append == '0' else append.casefold(), pattern,
                       classes.get((kind, flag), False)))
    return tuple(result)


def _restrictions(rules, flag_mode):
    restrictions = dict(line.split()[:2] for line in rules
                        if line.split() and line.split()[0] in {
                            'NEEDAFFIX', 'FORBIDDENWORD', 'ONLYINCOMPOUND', 'COMPOUNDFLAG',
                            'COMPOUNDBEGIN', 'COMPOUNDMIDDLE', 'COMPOUNDEND', 'COMPOUNDMIN',
                            'COMPOUNDWORDMAX', 'COMPOUNDFORBIDFLAG', 'CHECKCOMPOUNDPATTERN'}
                        and len(line.split()) >= 2)
    compound_rules = [line.split()[1] for line in rules if line.startswith('COMPOUNDRULE ')]
    if len(compound_rules) > 1:
        restrictions['COMPOUNDRULE'] = compound_rules[1:]
        restrictions['FLAG'] = flag_mode
    return restrictions


@dataclass(frozen=True)
class SpellingDictionary:
    """Hunspell dictionary from LibreOffice. Checked with the real Hunspell (``hunspell.py``);
    only the lookup in the index for word forms (``derives_suffix``) stays here."""
    language: str
    dictionary: Path
    affix: Path
    cache_directory: Path | None = None
    indexed_path: Path | None = None

    def cache_path(self):
        if self.cache_directory is None:
            return None
        paths = [path.resolve() for path in (self.dictionary, self.affix)]
        fingerprints = [(str(path), info.st_size, info.st_mtime_ns)
                        for path in paths for info in (path.stat(),)]
        identity = hashlib.sha256(json.dumps(fingerprints).encode()).hexdigest()
        pair = hashlib.sha256(json.dumps([str(path) for path in paths]).encode()).hexdigest()
        return self.cache_directory / f'{pair}-{identity}.json'

    @cached_property
    def lexicon(self):
        if self.indexed_path is not None:
            from .vocabulary_index import HunspellAffixes, HunspellStems
            words = HunspellStems(self.indexed_path)
            return words, HunspellAffixes(words, 'PFX'), HunspellAffixes(words, 'SFX'), words.meta('restrictions')
        cache = None
        try:
            cache = self.cache_path()
            if cache is not None and cache.stat().st_size <= 8 * MAX_INDEX:
                with cache.open(encoding='utf-8') as stream:
                    version, rules, restrictions = json.loads(stream.readline())
                    if version == 3:
                        words = dict(json.loads(line) for line in stream)
                        return self.index_lexicon(words, rules, restrictions)
        except (OSError, ValueError, TypeError, AttributeError, re.error):
            pass

        words, rules, restrictions = self.parse_lexicon()
        if cache is not None and words:
            temporary = None
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(mode='w', encoding='utf-8', dir=cache.parent, delete=False) as stream:
                    temporary = Path(stream.name)
                    stream.write(json.dumps((3, rules, restrictions), ensure_ascii=False) + '\n')
                    for word, flags in words.items():
                        stream.write(json.dumps((word, sorted(flags)), ensure_ascii=False) + '\n')
                os.replace(temporary, cache)
                if self.cache_path() == cache:
                    for obsolete in cache.parent.glob(cache.name.split('-')[0] + '-*.json'):
                        if obsolete != cache:
                            obsolete.unlink(missing_ok=True)
            except OSError:
                pass
            finally:
                if temporary is not None:
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        pass
        return self.index_lexicon(words, rules, restrictions)

    @staticmethod
    def index_lexicon(words, rules, restrictions):
        prefixes, suffixes = defaultdict(list), defaultdict(list)
        for kind, flag, strip, append, pattern, cross in rules:
            index = prefixes if kind == 'PFX' else suffixes
            index[append].append((flag, strip, pattern, cross))
        stems = {word: frozenset(flags) for word, flags in words.items()} if isinstance(words, dict) else words
        return stems, prefixes, suffixes, restrictions

    def parse_lexicon(self, *, spellings=None):
        """``(words with their flags, affix rules, restrictions)``; empty if the files cannot be read."""
        try:
            if max(self.dictionary.stat().st_size, self.affix.stat().st_size) > MAX_INDEX:
                return {}, (), {}
            affix = self.affix.read_bytes()
            encoding = re.search(rb'(?m)^SET\s+([^\s]+)', affix)
            codec = encoding[1].decode('ascii') if encoding else 'utf-8'
            rules = affix.decode(codec).splitlines()
            flag_mode = next((line.split()[1] for line in rules if line.startswith('FLAG ')), '')
            words = self._read_words(codec, rules, flag_mode, spellings)
            return words, _affix_rules(rules), _restrictions(rules, flag_mode)
        except (OSError, ValueError, LookupError):
            return {}, (), {}

    def _read_words(self, codec, rules, flag_mode, spellings):
        """Flags per word in lower case; ``spellings`` collects the written forms of the usable entries."""
        aliases = [_split_flags(line.split()[1], flag_mode) for line in rules
                   if line.startswith('AF ') and len(line.split()) == 2][1:]
        excluded = {line.split()[1] for line in rules if len(line.split()) >= 2 and
                    line.split()[0] in {'FORBIDDENWORD', 'NEEDAFFIX', 'ONLYINCOMPOUND'}}
        words = defaultdict(set)
        unrestricted = set()
        with self.dictionary.open(encoding=codec) as stream:
            next(stream, '')
            for line in stream:
                items = re.split(r'(?<!\\)/', line.strip().split(maxsplit=1)[0], maxsplit=1) if line.strip() else []
                if not items:
                    continue
                spelling = items[0].replace(r'\/', '/')
                word = spelling.casefold()
                value = items[1] if len(items) > 1 else ''
                if aliases and value.isdecimal() and 0 < int(value) <= len(aliases):
                    entry_flags = set(aliases[int(value) - 1])
                else:
                    entry_flags = set(_split_flags(value, flag_mode)) if value else set()
                if not entry_flags & excluded:
                    if spellings is not None:
                        spellings.setdefault(word, set()).add(spelling)
                    unrestricted.add(word)
                words[word].update(entry_flags)
        for word in unrestricted:
            words[word].difference_update(excluded)
        return words

    def derives_suffix(self, word, form):
        stem, target = word.casefold(), form.casefold()
        stems, _, suffixes, restrictions = self.lexicon
        flags = stems.get(stem, frozenset())
        excluded = {restrictions.get(key) for key in ('FORBIDDENWORD', 'ONLYINCOMPOUND')}
        if flags & excluded:
            return False
        for length in range(len(target) + 1):
            head, suffix = target[:length], target[length:]
            for flag, stripped, condition, _ in suffixes.get(suffix, ()):
                if flag in flags and head + stripped == stem and matches_affix(condition, stem):
                    return True
        return False

def discover_spelling(roots=None, *, executable='', cache_directory=None):
    dictionaries = {}
    for root in dictionary_roots(roots, executable):
        for path in sorted((root / 'share' / 'extensions').glob('*/*.dic')):
            affix = path.with_suffix('.aff')
            code = path.stem.replace('_', '-').lower()
            if re.fullmatch(r'[a-z]{2,3}(?:-[a-z0-9]+)*', code) and affix.is_file():
                dictionaries.setdefault(path, SpellingDictionary(code, path, affix, cache_directory))
    return tuple(dictionaries.values())


def dictionary_roots(roots, executable):
    if roots is None:
        roots = tuple(installation_roots())
        if executable and Path(executable).is_file():
            roots = (*roots, Path(executable).resolve().parent.parent)
    return roots


def discover(roots=None, *, executable=''):
    results = {}
    for root in dictionary_roots(roots, executable):
        dictionaries = root / 'share' / 'extensions'
        for data in sorted(dictionaries.glob('*/th_*.dat')):
            match = LANGUAGE_FILE.fullmatch(data.name)
            index = data.with_suffix('.idx')
            if match and index.is_file():
                language = match[1].replace('_', '-').lower()
                try:
                    identity = data.resolve()
                except (OSError, RuntimeError):
                    continue
                results.setdefault(identity, MyThes(language, data, index))
    return tuple(results.values())
