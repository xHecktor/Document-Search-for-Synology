"""Real Hunspell (``libhunspell`` 1.7) directly through ``ctypes``.

This module alone decides whether a word is known and how it is spelled
(``known``/``spelling``). An error in ``ctypes`` ends the program without a message;
so fixed rules apply:

- Encoding per dictionary from ``Hunspell_get_dic_encoding``; words that cannot be
  represented in it (or are empty, too long or contain null characters) count as
  unknown without a call.
- One lock per dictionary: a handle does not tolerate simultaneous calls.
- Every list of suggestions is freed with ``Hunspell_free_list``.
- Paths on Windows: the mingw build opens files in the ANSI code page. Order:
  path in the code page (strict), else the 8.3 short name, else a copy in a folder without
  special characters.

If the library is missing, there is no check (no fallback to the Python imitation); the
page "Programs and updates" reports it (``library_state``).
"""
from PySide6.QtCore import QObject
import ctypes
import ctypes.util
import hashlib
import os
from pathlib import Path
import shutil
import sys
import threading

MAX_LETTERS = 100  # Hunspell checks at most 100 characters (MAXWORDLEN); longer counts as unknown
MAX_BYTES = 400
WINDOWS_DLLS = ('libhunspell-1.7-0.dll', 'libstdc++-6.dll', 'libgcc_s_seh-1.dll', 'libwinpthread-1.dll')
BUNDLED_VERSION = '1.7.2'  # vendor/hunspell/win64 (MSYS2, see licenses/hunspell/README.md)
ENCODINGS = {'iso8859-1': 'iso-8859-1', 'iso8859-15': 'iso-8859-15', 'utf-8': 'utf-8', 'utf8': 'utf-8',
             'microsoft-cp1251': 'cp1251', 'koi8-r': 'koi8-r', 'iso8859-2': 'iso-8859-2',
             'iso8859-7': 'iso-8859-7', 'tis620-2533': 'tis-620'}

_library = None
_library_error = ''
_library_lock = threading.Lock()


def application_root():
    """Folder with ``vendor`` (source code) or that of the packaged application (PyInstaller)."""
    if getattr(sys, 'frozen', False):
        return Path(getattr(sys, '_MEIPASS', Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def bundled_folder():
    return application_root() / 'vendor' / 'hunspell' / 'win64'


def library_candidates():
    """Where the library is looked for: Windows bundled, Linux system, Mac Homebrew."""
    if os.name == 'nt':
        return [str(bundled_folder() / WINDOWS_DLLS[0])]
    names = []
    found = ctypes.util.find_library('hunspell-1.7') or ctypes.util.find_library('hunspell')
    if found:
        names.append(found)
    if sys.platform == 'darwin':
        names += [f'{prefix}/lib/libhunspell-1.7.0.dylib' for prefix in ('/opt/homebrew', '/usr/local')]
        names += [f'{prefix}/lib/libhunspell-1.7.dylib' for prefix in ('/opt/homebrew', '/usr/local')]
    else:
        names.append('libhunspell-1.7.so.0')
    return list(dict.fromkeys(names))


def _declare(library):
    library.Hunspell_create.restype = ctypes.c_void_p
    library.Hunspell_create.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
    library.Hunspell_destroy.restype = None
    library.Hunspell_destroy.argtypes = [ctypes.c_void_p]
    library.Hunspell_spell.restype = ctypes.c_int
    library.Hunspell_spell.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    library.Hunspell_get_dic_encoding.restype = ctypes.c_char_p
    library.Hunspell_get_dic_encoding.argtypes = [ctypes.c_void_p]
    library.Hunspell_suggest.restype = ctypes.c_int
    library.Hunspell_suggest.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(ctypes.c_char_p)),
                                         ctypes.c_char_p]
    library.Hunspell_free_list.restype = None
    library.Hunspell_free_list.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(ctypes.c_char_p)),
                                           ctypes.c_int]
    return library


def library():
    """The loaded library or ``None`` (reason in ``library_state()``)."""
    global _library, _library_error
    with _library_lock:
        if _library is not None or _library_error:
            return _library
        errors = []
        for candidate in library_candidates():
            try:
                if os.name == 'nt':
                    folder = str(Path(candidate).parent)
                    if not Path(candidate).is_file():
                        errors.append(f'{candidate}: not found')
                        continue
                    os.add_dll_directory(folder)
                    loaded = ctypes.CDLL(candidate)
                else:
                    loaded = ctypes.CDLL(candidate)
                _library = _declare(loaded)
                return _library
            except (OSError, AttributeError) as error:
                errors.append(f'{Path(candidate).name}: {error}')
        _library_error = '; '.join(errors) or 'libhunspell not found'
        return None


class HunspellTexts(QObject):
    pass


def library_state():
    """``(ready, version, message)`` for "Programs and updates"."""
    loaded = library()
    if loaded is None:
        hint = (HunspellTexts.tr("The bundled Hunspell library is missing.") if os.name == 'nt' else
                HunspellTexts.tr("Hunspell is missing: use “brew install hunspell” on macOS or the package libhunspell-1.7-0 on Linux.")
                if sys.platform == 'darwin' or os.name != 'nt' else '')
        return False, '', (hint + ' ' + _library_error).strip()
    if os.name == 'nt':
        return True, BUNDLED_VERSION, ''
    name = getattr(loaded, '_name', '') or ''
    return True, '1.7' if '1.7' in name else '', ''


def reset_library_for_tests():
    global _library, _library_error
    with _library_lock:
        _library, _library_error = None, ''


def codec(raw):
    name = (raw or b'ISO8859-1').decode('ascii', 'replace').strip()
    key = name.casefold()
    value = ENCODINGS.get(key, key)
    try:
        import codecs
        codecs.lookup(value)
        return value
    except LookupError:
        return 'iso-8859-1'


def short_path(path):
    """8.3 short name (ASCII only) if the drive keeps short names; otherwise ``None``."""
    try:
        from ctypes import wintypes
        function = ctypes.windll.kernel32.GetShortPathNameW
        function.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        function.restype = wintypes.DWORD
        buffer = ctypes.create_unicode_buffer(1024)
        length = function(str(path), buffer, 1024)
    except (AttributeError, OSError):
        return None
    value = buffer.value if 0 < length < 1024 else ''
    return value if value and value.isascii() else None


def ascii_copy_folder():
    from ..data_paths import data_root
    return data_root() / 'cache' / 'hunspell'


def native_paths(affix, dictionary, *, copy_folder=None):
    """Byte paths for ``Hunspell_create``. On Windows code page, short name or copy."""
    affix, dictionary = os.path.abspath(affix), os.path.abspath(dictionary)
    if os.name != 'nt':
        return os.fsencode(affix), os.fsencode(dictionary)
    result = []
    for path in (affix, dictionary):
        try:
            result.append(path.encode('mbcs', 'strict'))
            continue
        except (UnicodeEncodeError, LookupError):
            pass
        short = short_path(path)
        if short:
            result.append(short.encode('ascii'))
            continue
        result = None
        break
    if result is not None:
        return tuple(result)
    folder = Path(copy_folder or ascii_copy_folder())
    digest = hashlib.sha256((affix + '\0' + dictionary).encode('utf-8', 'surrogatepass')).hexdigest()[:16]
    target = folder / digest
    target.mkdir(parents=True, exist_ok=True)
    copies = []
    for source, name in ((affix, 'dictionary.aff'), (dictionary, 'dictionary.dic')):
        copy = target / name
        info = os.stat(source)
        if not copy.is_file() or copy.stat().st_size != info.st_size or copy.stat().st_mtime_ns < info.st_mtime_ns:
            shutil.copyfile(source, copy)
        text = str(copy)
        try:
            copies.append(text.encode('mbcs', 'strict'))
        except (UnicodeEncodeError, LookupError):
            raise OSError("No path without special characters available for Hunspell") from None
    return tuple(copies)


class Speller:
    """One Hunspell dictionary with its own lock."""

    def __init__(self, affix, dictionary, *, language='', copy_folder=None):
        self.language = language
        self.lock = threading.Lock()
        self.handle = None
        self.lib = library()
        if self.lib is None:
            raise OSError("libhunspell missing")
        for path in (affix, dictionary):
            if not Path(path).is_file():
                raise OSError(f'{Path(path).name} missing')
        paths = native_paths(affix, dictionary, copy_folder=copy_folder)
        handle = self.lib.Hunspell_create(*paths)
        if not handle:
            raise OSError("Hunspell could not load the dictionary")
        self.handle = handle
        self.encoding = codec(self.lib.Hunspell_get_dic_encoding(handle))

    def encode(self, word):
        if not isinstance(word, str) or not word or len(word) > MAX_LETTERS or '\0' in word:
            return None
        try:
            raw = word.encode(self.encoding)
        except (UnicodeEncodeError, LookupError):
            return None
        return raw if len(raw) <= MAX_BYTES else None

    def check(self, word):
        raw = self.encode(word)
        if raw is None:
            return False
        with self.lock:
            if not self.handle:
                return False
            return self.lib.Hunspell_spell(self.handle, raw) != 0

    def suggest(self, word):
        raw = self.encode(word)
        if raw is None:
            return []
        entries = ctypes.POINTER(ctypes.c_char_p)()
        with self.lock:
            if not self.handle:
                return []
            count = self.lib.Hunspell_suggest(self.handle, ctypes.byref(entries), raw)
            try:
                return [entries[index].decode(self.encoding, 'replace') for index in range(max(0, count))
                        if entries[index] is not None]
            finally:
                self.lib.Hunspell_free_list(self.handle, ctypes.byref(entries), max(0, count))

    def known(self, word):
        """Known means: Hunspell accepts the word in lower case or with a capital first letter."""
        return self.spelling(word) is not None

    def spelling(self, word):
        """Spelling of a known word: lower case, or capitalized (if only that is accepted);
        ``None`` if unknown."""
        lower = word.lower()  # not casefold: "ß" would not stay "ß"
        if self.check(lower):
            return lower
        capital = lower[:1].upper() + lower[1:]
        if capital != lower and self.check(capital):
            return capital
        return None

    def close(self):
        with self.lock:
            if self.handle and self.lib is not None:
                self.lib.Hunspell_destroy(self.handle)
            self.handle = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


_spellers = {}
_spellers_lock = threading.Lock()


def _identity(item):
    paths = []
    for path in (item.affix, item.dictionary):
        try:
            info = os.stat(path)
            paths.append((str(path), info.st_size, info.st_mtime_ns))
        except OSError:
            paths.append((str(path), -1, -1))
    return tuple(paths)


def speller_for(item):
    """Shared Hunspell object per dictionary (``SpellingDictionary``); ``None`` if it does
    not load. Loaded once per state of the dictionary (measured: 0.2 s for five languages)."""
    key = _identity(item)
    with _spellers_lock:
        if key in _spellers:
            return _spellers[key]
        lock = _spellers.setdefault(('lock',) + key, threading.Lock())
    with lock:
        with _spellers_lock:
            if key in _spellers:
                return _spellers[key]
        try:
            speller = Speller(item.affix, item.dictionary, language=item.language)
        except OSError:
            speller = None
        with _spellers_lock:
            _spellers[key] = speller
        return speller


def loaded(item):
    with _spellers_lock:
        return _spellers.get(_identity(item)) is not None


def known_in(items, word):
    """Languages (codes) from ``items`` whose Hunspell accepts ``word``."""
    found = []
    for item in items:
        speller = speller_for(item)
        if speller is not None and speller.known(word):
            found.append(item.language.split('-')[0])
    return found
