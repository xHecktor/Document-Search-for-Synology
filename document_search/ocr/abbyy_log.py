"""Read the logs that an ABBYY Hot Folder writes next to its results."""
import re


def decode_log(data):
    if data.startswith((b'\xff\xfe',b'\xfe\xff')):return data.decode('utf-16')
    try:return data.decode('utf-8-sig')
    except UnicodeError:return data.decode('cp1252')


LOG_ERROR=re.compile(r'^\s*(?:\d{1,2}\.\d{1,2}\.\d{4},\s*\d{1,2}:\d{2}:\d{2}\s+)?((?:Fehler|Error)\b(?!\s*/).*)$')


def log_errors(text):
    """Return causes without the optional measured date/time prefix."""
    return tuple(match[1] for line in text.splitlines() if (match:=LOG_ERROR.match(line)))


def logs(root):
    return {path:(path.stat().st_mtime_ns,path.stat().st_size) for path in root.glob('Hot Folder Log*.txt') if path.is_file() and not path.is_symlink()}
