"""Read-only checks of native OCR executables, supported CLI and language data."""
from document_search import console_process


from dataclasses import dataclass, asdict, replace
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from ..errors import UserCancelled,ConfigurationError

from PySide6.QtCore import QObject


class OcrDiscoveryTexts(QObject):
    pass


def toolchain_message(status, *values):
    """Display text of a probe result; the isolated probe process returns only the status key."""
    texts = {
        'busy': lambda: OcrDiscoveryTexts.tr("OCR tools are being updated. Check again afterwards."),
        'ocr_missing': lambda: OcrDiscoveryTexts.tr("OCRmyPDF is not installed. Open the optional native setup."),
        'tesseract_missing': lambda: OcrDiscoveryTexts.tr("Tesseract is not installed."),
        #: %1 lists language codes.
        'language_missing': lambda: OcrDiscoveryTexts.tr("Language pack missing: %1"),
        #: %1 and %2 are version numbers.
        'ready': lambda: OcrDiscoveryTexts.tr("Ready · OCRmyPDF %1 · Tesseract %2"),
        'broken': lambda: OcrDiscoveryTexts.tr("Faulty or unsupported OCR installation. Check the version, options and external dependencies."),
        'unconfirmed': lambda: OcrDiscoveryTexts.tr("The OCR check process could not confirm the installation."),
    }
    text = texts[status]()
    for number, value in reversed(list(enumerate(values, 1))):
        text = text.replace(f'%{number}', str(value))
    return text


@dataclass(frozen=True)
class OcrToolchain:
    status: str
    message: str
    executable: str = ""
    tesseract: str = ""
    version: str = ""
    tesseract_version: str = ""
    languages: tuple = ()
    skip: tuple = ()
    redo: tuple = ()
    invalidate_signatures: bool = False
    engine: str = "tesseract"
    engine_version: str = ""
    extra_args: tuple = ()
    engine_environment: tuple = ()

    orientation_ready: bool = False
    ghostscript_ready: bool = False
    ghostscript: str = ''
    textonly_pdf: bool = False

    @property
    def ready(self):
        return self.status == "ready"


def find_tool(name, configured=""):
    if configured:
        if os.name == "nt" and Path(configured).suffix.lower() not in {".exe", ".com"}:
            return None
        return str(Path(configured).resolve()) if Path(configured).is_file() else None
    located = shutil.which(name)
    if located:
        return located
    if os.name == "nt":
        candidates = [
            Path(os.environ.get("USERPROFILE", "")) / ".local/bin" / f"{name}.exe"
        ]
        if name == "tesseract":
            candidates.append(
                Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
                / "Tesseract-OCR/tesseract.exe"
            )
            from ..tool_registry import tool_candidates
            candidates.extend(tool_candidates(name))
        elif name in {'gswin64c','gs'}:
            from ..tool_registry import tool_candidates
            candidates.extend(tool_candidates(name))
        return next((str(path) for path in candidates if path.is_file()), None)
    return None


def environment(tesseract, tessdata="", ghostscript=""):
    env = os.environ.copy()
    if tesseract:
        env["PATH"] = str(Path(tesseract).parent) + os.pathsep + env.get("PATH", "")
    if tessdata:
        env["TESSDATA_PREFIX"] = tessdata
    if ghostscript:
        env['PATH'] = str(Path(ghostscript).parent) + os.pathsep + env.get('PATH','')
    for key in ("PYTHONHOME", "PYTHONPATH", "_MEIPASS2"):
        env.pop(key, None)
    return env


def capture(command, env, cancelled=None):
    # Avoid retaining unbounded tool output in application memory or diagnostic logs.
    with tempfile.TemporaryFile() as output:
        options = (
            {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        )
        process = console_process.popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            env=env,
            **options,
         purpose='ocr_discovery')
        import time

        deadline = time.monotonic() + 15
        try:
            while process.poll() is None:
                if cancelled is not None and cancelled.wait(0.05):
                    raise UserCancelled()
                if time.monotonic() > deadline:
                    raise TimeoutError()
                if cancelled is None:
                    time.sleep(0.03)
            output.seek(0)
            text = output.read(128 * 1024).decode("utf-8", "replace")
            if process.returncode:
                raise ValueError("Tool probe failed")
            return text
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)


def probe(config, cancelled=None, *, isolated=False):
    if getattr(config,"ocr_engine","auto")=="tesseract":
        return probe_tesseract(config,cancelled,isolated=isolated)
    from .engines import resolve
    return resolve(config,cancelled)


def probe_tesseract(config, cancelled=None, *, isolated=False):
    from ..tool_usage import using
    try:
        with using('tesseract','ocrmypdf'):
            return _probe(config,cancelled,isolated=isolated)
    except ConfigurationError:
        return OcrToolchain('busy',toolchain_message('busy'))


def supports_text_layer(tesseract, env, cancelled):
    try:
        parameters = capture([tesseract, '--print-parameters'], env, cancelled)
    except (OSError, ValueError, TimeoutError):
        return False
    return any(line.startswith('textonly_pdf\t') for line in parameters.splitlines())


def _supported_versions(ocr_text, tesseract_text):
    """Versions of OCRmyPDF and Tesseract; ValueError if one is missing or too old."""
    versions = []
    for text, minimum in ((ocr_text, (16, 7, 0)), (tesseract_text, (4, 1, 1))):
        match = re.search(r"\b(\d+\.\d+\.\d+)", text)
        if not match or tuple(map(int, match[1].split("."))) < minimum:
            raise ValueError("Unsupported version")
        versions.append(match[1])
    return versions


def _mode_options(help_text):
    """Options for skipping and for redoing existing text; newer versions use ``--mode``."""
    if not all(option in help_text for option in ("--output-type", "--optimize", "--jobs", "--quiet")):
        raise ValueError("Unsupported options")
    mode = re.search(r"--mode\s+\{([^}]+)\}", help_text)
    modes = mode[1].split(",") if mode else ()
    skip = ("--mode", "skip") if "skip" in modes else ("--skip-text",) if "--skip-text" in help_text else ()
    redo = ("--mode", "redo") if "redo" in modes else ("--redo-ocr",) if "--redo-ocr" in help_text else ()
    if not skip:
        raise ValueError("Safe skip mode unavailable")
    return skip, redo


def _ghostscript(config, cancelled):
    """Path of Ghostscript and whether it passed its check; only needed for PDF/A."""
    if not config.ocr_pdfa:
        return "", False
    from .tools import ghostscript_check
    path = find_tool('gswin64c', config.ghostscript_executable)
    if not path and not config.ghostscript_executable:
        path = find_tool('gs')
    ready = ghostscript_check(cancelled or threading.Event(), configured=config.ghostscript_executable)[0]
    return path or "", ready


def _probe(config, cancelled=None, *, isolated=False):
    ocr = find_tool("ocrmypdf", config.ocr_executable)
    if not ocr:
        return OcrToolchain(
            "ocr_missing",
            toolchain_message("ocr_missing"),
        )
    tess = find_tool("tesseract", config.tesseract_executable)
    if not tess:
        return OcrToolchain("tesseract_missing", toolchain_message("tesseract_missing"), ocr)
    if os.name == "nt" and getattr(sys, "frozen", False) and not isolated:
        return isolated_probe(config, cancelled)
    try:
        env = environment(tess, config.ocr_tessdata)
        version_text = capture([ocr, "--version"], env, cancelled)
        help_text = capture([ocr, "--help"], env, cancelled)
        tess_text = capture([tess, "--version"], env, cancelled)
        version, tess_version = _supported_versions(version_text, tess_text)
        skip, redo = _mode_options(help_text)
        languages = tuple(
            line.strip()
            for line in capture([tess, "--list-langs"], env, cancelled).splitlines()
            if re.fullmatch(r"[A-Za-z_]{2,20}", line.strip())
        )
        missing = set(config.ocr_languages.split("+")) - set(languages)
        if missing:
            return OcrToolchain(
                "language_missing",
                toolchain_message("language_missing", ", ".join(sorted(missing))),
                ocr,
                tess,
                version,
                tess_version,
                languages,
                skip,
            )
        ghostscript, ghostscript_ready = _ghostscript(config, cancelled)
        return OcrToolchain(
            "ready",
            toolchain_message("ready", version, tess_version),
            ocr,
            tess,
            version,
            tess_version,
            languages,
            skip,
            redo,
            "--invalidate-digital-signatures" in help_text,
            engine_version=tess_version,
            extra_args=("--pdf-renderer", "hocr") if config.ocr_tessdata else (),
            orientation_ready="osd" in languages,
            ghostscript_ready=ghostscript_ready,
            ghostscript=ghostscript,
            textonly_pdf=supports_text_layer(tess, env, cancelled),
        )
    except UserCancelled:
        raise
    except Exception:
        return OcrToolchain(
            "broken",
            toolchain_message("broken"),
            ocr,
            tess,
        )


def prepare_external_loader():
    if os.name == "nt" and getattr(sys, "frozen", False):
        import ctypes

        ctypes.windll.kernel32.SetDllDirectoryW(None)


def run_probe(job_file, result_file):
    import json
    from ..config.settings import Config

    prepare_external_loader()
    values = json.loads(Path(job_file).read_text(encoding="utf-8"))
    result = probe_tesseract(Config.from_settings(values), isolated=True)
    Path(result_file).write_text(json.dumps(asdict(result)), encoding="utf-8")
    return 0


def isolated_probe(config, cancelled=None):
    import json, time

    with tempfile.TemporaryDirectory(prefix="sds-ocr-probe-") as directory:
        root = Path(directory)
        job = root / "probe.json"
        output = root / "result.json"
        job.write_text(
            json.dumps(
                {
                    key: getattr(config, key)
                    for key in (
                        "ocr_executable",
                        "tesseract_executable",
                        "ocr_languages",
                        "ocr_tessdata",
                        "ghostscript_executable",
                        "ocr_pdfa",
                    )
                }
            ),
            encoding="utf-8",
        )
        process = console_process.popen(
            [sys.executable, "--ocr-probe", str(job), str(output)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
         purpose='ocr_discovery')
        deadline = time.monotonic() + 75
        try:
            while process.poll() is None:
                if cancelled is not None and cancelled.wait(0.05):
                    raise UserCancelled()
                if time.monotonic() > deadline:
                    raise TimeoutError()
                if cancelled is None:
                    time.sleep(0.05)
            if (
                process.returncode
                or not output.is_file()
                or output.stat().st_size > 32000
            ):
                raise ValueError()
            value = json.loads(output.read_text(encoding='utf-8'))
            value["languages"] = tuple(value["languages"])
            value["skip"] = tuple(value["skip"])
            value["redo"] = tuple(value.get("redo", ()))
            value["extra_args"] = tuple(value.get("extra_args", ()))
            value["engine_environment"] = tuple(tuple(item) for item in value.get("engine_environment", ()))
            result = OcrToolchain(**value)
            # The probe process has no translation installed; render the text here.
            if result.status == "language_missing":
                missing = set(config.ocr_languages.split("+")) - set(result.languages)
                return replace(result, message=toolchain_message("language_missing", ", ".join(sorted(missing))))
            if result.status == "ready":
                return replace(result, message=toolchain_message("ready", result.version, result.tesseract_version))
            if result.status in {"busy", "ocr_missing", "tesseract_missing", "broken"}:
                return replace(result, message=toolchain_message(result.status))
            return result
        except UserCancelled:
            raise
        except Exception:
            return OcrToolchain("broken", toolchain_message("unconfirmed"))
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
