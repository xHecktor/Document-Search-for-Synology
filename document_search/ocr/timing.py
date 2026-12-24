"""Measured OCR time per page, for Settings and the start button.

Stored is the time per page on one core (run time × parallel pages ÷
pages) as a moving average, separate by engine and route. The estimate for
another number of parallel pages follows from it.
"""
import json
import threading
from pathlib import Path

from PySide6.QtCore import QObject

from ..config.legacy_names import OCR_TIMES_FILE
from ..formatting import number

DEFAULT_SECONDS = 5.0          # Tesseract, 300 dpi, per page and core (measured on Windows with 0.42.0)
WEIGHT = 0.3
ROUTES = ('ocr', 'overlay', 'rebuild')
_LOCK = threading.Lock()


class OcrTimingTexts(QObject):
    pass


def path():
    from ..data_paths import data_root
    target = Path(data_root()) / 'ocr-times.json'
    if not target.exists():
        try:  # file of 0.47.0 and earlier
            target.with_name(OCR_TIMES_FILE).rename(target)
        except OSError:
            pass
    return target


_CACHE = {}


def _load(target):
    """Read only when the file has changed; the PDF check asks on every selection."""
    try:
        stamp = target.stat().st_mtime_ns
    except OSError:
        return {}
    cached = _CACHE.get(str(target))
    if cached and cached[0] == stamp:
        return dict(cached[1])
    try:
        values = json.loads(target.read_text(encoding='utf-8'))
        values = values if isinstance(values, dict) else {}
    except (OSError, ValueError):
        values = {}
    _CACHE[str(target)] = (stamp, values)
    return dict(values)


def record(engine, route, pages, seconds, workers, target=None):
    if route not in ROUTES or pages <= 0 or seconds <= 0 or workers <= 0:
        return
    target = target or path()
    single = seconds * min(workers, pages) / pages
    with _LOCK:
        values = _load(target)
        for key in (f'{engine}:{route}', route):
            entry = values.get(key) if isinstance(values.get(key), dict) else {}
            previous = entry.get('seconds')
            value = single if not isinstance(previous, (int, float)) else (1 - WEIGHT) * previous + WEIGHT * single
            values[key] = {'seconds': round(value, 3), 'runs': int(entry.get('runs', 0)) + 1}
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            staging = target.with_suffix('.tmp')
            staging.write_text(json.dumps(values), encoding='utf-8')
            staging.replace(target)
        except OSError:
            return
        # On Windows a second save can carry the same modification time;
        # the cache therefore takes the written values directly.
        try:
            _CACHE[str(target)] = (target.stat().st_mtime_ns, dict(values))
        except OSError:
            _CACHE.pop(str(target), None)


def per_page(engine='', route='ocr', target=None):
    """(Seconds per page on one core, measured?)"""
    values = _load(target or path())
    for key in (f'{engine}:{route}', route, 'ocr'):
        entry = values.get(key)
        if isinstance(entry, dict) and isinstance(entry.get('seconds'), (int, float)) and entry['seconds'] > 0:
            return float(entry['seconds']), True
    return DEFAULT_SECONDS, False


def estimate(pages, workers, engine='', route='ocr', target=None):
    """(Seconds in total, measured?)"""
    seconds, measured = per_page(engine, route, target)
    if pages <= 0:
        return 0.0, measured
    return seconds * pages / max(1, min(workers, pages)), measured


def duration_text(seconds):
    if seconds < 60:
        return OcrTimingTexts.tr("about %1 s").replace('%1', number(max(1, round(seconds))))
    minutes = seconds / 60
    if minutes < 90:
        return OcrTimingTexts.tr("about %1 min").replace('%1', number(round(minutes)))
    return OcrTimingTexts.tr("about %1 h").replace('%1', number(minutes / 60, 1))
