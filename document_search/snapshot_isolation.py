"""Isolation of text snapshots from the computer and the user profile.

A text snapshot of the test run builds windows with invented values and
compares their texts with a German reference. On a real computer the windows
would also pick up what the profile and the computer bring along: saved layout
values, the work data of the application, installed programs and dictionaries,
the network. ``isolated()`` cuts these influences for the duration of a
snapshot, so that a computer with a used profile gives the same result as an
empty CI computer:

- the profile folders (``HOME``, ``LOCALAPPDATA``, ``APPDATA``, XDG folders),
  the program folders and ``PATH`` point to an empty temporary folder;
- reading below the program folders is refused, as are the invented Windows
  program paths of the snapshots on other systems (a real installation at the
  same place must not show its size or its dictionaries). The profile folders
  stay readable: the snapshot no longer finds them, and the running application
  may go on reading its own data in other threads;
- the layout store of the kit and the store of earlier versions (registry under
  Windows) are empty files of the snapshot;
- network connections and the Windows registry are refused;
- diagnosis events go to a temporary log, the real log is not written;
- new tasks are not announced to task observers such as the Testlauf runner
  (``TASK_EVENTS``), so the errors of invented windows do not reach its report;
- numbers are written as in the region of the references ("C"), not as in the
  region of the computer (a German Windows writes "1,02 KB");
- the searches of a snapshot keep their own load reports (``search_load``): the
  report of the running application's search stays current and open, and the
  reports of the snapshot are written nowhere, also when they end later.

Afterwards everything is as before. The frame can be nested; only the outer
one acts.
"""

from contextlib import ExitStack, contextmanager
import errno
import builtins
import os
from pathlib import Path
import re
import site
import socket
import sys
import tempfile
import threading

_DEPTH = 0
_LOCK = threading.Lock()

PROFILE_VARIABLES = ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "XDG_DATA_HOME", "XDG_CONFIG_HOME",
                     "XDG_CACHE_HOME", "XDG_STATE_HOME")
PROGRAM_VARIABLES = ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData")
# Program and dictionary folders of other systems that hold real installations.
SYSTEM_FOLDERS = ("/usr/share/libreoffice", "/usr/lib/libreoffice", "/opt", "/usr/share/hunspell",
                  "/usr/share/myspell", "/usr/share/mythes", "/usr/share/tesseract-ocr", "/Applications")
WINDOWS_FOLDERS = ("C:\\Program Files", "C:\\Program Files (x86)", "C:\\ProgramData")
_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")


def _key(path):
    return os.path.normcase(os.path.abspath(path))


def _inside(path, folder):
    return path == folder or path.startswith(folder.rstrip("\\/") + os.sep)


class _Guard:
    """Decide which paths a snapshot may read: the longest matching folder wins."""

    def __init__(self, root):
        denied = [os.environ.get(name) for name in PROGRAM_VARIABLES]
        denied.extend(WINDOWS_FOLDERS if os.name == "nt" else SYSTEM_FOLDERS)
        allowed = [str(root), tempfile.gettempdir(), str(Path(__file__).resolve().parents[1]),
                   sys.prefix, sys.base_prefix, sys.exec_prefix, *site.getsitepackages()]
        try:
            allowed.append(site.getusersitepackages())
        except AttributeError:
            pass
        self.denied = sorted({_key(folder) for folder in denied if folder}, key=len, reverse=True)
        self.allowed = sorted({_key(folder) for folder in allowed if folder}, key=len, reverse=True)

    def refused(self, path):
        if isinstance(path, int):
            return False
        try:
            text = os.fsdecode(os.fspath(path))
        except TypeError:
            return False
        if os.name != "nt" and _DRIVE.match(text):
            return True
        key = _key(text)
        denied = next((len(folder) for folder in self.denied if _inside(key, folder)), -1)
        if denied < 0:
            return False
        allowed = next((len(folder) for folder in self.allowed if _inside(key, folder)), -1)
        return denied > allowed


def _missing(path):
    return FileNotFoundError(errno.ENOENT, "Not available in a text snapshot", os.fsdecode(os.fspath(path)))


@contextmanager
def _file_guard(guard):
    originals = {}

    def swap(owner, name, replacement):
        originals[(owner, name)] = getattr(owner, name)
        setattr(owner, name, replacement)

    def raising(function):
        def guarded(path=".", *args, **kwargs):
            if guard.refused(path):
                raise _missing(path)
            return function(path, *args, **kwargs)
        return guarded

    def answering(function, answer):
        def guarded(path, *args, **kwargs):
            if guard.refused(path):
                return answer
            return function(path, *args, **kwargs)
        return guarded

    for name in ("stat", "lstat", "scandir", "listdir"):
        swap(os, name, raising(getattr(os, name)))
    swap(os, "access", answering(os.access, False))
    for name in ("exists", "lexists", "isfile", "isdir"):
        swap(os.path, name, answering(getattr(os.path, name), False))
    swap(builtins, "open", raising(builtins.open))
    try:
        yield
    finally:
        for (owner, name), value in originals.items():
            setattr(owner, name, value)


def _library_folders():
    import PySide6
    import shiboken6

    folders = [Path(PySide6.__file__).parent, Path(shiboken6.__file__).parent]
    for prefix in dict.fromkeys((sys.prefix, sys.base_prefix, sys.exec_prefix)):
        folders.extend((Path(prefix), Path(prefix) / "DLLs", Path(prefix) / "Library" / "bin"))
    return [str(folder) for folder in dict.fromkeys(folders) if folder.is_dir()]


@contextmanager
def _environment(root):
    names = (*PROFILE_VARIABLES, *PROGRAM_VARIABLES, "PATH")
    saved = {name: os.environ.get(name) for name in names}
    home = root / "profile"
    folders = dict(HOME=home, USERPROFILE=home, LOCALAPPDATA=home / "local", APPDATA=home / "roaming",
                   XDG_DATA_HOME=home / "local", XDG_CONFIG_HOME=home / "config", XDG_CACHE_HOME=home / "cache",
                   XDG_STATE_HOME=home / "state", ProgramData=root / "programdata", PATH=root / "bin")
    folders.update({name: root / "programs" for name in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")})
    for folder in folders.values():
        folder.mkdir(parents=True, exist_ok=True)
    try:
        for name, folder in folders.items():
            os.environ[name] = str(folder)
        # Qt loads plugins such as the SVG icon engine later and finds their libraries through PATH
        # (Windows); the folders of Python and Qt hold no external programs.
        os.environ["PATH"] = os.pathsep.join((str(folders["PATH"]), *_library_folders()))
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@contextmanager
def _no_network():
    def refused(*args, **kwargs):
        raise ConnectionRefusedError(errno.ECONNREFUSED, "No network in a text snapshot")

    saved = (socket.create_connection, socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex)
    socket.create_connection = refused
    socket.getaddrinfo = refused
    socket.socket.connect = refused
    socket.socket.connect_ex = refused
    try:
        yield
    finally:
        (socket.create_connection, socket.getaddrinfo,
         socket.socket.connect, socket.socket.connect_ex) = saved


@contextmanager
def _no_registry():
    if os.name != "nt":
        yield
        return
    import winreg

    def refused(*args, **kwargs):
        raise FileNotFoundError(errno.ENOENT, "No registry in a text snapshot")

    names = ("OpenKey", "OpenKeyEx", "ConnectRegistry", "QueryValueEx", "EnumKey", "QueryInfoKey")
    saved = {name: getattr(winreg, name) for name in names}
    for name in names:
        setattr(winreg, name, refused)
    try:
        yield
    finally:
        for name, value in saved.items():
            setattr(winreg, name, value)


@contextmanager
def _layout_stores(root):
    from PySide6.QtCore import QSettings

    from .ui import layout_store
    from .ui.kit import style

    saved_kit = style._LAYOUT_SETTINGS
    style.set_layout_settings(QSettings(str(root / "layout.ini"), QSettings.Format.IniFormat))
    saved_legacy = layout_store.replace_legacy_layout(
        QSettings(str(root / "legacy-layout.ini"), QSettings.Format.IniFormat))
    try:
        yield
    finally:
        layout_store.replace_legacy_layout(saved_legacy)
        style.set_layout_settings(saved_kit)


@contextmanager
def _diagnosis_log(root):
    from . import diagnostics

    logger = diagnostics.LOGGER
    saved_handlers, saved_level = list(logger.handlers), logger.level
    for handler in saved_handlers:
        logger.removeHandler(handler)
    # ``configure`` closes the handlers it finds; the real ones are detached above.
    diagnostics.configure(root / "logs")
    try:
        yield
    finally:
        diagnostics.shutdown()
        for handler in saved_handlers:
            logger.addHandler(handler)
        logger.setLevel(saved_level)


@contextmanager
def _unobserved_tasks():
    from .ui.workers import TASK_EVENTS

    TASK_EVENTS.unobserved += 1
    try:
        yield
    finally:
        TASK_EVENTS.unobserved -= 1


def _discard(*args, **values):
    return None


@contextmanager
def _search_load():
    from .search import search_load

    created = []
    original = search_load.begin

    def begin(emit=None, quiet_s=search_load.QUIET_S):
        load = search_load.SearchLoad(_discard, quiet_s)
        with search_load._LOCK:
            previous, search_load._CURRENT = search_load._CURRENT, load
        if any(previous is earlier for earlier in created):
            previous.close()
        created.append(load)
        return load

    with search_load._LOCK:
        saved = search_load._CURRENT
    search_load.begin = begin
    try:
        # Requests of the snapshot before its first search start must not count for the running search.
        begin()
        yield
    finally:
        search_load.begin = original
        with search_load._LOCK:
            if any(search_load._CURRENT is load for load in created):
                search_load._CURRENT = saved
        for load in created:
            load.close()


@contextmanager
def _number_region():
    from PySide6.QtCore import QLocale

    saved = QLocale()
    QLocale.setDefault(QLocale.c())
    try:
        yield
    finally:
        QLocale.setDefault(saved)


@contextmanager
def isolated():
    """Run the block without influence of the computer and the user profile (see the module text)."""
    global _DEPTH
    with _LOCK:
        outer = _DEPTH == 0
        _DEPTH += 1
    try:
        if not outer:
            yield None
            return
        with tempfile.TemporaryDirectory(prefix="snapshot-") as directory, ExitStack() as stack:
            root = Path(directory)
            guard = _Guard(root)
            stack.enter_context(_environment(root))
            stack.enter_context(_layout_stores(root))
            stack.enter_context(_diagnosis_log(root))
            stack.enter_context(_no_network())
            stack.enter_context(_no_registry())
            stack.enter_context(_unobserved_tasks())
            stack.enter_context(_number_region())
            stack.enter_context(_search_load())
            stack.enter_context(_file_guard(guard))
            yield root
    finally:
        with _LOCK:
            _DEPTH -= 1
