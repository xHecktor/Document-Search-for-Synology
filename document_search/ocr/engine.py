"""Sequential opt-in OCR copies, isolated processes and atomic no-overwrite publication."""
from document_search import console_process


from dataclasses import KW_ONLY, dataclass
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid

from PySide6.QtCore import QObject

from ..pdf_audit.engine import PLACEHOLDER, network_path, isolated_analysis
from ..pdf_audit.cache import signature
from ..errors import UserCancelled, ConfigurationError
from .. import diagnostics
from .private_temp import private_directory
from .replacement import digest, replace_original, preserve_acl, ReplacementUnconfirmed

OCR_BASE_SECONDS = 900
OCR_SECONDS_PER_PAGE = 20


class OcrEngineTexts(QObject):
    pass


def skip_message(reason):
    """Text for a stored skip reason; older queues stored the German text itself."""
    if reason == 'protected':
        return OcrEngineTexts.tr("Skipped: protected, not approved")
    if reason == 'certificate':
        return OcrEngineTexts.tr("Skipped: certificate encryption not supported")
    if reason == 'searchable':
        return OcrEngineTexts.tr("Skipped: already searchable")
    return reason


def timeout_message(page=None, before_first=False):
    if page:
        return OcrEngineTexts.tr("OCR time limit reached at page %1.").replace('%1', str(page))
    if before_first:
        return OcrEngineTexts.tr("OCR time limit reached before the first recognized page.")
    return OcrEngineTexts.tr("OCR time limit reached.")


class OcrTimeout(ConfigurationError):
    """The OCR deadline passed; the page is filled in where it is known."""

    def __init__(self, page=None, before_first=False):
        super().__init__(timeout_message(page, before_first))
        self.page = page


def ocr_workers(config):
    """Parallel pages according to the setting, reduced when little memory is free."""
    from .capacity import for_run
    workers, wanted = for_run(config)
    from .. import diagnostics
    diagnostics.event('ocr_workers', workers=workers, cores=wanted)
    if workers < wanted:
        from .progress import notify
        notify(OcrEngineTexts.tr("Low free memory: %1 instead of %2 pages at a time")
               .replace('%1', str(workers)).replace('%2', str(wanted)))
    return workers


def file_timeout(cap, pages):
    return min(cap, OCR_BASE_SECONDS + OCR_SECONDS_PER_PAGE * pages)


# Result status for files left unchanged; a key, not display text.
SKIPPED = 'skipped'


@dataclass(frozen=True)
class OcrResult:
    source: str
    output: str = ""
    status: str = "error"
    message: str = ""
    pages: int = 0
    backup: str = ""
    journal: str = ""
    mode: str = ""
    processed_pages: tuple = ()
    overlay_pages: tuple = ()
    rebuilt_pages: tuple = ()
    skipped_unreadable: bool = False
    placement: str = ""
    flattened_pages: tuple = ()
    weak_pages: tuple = ()
    reduced_pages: tuple = ()
    engine: str = ""
    engine_failed: bool = False
    repaired_pages: tuple = ()
    repair_similarity: dict | None = None
    account_id: str = ""
    # Stable skip reason for program logic; message is the displayed text.
    reason: str = ""
    # PaddleOCR failure and the engine used instead ('' if none was ready).
    fallback: tuple = ()


class EngineProcessError(ConfigurationError):
    """The recognizer exited before any output was published."""

    def __init__(self, message, engine):
        super().__init__(message)
        self.engine = engine


def stop_tree(process):
    if os.name == "nt":
        # Also reap the Python launcher, which can run outside the job.
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            process.kill()
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.wait(timeout=5)
    if os.name != "nt":
        # Also terminate orphaned descendants if the root exited first.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def run_process(command, root, tesseract, cancelled, timeout, *, tessdata="", engine_environment=(),ghostscript="",page_total=None):
    job = root / "ocr-job.json"
    result = root / "ocr-status.json"
    progress_file = root / "progress.json"
    progress_file.unlink(missing_ok=True)
    track_pages = '--sidecar' in command and not engine_environment
    if engine_environment:
        engine_environment=tuple(engine_environment)+(("SDS_OCR_PROGRESS",str(root/"progress.json")),)
    job.write_text(
        json.dumps(
            {"command": command, "directory": str(root), "tesseract": tesseract, "tessdata": tessdata, "engine_environment":dict(engine_environment),"ghostscript":ghostscript,"track_pages":track_pages}
        ),
        encoding="utf-8",
    )
    report = run_worker(job, result, cancelled, timeout,
                        progress_file=progress_file if engine_environment or track_pages else None,
                        page_total=page_total)
    if report['code']:
        raise EngineProcessError(
            OcrEngineTexts.tr("OCR did not finish successfully (code %1). Check the installation or the file.")
            .replace('%1', str(report['code'])),
            'paddleocr' if 'SDS_PADDLE_MODELS' in dict(engine_environment) else 'tesseract'
        )


def _start_worker(executable):
    job = None
    options = {"start_new_session": True}
    if os.name == "nt":
        from ..windows_job import WindowsJob
        from .worker import JOB_NAME_ENV, WORKER_MEMORY

        name = f"Local\\SDS-OCR-{uuid.uuid4().hex}"
        job = WindowsJob.create(name, memory_bytes=WORKER_MEMORY, kill_on_close=True)
        options = {"creationflags": subprocess.CREATE_NO_WINDOW, "env": {**os.environ, JOB_NAME_ENV: name}}
    try:
        process = console_process.popen(
            executable, cwd=Path(__file__).resolve().parents[2],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            purpose='ocr_worker', **options,
        )
    except BaseException:
        if job is not None:
            job.close()
        raise
    return process, job


def _read_progress(path):
    """Number of started pages, page number and whether it is done; None without a valid entry."""
    if path is None or not path.is_file() or path.stat().st_size>=1024:
        return None
    try:
        value=json.loads(path.read_text(encoding="utf-8"))
    except (OSError,ValueError):
        return None
    if not isinstance(value,dict):
        return None
    page=value.get("page")
    count=value.get("count", page)
    if type(page) is int and type(count) is int and 0<page<=100000 and 0<count<=100000:
        return count,page,value.get("done")
    return None


def run_worker(job, result, cancelled, timeout, *, progress_file=None, page_total=None, result_limit=1000):
    if cancelled.is_set():
        raise UserCancelled()
    if timeout <= 0:
        raise OcrTimeout()
    result.unlink(missing_ok=True)
    if os.name == 'nt':
        from .worker import job_join_report

        joined_report = job_join_report(result)
        joined_report.unlink(missing_ok=True)
    executable = (
        [sys.executable, "--ocr-worker", str(job), str(result)]
        if getattr(sys, "frozen", False)
        else [sys.executable, "-m", "document_search.ocr.worker", str(job), str(result)]
    )
    process, windows_job = _start_worker(executable)
    deadline = time.monotonic() + timeout
    seen=None
    try:
        while process.poll() is None:
            progress=_read_progress(progress_file)
            if progress is not None and progress[1:]!=seen:
                from .progress import notify, page_progress
                notify(page_progress(progress[0], page_total, progress[2] is True))
                seen=progress[1:]
            if cancelled.wait(0.1):
                raise UserCancelled()
            if time.monotonic() > deadline:
                raise OcrTimeout(seen[0] if seen else None, before_first=not seen)
        if cancelled.is_set():
            raise UserCancelled()
        if process.returncode or not result.is_file() or result.stat().st_size > result_limit:
            raise ConfigurationError(OcrEngineTexts.tr("The OCR worker process failed."))
        return json.loads(result.read_text(encoding='utf-8'))
    finally:
        if windows_job is None:
            stop_tree(process)
        else:
            try:
                windows_job.terminate_and_wait(7, wait_for_handles=True)
            finally:
                try:
                    counts = windows_job.accounting()
                    diagnostics.event('ocr_process_tree', worker_joined=joined_report.is_file(),
                                      active_processes=counts.ActiveProcesses, total_processes=counts.TotalProcesses)
                except OSError as error:
                    diagnostics.failure('ocr_process_tree', error)
                finally:
                    windows_job.close()
                    stop_tree(process)


def compose_overlay(input_file, output_file, layers, root, cancelled, deadline, *, keep_output):
    job = root / 'overlay-job.json'
    result = root / 'overlay-status.json'
    job.write_text(json.dumps({
        'overlay': {
            'input': str(input_file), 'output': str(output_file),
            'pages': sorted(layers), 'keep_output': keep_output,
        },
        'directory': str(root),
    }), encoding='utf-8')
    report = run_worker(job, result, cancelled, deadline - time.monotonic(), result_limit=8 * 1024**2)
    if report['code']:
        from .text_overlay import OverlayError

        page = report.get('message_page', 0)
        raise OverlayError(str(report.get('message_key') or 'insert'), page if type(page) is int else 0)
    for phase, page, elapsed in report['timings']:
        diagnostics.event('ocr_flow_step', phase=phase, offset=page, elapsed_ms=elapsed)
    return {int(page): score for page, score in report['scores'].items()}, set(report['recognized'])


def copy_bounded(source, target, maximum, cancelled):
    count = 0
    while True:
        if cancelled.is_set():
            raise UserCancelled()
        data = source.read(1024 * 1024)
        if not data:
            break
        count += len(data)
        if count > maximum:
            raise ConfigurationError(OcrEngineTexts.tr("OCR file size limit exceeded."))
        target.write(data)
    target.flush()
    os.fsync(target.fileno())


def publish(source, directory, stem, maximum, cancelled, *, source_acl=None,suffix="_OCR", before_publish=None):
    from .long_paths import native_path

    staging = Path(native_path(directory / (".sds-ocr-" + uuid.uuid4().hex + ".tmp")))
    try:
        with source.open("rb") as incoming, staging.open("xb") as outgoing:
            if os.name != "nt":
                staging.chmod(0o600)
            if source_acl is not None:
                preserve_acl(source_acl, staging)
            copy_bounded(incoming, outgoing, maximum, cancelled)
        output_digest = digest(staging) if before_publish is not None else ""
        existing={path.name.casefold() for path in Path(native_path(directory)).iterdir()}
        for number in range(1, 10001):
            if cancelled.is_set():
                raise UserCancelled()
            target = directory / (
                stem + suffix + ("" if number == 1 else " (" + str(number)+")") + ".pdf"
            )
            if target.name.casefold() in existing:continue
            try:
                if before_publish is not None:
                    before_publish(target, output_digest)
                if os.name == "nt":
                    os.rename(staging, native_path(target))
                else:
                    os.link(staging, target)
                return target
            except FileExistsError:
                continue
        raise ConfigurationError(OcrEngineTexts.tr("No free OCR output name available."))
    finally:
        staging.unlink(missing_ok=True)


def process_pdf(*args, **kwargs):
    from ..tool_usage import using
    try:
        tools=args[3] if len(args)>3 else kwargs.get('tools')
        identifiers=('paddleocr',) if getattr(tools,'engine','tesseract')=='paddleocr' else ('tesseract','ocrmypdf')
        with using(*identifiers):
            return _process_pdf(*args, **kwargs)
    except ConfigurationError as error:
        source=args[0] if args else kwargs.get('source','')
        return OcrResult(str(source),status=SKIPPED,message=str(error))


class _Skip(Exception):
    """The file stays unchanged; carries the displayed text and further values of the result."""

    def __init__(self, message, **values):
        super().__init__(message)
        self.values = values


def _check_smb(paths, allowed):
    if not allowed and any(network_path(path) for path in paths):
        raise _Skip(OcrEngineTexts.tr("SMB processing is not explicitly enabled."))


@dataclass
class PdfFlow:
    """OCR of one file in named steps.

    ``run`` yields every call of a recognizer; ``_process_pdf`` executes it and passes on its error.
    All work is done on a private copy; the source is only touched by ``publish``.
    """
    source: Path
    destination: Path
    config: object
    tools: object
    cancelled: object
    _: KW_ONLY
    allow_smb: bool = False
    analyzer: object = isolated_analysis
    mode: str = "missing"
    replace_source: bool = False
    recycle_original: bool = True
    password: str | None = None
    allow_restricted: bool = False
    allow_signed: bool = False
    allow_unprotected_output: bool = False
    pages: tuple | None = None
    roots: tuple = ()
    before_publish: object = None
    authorize_write: object = None
    write_origin: object = None
    unreadable_action: str = "auto"
    dictionary_path: object = None
    request_password: object = None
    flatten_forms: bool = False
    allow_attachment_replace: bool = False
    mismatch_pages: tuple | None = None
    compared_identity: object = None

    def __post_init__(self):
        self.source, self.destination = Path(self.source), Path(self.destination)

    def run(self):
        started = time.monotonic()
        source = str(self.source)
        try:
            self.check_request()
            info = self.check_places()
            with private_directory(prefix="sds-ocr-") as directory:
                self.root = Path(directory)
                self.load(info)
                self.check_approvals()
                self.plan_pages()
                self.prepare_input()
                self.prepare_recognition()
                yield from self.recognize()
                self.check_yield()
                result = self.check_output()
                target, backup, journal = self.publish()
                return self.result(target, backup, journal, result.pages)
        except UserCancelled:
            raise
        except _Skip as skip:
            return OcrResult(source, status=SKIPPED, message=str(skip), **skip.values)
        except ReplacementUnconfirmed as error:
            return OcrResult(source, message=str(error), backup=str(error.backup), journal=str(error.journal))
        except EngineProcessError as error:
            return OcrResult(source, message=str(error), engine=error.engine,
                             engine_failed=error.engine == self.tools.engine)
        except ConfigurationError as error:
            return OcrResult(source, message=str(error))
        except Exception as error:
            diagnostics.failure("ocr", error)
            return OcrResult(
                source,
                message=OcrEngineTexts.tr("OCR failed. Check the file, destination permissions and installation. Existing backups are kept."),
            )
        finally:
            self.password = None
            diagnostics.event(
                "ocr_finished", engine=self.tools.engine, elapsed_ms=round((time.monotonic() - started) * 1000)
            )

    # Before anything is read

    def check_request(self):
        if self.mode not in {"auto", "missing", "mixed", "redo"}:
            raise ConfigurationError(OcrEngineTexts.tr("Unknown OCR mode."))
        if self.mode == "redo" and not self.tools.redo:
            raise ConfigurationError(OcrEngineTexts.tr("This OCRmyPDF version does not support safely redoing OCR."))
        if self.cancelled.is_set():
            raise UserCancelled()
        if not self.tools.ready:
            raise _Skip(self.tools.message)

    def check_places(self):
        """File information of a source and a destination that may be used."""
        source, destination = self.source, self.destination
        _check_smb((source,), self.allow_smb)
        info = source.stat(follow_symlinks=False)
        if getattr(info, "st_file_attributes", 0) & PLACEHOLDER:
            raise _Skip(OcrEngineTexts.tr("Online placeholder; it is not downloaded."))
        if source.is_symlink() or source.resolve().parent != source.parent.resolve():
            raise _Skip(OcrEngineTexts.tr("File links are not followed automatically."))
        _check_smb((source.resolve(), destination), self.allow_smb)
        destination_info = destination.stat(follow_symlinks=False)
        if (
            not destination.is_dir()
            or destination.is_symlink()
            or getattr(destination_info, "st_file_attributes", 0) & (PLACEHOLDER | 0x400)
        ):
            raise ConfigurationError(
                OcrEngineTexts.tr("The destination folder is not available locally or is a link.")
            )
        if os.name == 'nt':
            self.check_path_length()
        self.maximum = min(self.config.ocr_max_mb, 128) * 1024 * 1024
        if info.st_size > self.maximum:
            raise ConfigurationError(
                OcrEngineTexts.tr("The PDF exceeds the OCR size limit (at most 128 MiB).")
            )
        return info

    def check_path_length(self):
        from .long_paths import path_length
        from .placement import target_path

        intended = (self.source if self.replace_source
                    else target_path(self.source, self.config, roots=self.roots, collision=False))
        length = path_length(intended)
        if length >= 32767 or path_length(intended.name) > 255:
            raise ConfigurationError(
                OcrEngineTexts.tr("The OCR destination path has %1 characters and exceeds the Windows path limit.")
                .replace('%1', str(length)))

    # Copy, analysis and approvals

    def load(self, info):
        """Copy the source, analyze the copy and read the selected pages."""
        self.before = signature(info)
        self.input_file = self.original_copy = self.root / "input.pdf"
        self.output_file = self.root / "output.pdf"
        with self.source.open("rb") as incoming, self.input_file.open("xb") as outgoing:
            copy_bounded(incoming, outgoing, self.maximum, self.cancelled)
        if signature(self.source.stat()) != self.before:
            raise ConfigurationError(
                OcrEngineTexts.tr("The source file was changed during preparation.")
            )
        self.checked = self.analyze_input()
        from .pages import selected_pages
        pages = self.checked.pages
        self.chosen_pages = selected_pages(self.pages, pages)
        self.mismatch = set(selected_pages(self.mismatch_pages, pages) or ()) if pages else set()
        if self.mismatch and signature(info, self.source) != self.compared_identity:
            raise _Skip(OcrEngineTexts.tr("The file was changed since the text comparison. Check it again."))
        if self.mode == "auto":
            self.mode = "mixed" if self.checked.status == "partial" else "missing"

    def analyze_input(self):
        """Ask for the password until it fits, if an unprotected output is allowed."""
        options = {} if self.password is None else {'password': self.password}
        checked = self.analyzer(self.input_file, self.cancelled, **options)
        while checked.protection == 'password' and self.allow_unprotected_output and self.request_password is not None:
            self.password = self.request_password(str(self.source))
            if self.password is None:
                raise _Skip(skip_message('protected'), reason='protected')
            checked = self.analyzer(self.input_file, self.cancelled, password=self.password)
        return checked

    def check_approvals(self):
        checked = self.checked
        if checked.status == "uncheckable":
            if checked.protection == 'certificate':
                raise _Skip(skip_message('certificate'), reason='certificate')
            from ..pdf_audit.labels import reason_text
            # The PDF check keeps reason keys; the OCR result holds the displayed text.
            raise _Skip(reason_text(checked.reason))
        if checked.restricted and not self.allow_restricted:
            if self.request_password is not None:
                raise _Skip(skip_message('protected'), reason='protected')
            raise ConfigurationError(OcrEngineTexts.tr("Editing/copying restrictions: file-specific approval missing."))
        if checked.signed and not self.allow_signed:
            raise _Skip(skip_message('protected'), reason='protected')
        if checked.signed and not self.tools.invalidate_signatures:
            raise ConfigurationError(OcrEngineTexts.tr("This OCRmyPDF version does not support the confirmed removal of signatures."))
        if checked.encrypted and not self.allow_unprotected_output:
            raise ConfigurationError(OcrEngineTexts.tr("Output protection unresolved. Without explicit approval, no unencrypted output is created."))

    # Which page is treated how

    def plan_pages(self):
        """Divide the chosen pages into sets.

        ``regular`` is recognized by the chosen engine. ``unreadable`` has text that cannot be read: it is
        rebuilt or gets a text layer from Tesseract. ``scant_overlay`` (scans with little text) and
        ``large_overlay`` get a text layer too; ``flattened`` are pages whose form values become part of the page.
        """
        checked = self.checked
        chosen = set(self.chosen_pages or range(1, checked.pages + 1))
        self.flattened = chosen & set(checked.form_pages) if self.flatten_forms and not self.replace_source else set()
        if checked.status == "text" and self.mode != "redo" and not (self.flattened or self.mismatch or checked.scant_scan):
            raise _Skip(skip_message('searchable'), pages=checked.pages, reason='searchable')
        if checked.attachments and self.replace_source and not self.allow_attachment_replace:
            raise _Skip(OcrEngineTexts.tr("Skipped: original with attachments not approved"))
        self.unreadable = chosen & (set(checked.unreadable) | self.mismatch)
        self.scant_scan = chosen & set(checked.scant_scan)
        missing = chosen & set(checked.no_text) & set(checked.image_pages)
        if self.chosen_pages is not None:
            missing |= chosen & set(checked.graphics)
        self.regular = (chosen if self.mode == "redo" else missing) - self.unreadable - self.scant_scan
        self.large = set(checked.large_pages)
        self.find_text_tools()
        self.large_overlay = self.regular & self.large if self.text_layer and self.mode != 'redo' else set()
        self.regular -= self.large_overlay
        self.scant_overlay = self.scant_scan if self.text_layer else set()
        self.check_plan()

    def check_plan(self):
        """Nothing to do, or not possible with this mode and source."""
        checked = self.checked
        if not (self.regular or self.unreadable or self.scant_overlay or self.large_overlay or self.flattened):
            if self.scant_scan:
                raise _Skip(OcrEngineTexts.tr("Skipped: a scan with little text needs Tesseract with textonly_pdf."))
            raise _Skip(OcrEngineTexts.tr("No confirmed image-based pages without text."), pages=checked.pages)
        if self.mode == "missing" and checked.status == "partial":
            raise ConfigurationError(OcrEngineTexts.tr("Mixed document: choose “Add missing text”."))
        if self.replace_source and not checked.writable:
            raise ConfigurationError(OcrEngineTexts.tr("The source file is read-only; create an OCR copy."))

    def find_text_tools(self):
        """An overlay needs Tesseract with a pure text layer.

        If another engine is chosen (PaddleOCR), Tesseract only adds the text layer, provided it is
        ready. Rebuilt pages are recognized by the chosen engine.
        """
        self.text_tools = self.tools if self.tools.engine == 'tesseract' else None
        needs_layer = (self.scant_scan or self.regular & self.large
                       or self.unreadable and self.unreadable_action != 'force')
        if self.text_tools is None and needs_layer:
            from dataclasses import replace as replace_config
            from .discovery import probe_tesseract
            candidate = probe_tesseract(replace_config(self.config, ocr_engine='tesseract'), self.cancelled)
            self.text_tools = candidate if candidate.ready else None
        self.text_layer = bool(self.text_tools and self.text_tools.textonly_pdf)

    # Preparation of the recognition

    def prepare_input(self):
        """Remove the protection and merge form values, if that was approved; note the attachments."""
        if self.checked.encrypted or self.flattened:
            self.input_file = self.root / "authorized-input.pdf"
            prepared = self.analyzer(self.original_copy, self.cancelled, password=self.password,
                                     prepare_output=self.input_file, allow_restricted=self.allow_restricted,
                                     allow_signed=self.allow_signed,
                                     **({'flatten_pages': sorted(self.flattened)} if self.flattened else {}))
            if prepared.status == "uncheckable" or not self.input_file.is_file():
                raise ConfigurationError(OcrEngineTexts.tr("The PDF could not be prepared with authorization."))
        self.password = None
        from ..pdf_audit.special import attachment_manifest
        self.attachments = attachment_manifest(self.input_file) if self.checked.attachments else ()
        if self.checked.attachments and not self.attachments:
            raise ConfigurationError(OcrEngineTexts.tr("Embedded attachments could not be checked."))

    def prepare_recognition(self):
        """Options of the programs, time limit and the notes about the recognized pages."""
        config, tools = self.config, self.tools
        from .options import command_options
        self.flags, self.option_notes = command_options(config, tools, self.mode)
        from .progress import notify
        for note in self.option_notes:
            notify(note)
        self.options = {'tessdata': config.ocr_tessdata} if config.ocr_tessdata and tools.engine == 'tesseract' else {}
        if tools.engine_environment:
            self.options['engine_environment'] = tools.engine_environment
            self.options['page_total'] = self.checked.pages
        if tools.ghostscript:
            self.options['ghostscript'] = tools.ghostscript
        pages = self.regular | self.unreadable | self.scant_overlay | self.large_overlay
        self.deadline = time.monotonic() + file_timeout(config.ocr_timeout_seconds, len(pages))
        self.workers = ocr_workers(config)
        self.reduced, self.rebuilt, self.overlaid, self.repaired = set(), set(), set(), set()
        self.regular_recognized = set()
        self.repair_similarity = {}
        # Page → characters, words and words without vowels.
        self.scores = {}

    def job(self, command, settings, tesseract, number=None, directory=None):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise OcrTimeout(number)
        return dict(command=command, root=directory or self.root, tesseract=tesseract,
                    cancelled=self.cancelled, timeout=remaining, options=settings, page=number)

    def ocr_job(self, flags_mode, numbers, target, *, flags=None, invalidate=False):
        """Call of OCRmyPDF from the present input to ``target``."""
        from .pages import page_argument
        tools = self.tools
        return self.job([
            tools.executable, '-l', self.config.ocr_languages, *flags_mode,
            *(['--invalidate-digital-signatures'] if invalidate else []), *(flags or self.flags),
            *(['--pages', page_argument(numbers)] if numbers else []),
            '--sidecar', str(target.with_suffix('.txt')),
            '--optimize', '0', '--jobs', str(self.workers),
            *(['--verbose', '1'] if tools.engine == 'tesseract' else ['--quiet']), *tools.extra_args,
            str(self.input_file), str(target),
        ], self.options, tools.tesseract)

    # Recognition

    def recognize(self):
        if self.unreadable and self.unreadable_action in {'overlay', 'repair'} and not self.text_layer:
            raise ConfigurationError(OcrEngineTexts.tr("Tesseract does not support the confirmed text layer. Start OCR again."))
        rebuild = bool(self.unreadable and (self.unreadable_action == 'force' or not self.text_layer))
        self.reduced = self.large & (self.regular | (self.unreadable if rebuild else set()))
        if self.reduced:
            from .text_overlay import rasterize_large_pages

            reduced_input = self.root / 'reduced-input.pdf'
            rasterize_large_pages(self.input_file, reduced_input, self.reduced, self.cancelled)
            self.input_file = reduced_input
        if rebuild:
            yield from self.rebuild_pages()
        overlay = self.scant_overlay | self.large_overlay | (set() if rebuild else self.unreadable)
        if self.regular or not rebuild and (overlay or self.flattened) and (self.checked.signed or self.config.ocr_pdfa):
            yield from self.recognize_regular(overlay, rebuild)
        if overlay:
            yield from self.add_text_layers(overlay)

    def rebuild_pages(self):
        """Render the unreadable pages anew and recognize them."""
        from . import timing

        target = self.root / 'rebuilt.pdf' if self.regular else self.output_file
        force = ('--mode', 'force') if self.tools.skip[:1] == ('--mode',) else ('--force-ocr',)
        flags = (*self.flags[:-1], 'pdf') if self.regular else self.flags
        started_at = time.monotonic()
        yield self.ocr_job(force, self.unreadable, target, flags=flags, invalidate=self.checked.signed)
        timing.record(self.tools.engine, 'rebuild', len(self.unreadable), time.monotonic() - started_at, self.workers)
        self.input_file = target
        self.rebuilt = self.recognized(target, self.unreadable)

    def recognize_regular(self, overlay, rebuild):
        """Recognize the regular pages, or only convert the file (signatures, PDF/A)."""
        from . import timing

        target = self.root / 'base.pdf' if overlay else self.output_file
        if self.regular:
            numbers = self.regular if self.unreadable or self.scant_scan or self.large_overlay else self.chosen_pages
        else:
            numbers = overlay or self.flattened
        started_at = time.monotonic()
        yield self.ocr_job(self.tools.redo if self.regular and self.mode == 'redo' else self.tools.skip,
                           numbers, target, invalidate=self.checked.signed and not rebuild)
        if self.regular:
            timing.record(self.tools.engine, 'ocr', len(self.regular), time.monotonic() - started_at, self.workers)
        self.input_file = target
        self.regular_recognized = self.recognized(target, self.regular)

    def recognized(self, target, planned):
        """Pages with recognized text; without a report all planned ones."""
        from .recognition import page_scores

        started_at = time.perf_counter()
        report = page_scores(target.with_suffix('.txt'))
        diagnostics.event('ocr_flow_step', phase='sidecar', count=len(planned),
                          elapsed_ms=round((time.perf_counter() - started_at) * 1000, 2))
        if report is None:
            return planned
        for page in planned:
            self.scores[page] = report.get(page, (0, 0, 0))
        return {page for page in planned if self.scores[page][0]}

    def add_text_layers(self, overlay):
        """Lay text recognized by Tesseract invisibly over the pages, or repair their character mapping."""
        from . import timing

        started = time.monotonic()
        # Page → PDF with the text layer; page → box file and size of the image, for the repair.
        layers, samples = {}, {}
        yield from self.recognize_layers(sorted(overlay), layers, samples)
        if samples:
            self.repair_mapping(samples)
            for number in self.repaired:
                layers.pop(number, None)
        if layers:
            scores, self.overlaid = compose_overlay(
                self.input_file, self.output_file, layers, self.root, self.cancelled, self.deadline,
                keep_output=bool(self.regular_recognized or self.flattened or self.repaired),
            )
            self.scores.update(scores)
        else:
            self.output_file = self.input_file
        timing.record('tesseract', 'overlay', len(overlay), time.monotonic() - started, self.workers)

    def recognize_layers(self, pages, layers, samples):
        from .progress import notify
        from .text_overlay import render_document

        with render_document(self.input_file) as document:
            for start in range(0, len(pages), self.workers):
                batch = pages[start:start + self.workers]
                if self.cancelled.is_set():
                    raise UserCancelled()
                notify(OcrEngineTexts.tr("Text layer: page %1 of %2 in progress")
                       .replace('%1', str(start + len(batch))).replace('%2', str(len(pages))))
                jobs = [self.layer_job(document, number, layers, samples) for number in batch]
                batch_started = time.perf_counter()
                yield jobs[0] if len(jobs) == 1 else {'batch': jobs, 'page': batch[0]}
                diagnostics.event('ocr_flow_step', phase='tesseract', offset=batch[0], count=len(batch),
                                  elapsed_ms=round((time.perf_counter() - batch_started) * 1000, 2))

    def layer_job(self, document, number, layers, samples):
        """Render a page and return the call of Tesseract for its text layer."""
        from .text_overlay import DPI, render_page

        directory = self.root / f'overlay-{number}'
        directory.mkdir(exist_ok=True)
        image = directory / 'ocr-page.png'
        layer_base = directory / 'ocr-layer'
        layers[number] = layer_base.with_suffix('.pdf')
        layers[number].unlink(missing_ok=True)
        render_started = time.perf_counter()
        dpi = render_page(document, number, image)
        diagnostics.event('ocr_flow_step', phase='render', offset=number,
                          elapsed_ms=round((time.perf_counter() - render_started) * 1000, 2))
        if dpi < DPI:
            self.reduced.add(number)
        box_args = []
        if (self.unreadable_action == 'repair' and number in self.unreadable
                and not self.checked.signed and not self.config.ocr_pdfa):
            from PySide6.QtGui import QImageReader

            size = QImageReader(str(image)).size()
            samples[number] = (layer_base.with_suffix('.box'), size.width(), size.height())
            box_args = ['-c', 'tessedit_create_boxfile=1']
        settings = {'tessdata': self.config.ocr_tessdata} if self.config.ocr_tessdata else {}
        if self.workers > 1:
            # Several pages at once: Tesseract itself single-threaded.
            settings['engine_environment'] = (('OMP_THREAD_LIMIT', '1'),)
        tesseract = self.text_tools.tesseract
        return self.job([tesseract, str(image), str(layer_base), '-l', self.config.ocr_languages,
                         '--dpi', str(dpi), '-c', 'textonly_pdf=1', '-c', 'tessedit_create_pdf=1', *box_args],
                        settings, tesseract, number, directory)

    def repair_mapping(self, samples):
        """Correct the character mapping of the fonts; a failure only means that the text layer is used."""
        from .character_mapping import repair

        target = self.root / 'repaired.pdf'
        started = time.perf_counter()
        try:
            pages, self.repair_similarity = repair(
                self.input_file, target, samples, self.cancelled, dictionary=self.dictionary())
        except UserCancelled:
            raise
        except Exception as error:
            diagnostics.failure('ocr_font_mapping', error)
            pages = ()
        self.repaired = set(pages)
        diagnostics.event('ocr_flow_step', phase='font_mapping', count=len(self.repaired),
                          elapsed_ms=round((time.perf_counter() - started) * 1000, 2))
        if self.repaired:
            self.input_file = target

    def dictionary(self):
        if not self.dictionary_path:
            return None
        from ..search.related_terms import Thesaurus

        dictionary = Thesaurus(self.dictionary_path)
        return dictionary if dictionary.path.is_file() else None

    # Checks of the output

    def weak_pages(self):
        from .recognition import MIN_RECOGNIZED_CHARACTERS

        return tuple(sorted(page for page, score in self.scores.items() if score[0] < MIN_RECOGNIZED_CHARACTERS))

    def check_yield(self):
        """Refuse an output with hardly any recognized text, except if form values were merged."""
        from .recognition import FRAKTUR_VOWELLESS_FRACTION, MIN_FRAKTUR_WORDS, MIN_RECOGNIZED_CHARACTERS

        scores = self.scores.values()
        low_yield = scores and sum(score[0] for score in scores) < MIN_RECOGNIZED_CHARACTERS * len(scores)
        recognized = self.rebuilt or self.overlaid or self.regular_recognized or self.repaired
        if self.flattened or recognized and not low_yield:
            return
        message = OcrEngineTexts.tr("Hardly any text recognized (handwriting, very faint or coarse original?)")
        words = sum(score[1] for score in scores)
        without_vowels = sum(score[2] for score in scores)
        if (words >= MIN_FRAKTUR_WORDS and without_vowels > words * FRAKTUR_VOWELLESS_FRACTION
                and 'deu_latf' not in self.config.ocr_languages.split('+')):
            message += ' · ' + OcrEngineTexts.tr("Check the language pack “German (Fraktur)” (deu_latf).")
        raise _Skip(message, weak_pages=self.weak_pages())

    def check_output(self):
        """Analysis of an output that is complete and belongs to the unchanged source."""
        if self.flattened and not self.output_file.exists():
            self.output_file = self.input_file
        if self.cancelled.is_set():
            raise UserCancelled()
        if (
            not self.output_file.is_file()
            or not 0 < self.output_file.stat().st_size <= self.maximum
        ):
            raise ConfigurationError(
                OcrEngineTexts.tr("OCR output is missing or exceeds the size limit.")
            )
        result = self.analyzer(self.output_file, self.cancelled)
        if result.status == "uncheckable" or result.pages != self.checked.pages or result.encrypted or result.signed:
            raise ConfigurationError(
                OcrEngineTexts.tr("OCR output is not completely readable or has a different page count.")
            )
        if self.attachments:
            from ..pdf_audit.special import attachment_manifest
            if attachment_manifest(self.output_file) != self.attachments:
                raise ConfigurationError(OcrEngineTexts.tr("Embedded attachments are missing or were changed. No result file saved."))
        if self.flattened & set(result.form_pages):
            raise ConfigurationError(OcrEngineTexts.tr("Form values could not be merged completely into the page."))
        if self.pages_requiring_text() & set(result.no_text):
            raise ConfigurationError(OcrEngineTexts.tr(
                "OCR output still contains no extractable text on the affected image pages. No copy published."
            ))
        if self.rebuilt & set(result.unreadable):
            raise ConfigurationError(OcrEngineTexts.tr("Rebuilt pages still contain unreadable text."))
        self.check_source_unchanged()
        return result

    def pages_requiring_text(self):
        required = set(self.checked.image_pages)
        if self.mode != "redo":
            required &= set(self.checked.no_text)
        if self.chosen_pages is not None:
            required &= set(self.chosen_pages)
        return required & self.regular_recognized | self.rebuilt

    def check_source_unchanged(self):
        if signature(self.source.stat()) != self.before:
            raise ConfigurationError(
                OcrEngineTexts.tr("The original was changed during OCR; the result is not published.")
            )
        if digest(self.source) != digest(self.original_copy):
            raise ConfigurationError(OcrEngineTexts.tr("Original content changed during OCR; nothing published."))

    # Publication

    def publish(self):
        """Target, backup and recovery record of the stored output."""
        if self.replace_source:
            if self.before_publish is not None:
                self.before_publish(self.source, digest(self.output_file))
            backup, journal = replace_original(
                self.source, self.output_file, self.original_copy, self.before, self.cancelled,
                recycle=self.recycle_original, authorize_write=self.authorize_write, origin=self.write_origin,
            )
            return self.source, backup, journal
        from .placement import publish_result
        target = publish_result(self.output_file, self.source, self.config, self.maximum, self.cancelled,
                                roots=self.roots, before_publish=self.before_publish,
                                authorize_write=self.authorize_write)
        return target, "", ""

    def summary(self):
        if self.repaired:
            summary = OcrEngineTexts.tr("Character mapping repaired (%Ln page(s))", "", len(self.repaired))
            if self.overlaid:
                summary += ' · ' + OcrEngineTexts.tr("Text layer added (%Ln page(s))", "", len(self.overlaid))
            return summary
        if self.rebuilt:
            return OcrEngineTexts.tr("Pages rebuilt (%Ln page(s))", "", len(self.rebuilt))
        if self.overlaid:
            return OcrEngineTexts.tr("Unreadable text overlaid (%Ln page(s))", "", len(self.overlaid))
        return OcrEngineTexts.tr("OCR created. Please check the quality.")

    def result(self, target, backup, journal, pages):
        engines_used = []
        if self.regular_recognized or self.rebuilt:
            engines_used.append(self.tools.engine)
        if (self.overlaid or self.repaired) and 'tesseract' not in engines_used:
            engines_used.append('tesseract')
        diagnostics.event('ocr_engines_used', engines=engines_used)
        recognized = self.regular_recognized | self.rebuilt | self.overlaid
        return OcrResult(
            str(self.source),
            str(target),
            "replaced" if self.replace_source else "created",
            (self.tools.message + ". " + " ".join(self.option_notes) + " "
             #: %1 is the OCR mode identifier (auto, missing, mixed or redo).
             + OcrEngineTexts.tr("Text layer: %1.").replace('%1', self.mode) + " "
             + (OcrEngineTexts.tr("Original replaced.") + " " if self.replace_source else "") + self.summary() + " "
             + OcrEngineTexts.tr("Full-text search on the NAS may find the new text only after the next indexing.")),
            pages,
            str(backup), str(journal), self.mode,
            processed_pages=tuple(sorted(recognized | self.flattened | self.repaired)),
            overlay_pages=tuple(sorted(self.overlaid & self.unreadable)),
            rebuilt_pages=tuple(sorted(self.rebuilt)),
            placement='replace' if self.replace_source else self.config.ocr_placement,
            flattened_pages=tuple(sorted(self.flattened)),
            weak_pages=self.weak_pages(),
            reduced_pages=tuple(sorted(self.reduced & recognized)),
            engine='+'.join(engines_used),
            repaired_pages=tuple(sorted(self.repaired)),
            repair_similarity=self.repair_similarity or None,
        )


def run_batch(runner, jobs):
    """Recognize pages in parallel; the first error aborts and is reported."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = [pool.submit(runner, job['command'], job['root'], job['tesseract'], job['cancelled'],
                               job['timeout'], **job['options']) for job in jobs]
        errors = [future.exception() for future in futures]
    failed = next((error for error in errors if error is not None), None)
    if failed is not None:
        raise failed


def _process_pdf(*args,**kwargs):
    runner=kwargs.pop('runner',run_process)
    flow=PdfFlow(*args,**kwargs).run()
    try:
        job = next(flow)
        while True:
            try:
                if 'batch' in job:
                    run_batch(runner, job['batch'])
                else:
                    runner(job['command'],job['root'],job['tesseract'],job['cancelled'],job['timeout'],**job['options'])
            except Exception as error:
                if job['page'] and isinstance(error, OcrTimeout):
                    error = OcrTimeout(job['page'])
                job = flow.throw(error)
            else:
                job = next(flow)
    except StopIteration as ended:
        return ended.value
    finally:flow.close()
