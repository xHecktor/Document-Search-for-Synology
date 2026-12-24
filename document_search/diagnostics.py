"""Local rotating diagnostics with an explicit field allowlist; no request payloads."""

import atexit
import json
import logging
from logging.handlers import QueueHandler, QueueListener, RotatingFileHandler
from queue import Queue
from pathlib import Path
from time import monotonic
import traceback
from contextvars import ContextVar
from . import __version__
from .search.search_load import FIELDS as SEARCH_LOAD_FIELDS

LOGGER = logging.getLogger("document_search.diagnostics")
LOGGER.propagate = False
from collections import deque
from datetime import datetime
RECENT_ERRORS=deque(maxlen=100)
_LISTENERS=[]
def add_listener(callback):
    if callback not in _LISTENERS:_LISTENERS.append(callback)
def remove_listener(callback):
    if callback in _LISTENERS:_LISTENERS.remove(callback)


def recent_errors():
    records=list(RECENT_ERRORS)
    for handler in LOGGER.handlers:
        path=Path(getattr(handler,'baseFilename',''))
        if not path.is_file():continue
        try:
            if path.stat().st_size>3*1024*1024:continue
            for line in path.read_text(encoding='utf-8').splitlines()[-2000:]:
                start=line.find('{')
                if start<0:continue
                value=json.loads(line[start:])
                if value.get('event')!='failure':continue
                value.setdefault('occurred_at',datetime.strptime(line[:19],'%Y-%m-%d %H:%M:%S').astimezone().isoformat())
                records.append(value)
        except (OSError,ValueError,TypeError):continue
    unique={};now=datetime.now().astimezone()
    for record in records:
        try:
            stamp=datetime.fromisoformat(record['occurred_at']).astimezone()
            if (now-stamp).total_seconds()>7*86400:continue
            key=(record['occurred_at'],record.get('kind'),record.get('state'),record.get('reason'),record.get('exception'))
            unique[key]=(stamp,record)
        except (ValueError,TypeError,KeyError):continue
    groups=[]
    for stamp,record in sorted(unique.values(),key=lambda item:item[0]):
        key=tuple(record.get(field,'') for field in ('area','kind','state','reason','http_status','exception'))
        group=next((g for g in reversed(groups) if g['_key']==key and (stamp-g['_first']).total_seconds()<=60),None)
        if group is None:
            group={**record,'_key':key,'_first':stamp,'count':0};groups.append(group)
        group['count']+=1;group['stamp']=stamp
    return tuple({key:value for key,value in group.items() if not key.startswith('_')} for group in reversed(groups[-10:]))

REQUEST = ContextVar("diagnostic_request", default=None)
ACCOUNT = ContextVar('diagnostic_account', default='')
FIELDS = {"cores", "workers", "memory_gb", "latency_ms", "home", "confirm", "quelle", "name", "aufbau_ms", "erstes_bild_ms", "nachladen_ms", "end_frames", "thread_frames", "force", "remembered", "phase", "step", "details_ms", "toolbar_ms", "window_geometry", "anchor_geometry", "popup_geometry", "content_height", "scrollbar", "letter", "retry_prompt", "mode", "list_ms", "preview_ms", "headers_ms", "paint_frames", "paint_mean_ms", "paint_max_ms", "profile_ms", "convert_ms", "bytes", "extension", "cached", "movements", "mean_ms", "max_ms", "window", "splitter", "outcome", "root", "requests","version", "platform", "python", "kind", "request", "offset", "size", "hits", "total",
          "elapsed_ms", "proxy_ms", "cell_ms", "kit_ms", "delegate_ms", "code", "exception", "attempt", "has_error", "unavailable", "cache_count",
          "timeout_seconds", "generation", "state", "frames", "cancelled", "target_version",
          "program", "purpose", "hidden", "occurred_at", "area", "cause", "http_status", "row_key", "source", "widget", "origin", "count", "reason", "field", "routes", "route_details",
          # Teil N6: Felder der Ereignisse aus Teil L bis N (keine Namen).
          "match", "accounts", "overlap", "windows_count", "nas_count", "complete", "errors",
          "detached", "location", "attribute", "drafts", "delay_seconds",
          # Teil P3: share_connect.
          "user", "password", "interactive", "letter", "retry_prompt",
          # Runde nach 0460g (5c): share_autoconnect (drive letter or the key no_drive, never a path).
          "verbindung", "ergebnis", "anzahl", "verbunden", "fehlgeschlagen", "ohne_kennwort",
          # Runde nach 0461b (3): search_batch_ready (Zeiten je Block, Zustand und Grund ohne Pfad).
          "own_ms", "route_ms", "route_max_ms", "route_state", "route_reason", "route_part", "route_part_ms",
          "route_parts",
          # Runde nach 0461b (4, 5, 6b): share_autoconnect, storage_share_unreachable.
          "geprueft", "nicht_verbunden", "zuordnungen", "art", "freigabe",
          # ui_stall of kind "qt" (task 50): event type, class and kit name of its receiver, timers, focus.
          "last_event", "receiver", "receiver_kit", "event_age_ms", "timers", "window_active",
          # Runde nach 0461b (9): share_autoconnect, Weg „app“ oder „windows“.
          "weg",
          # Teil Q-a: qt_ui_event (Objektname und Fenstertitel).
          "object_name",
          # Runde A2: Qt-Dispatcher-Signale ohne Empfänger.
          "dispatch_from", "dispatch_to",
          # Teil Q-c: app_ready (Importe, Bootstrap, mit oder ohne Startbild).
          "imports_ms", "bootstrap_ms", "startbild",
          # Abnahme L: Speichergrenze und Abbruch schließt die Verbindung (Punkt 6, 8a).
          "aborted", "open_reads", "used_bytes", "limit_bytes",
          "worker_joined", "active_processes", "total_processes"} | SEARCH_LOAD_FIELDS
# Teil P3: diese Felder nur als Ja/Nein, nie als Text (kein Kennwort, kein Benutzername).
BOOLEAN_FIELDS = frozenset({"user", "password"})


class DiagnosticFileHandler(RotatingFileHandler):
    """Continue appending while another process holds the file open."""
    retry_rollover_at = 0.0

    def shouldRollover(self, record):
        return monotonic() >= self.retry_rollover_at and super().shouldRollover(record)

    def doRollover(self):
        try:
            super().doRollover()
        except PermissionError:
            # FileHandler.emit reopens the append stream closed by doRollover.
            self.retry_rollover_at = monotonic() + 30


class DiagnosticHandler(QueueHandler):
    def __init__(self, output):
        super().__init__(Queue())
        self.output = output
        self.baseFilename = output.baseFilename
        self.listener = QueueListener(self.queue, output)
        self.listener.start()

    def emit(self, record):
        if not self._closed:
            super().emit(record)

    def flush(self):
        self.queue.join()

    def close(self):
        with self.lock:
            if not self._closed:
                super().close()
                self.listener.stop()
                self.output.close()


def shutdown():
    for handler in LOGGER.handlers[:]:
        LOGGER.removeHandler(handler)
        handler.close()


atexit.register(shutdown)


def configure(directory, enabled=True):
    shutdown()
    LOGGER.setLevel(logging.INFO if enabled else logging.CRITICAL + 1)
    path = Path(directory) / "diagnostics.log"
    if enabled:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            output = DiagnosticFileHandler(path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8", delay=True)
            output.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            LOGGER.addHandler(DiagnosticHandler(output))
        except OSError:
            LOGGER.addHandler(logging.NullHandler())
    else:
        LOGGER.addHandler(logging.NullHandler())
    return path


def event(event_name, **values):
    safe = {key: value for key, value in values.items() if key in FIELDS and type(value) in (str, int, float, bool)
            and (type(value) is bool or key not in BOOLEAN_FIELDS)}
    if REQUEST.get() is not None:
        safe.setdefault("request", REQUEST.get())
    if ACCOUNT.get():
        safe['konto'] = ACCOUNT.get()
    record={"event":event_name,"version":__version__,**safe}
    for listener in tuple(_LISTENERS):
        try:listener(dict(record))
        except Exception:pass
    LOGGER.info(json.dumps(record, ensure_ascii=False))


def failure(kind, exc, **values):
    reason=getattr(exc,'diagnostic_reason','')
    if not reason:
        from .errors import SearchError
        if isinstance(exc,SearchError):reason='Voraussetzung oder Anfrage konnte nicht bestätigt werden.'
        elif isinstance(exc,(OSError,TimeoutError)):reason='Netzwerk- oder Dateizugriff fehlgeschlagen.'
    details=dict(occurred_at=datetime.now().astimezone().isoformat(),area=getattr(exc,'diagnostic_area',''),state=getattr(exc,'diagnostic_state',''),reason=reason,http_status=getattr(exc,'http_status',0))
    values={**details,**values}
    RECENT_ERRORS.append(dict(kind=kind,exception=type(exc).__name__,**values))
    # Record code locations without source lines, locals, full paths, or exception text.
    frames = ";".join(f"{Path(frame.filename).name}:{frame.name}:{frame.lineno}"
                      for frame in traceback.extract_tb(exc.__traceback__))
    event("failure", kind=kind, exception=type(exc).__name__, code=getattr(exc, "code", -1), frames=frames, **values)
