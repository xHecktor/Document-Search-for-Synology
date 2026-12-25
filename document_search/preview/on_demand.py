"""Bounded process for the potentially blocking Windows/Drive content read."""
from document_search import console_process


import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

from ..errors import ConfigurationError, SearchError, UserCancelled, worker_error_text
from .access import PreviewRequest, ReadPermission
from .policy import preview_acquisition_limit
from .reader import is_prefix_preview, read_document_bytes, read_preview
from PySide6.QtCore import QObject


class OnDemandTexts(QObject):
    pass


READ_TIMEOUT = 60


def _stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)


def load_preview(request, cancelled, *, office_executable="", timeout=READ_TIMEOUT, max_bytes=None):
    from ..i18n import interface_language

    if cancelled.is_set():
        raise UserCancelled()
    request.check(request.path)
    if request.size > (max_bytes if max_bytes is not None else preview_acquisition_limit(request.path)):
        raise ConfigurationError(lambda: OnDemandTexts.tr("The file exceeds the download limit (Settings → Files and downloads)."))
    with tempfile.TemporaryDirectory(prefix="sds-online-preview-") as directory:
        root = Path(directory)
        job, report = root / "job.json", root / "result.json"
        job.write_text(json.dumps({**request.to_dict(), "language": interface_language()}), encoding="utf-8")
        command = [sys.executable]
        if not getattr(sys, "frozen", False):
            command.append(str(Path(__file__).resolve().parents[2] / "main.py"))
        command.extend(["--preview-worker", str(job), str(report)])
        options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        process = console_process.popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, **options, purpose='preview_worker')
        try:
            deadline = time.monotonic() + timeout
            while process.poll() is None:
                if cancelled.wait(0.05):
                    raise UserCancelled()
                if time.monotonic() >= deadline:
                    raise ConfigurationError(lambda: OnDemandTexts.tr("Synology Drive did not provide the file in time. Check the connection and synchronization; Windows may continue to provide it."))
            if cancelled.is_set():
                raise UserCancelled()
            if not report.is_file() or report.stat().st_size > 8192:
                raise ConfigurationError(lambda: OnDemandTexts.tr("Providing the file did not finish. Check Synology Drive and try again."))
            result = json.loads(report.read_text(encoding="utf-8"))
            if process.returncode or result.get("ok") is not True:
                raise ConfigurationError(result.get("error", lambda: OnDemandTexts.tr("Providing the file failed.")))
            # Decode only the bounded private temporary copy, never reread the
            # original or pass it directly to an Office/PDF component.
            options = {'original_size': request.size} if is_prefix_preview(request.path) else {}
            return read_preview(root / ("document" + Path(request.path).suffix.lower()), cancelled,
                                office_executable=office_executable, max_bytes=max_bytes, **options)
        finally:
            _stop(process)


def run_job(job_path, report_path):
    """Invoked before GUI initialization, also in a frozen Windows executable."""
    language = None
    try:
        job = json.loads(Path(job_path).read_text(encoding="utf-8"))
        if isinstance(job, dict):
            language = job.pop("language", None)
        request = PreviewRequest.from_dict(job)
        prefix = is_prefix_preview(request.path)
        data = read_document_bytes(request.path, threading.Event(), online_permission=ReadPermission(request),
                                   max_bytes=request.size, prefix=prefix)
        if prefix:
            data, _ = data
        output = Path(job_path).parent / ("document" + Path(request.path).suffix.lower())
        output.write_bytes(data)
        result, code = {"ok": True}, 0
    except SearchError as error:
        result, code = {"ok": False, "error": worker_error_text(language, lambda error=error: str(error))}, 1
    except Exception:
        # Never serialize exception text that can contain a private filename.
        message = worker_error_text(language, lambda: OnDemandTexts.tr(
            "The file could not be provided. Check Synology Drive and Windows access."
        ))
        result, code = {"ok": False, "error": message}, 1
    Path(report_path).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return code
