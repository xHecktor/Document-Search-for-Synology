"""Use extended Win32 paths at file operations, keeping display paths ordinary."""
import ntpath
import os

MAX_WIN32_PATH = 260


def path_length(path):
    return len(os.fspath(path).encode('utf-16-le', 'surrogatepass')) // 2


def native_path(path, *, windows=None):
    value = os.fspath(path)
    if windows is None:
        windows = os.name == 'nt'
    if not windows or path_length(value) < MAX_WIN32_PATH or value.startswith('\\\\?\\'):
        return value
    absolute = ntpath.abspath(value)
    if absolute.startswith('\\\\'):
        return '\\\\?\\UNC\\' + absolute[2:]
    return '\\\\?\\' + absolute
