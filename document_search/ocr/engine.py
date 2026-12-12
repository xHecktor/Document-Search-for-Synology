"""Sequential opt-in OCR copies, isolated processes and atomic no-overwrite publication."""
from document_search import console_process


from dataclasses import dataclass
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from ..pdf_audit.engine import PLACEHOLDER, network_path, isolated_analysis
from ..pdf_audit.cache import signature
from ..errors import UserCancelled, ConfigurationError
from .. import diagnostics
from .private_temp import private_directory
from .replacement import digest, replace_original, preserve_acl, ReplacementUnconfirmed

OCR_BASE_SECONDS = 900
OCR_SECONDS_PER_PAGE = 20


def ocr_workers(config):
    """Gleichzeitige Seiten laut Einstellung, gebremst bei wenig freiem Speicher."""
    from .capacity import for_run
    workers, wanted = for_run(config)
    from .. import diagnostics
    diagnostics.event('ocr_workers', workers=workers, cores=wanted)
    if workers < wanted:
        from .progress import notify
        notify(f'Wenig freier Arbeitsspeicher: {workers} statt {wanted} Seiten gleichzeitig')
    return workers


def file_timeout(cap, pages):
    return min(cap, OCR_BASE_SECONDS + OCR_SECONDS_PER_PAGE * pages)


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
            f"OCR wurde nicht erfolgreich beendet (Code {report['code']}). Installation oder Datei prüfen.",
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


def run_worker(job, result, cancelled, timeout, *, progress_file=None, page_total=None, result_limit=1000):
    if cancelled.is_set():
        raise UserCancelled()
    if timeout <= 0:
        raise ConfigurationError('OCR-Zeitlimit erreicht.')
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
            if progress_file is not None and progress_file.is_file() and progress_file.stat().st_size < 1024:
                try:
                    value=json.loads(progress_file.read_text(encoding="utf-8"))
                    page=value.get("page")
                    count=value.get("count", page)
                    if (type(page) is int and type(count) is int and 0<page<=100000 and 0<count<=100000
                            and (page,value.get("done"))!=seen):
                        from .progress import notify, page_progress
                        notify(page_progress(count, page_total, value.get('done') is True))
                        seen = (page, value.get('done'))
                except (OSError,ValueError):pass
            if cancelled.wait(0.1):
                raise UserCancelled()
            if time.monotonic() > deadline:
                detail = f' bei Seite {seen[0]}' if seen else ' vor der ersten erkannten Seite'
                raise ConfigurationError(f'OCR-Zeitlimit erreicht{detail}.')
        if cancelled.is_set():
            raise UserCancelled()
        if process.returncode or not result.is_file() or result.stat().st_size > result_limit:
            raise ConfigurationError("OCR-Arbeitsprozess ist fehlgeschlagen.")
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
        raise ConfigurationError(report.get('message', 'PDF-Textebenen konnten nicht eingefügt werden.'))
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
            raise ConfigurationError("OCR-Dateigrößenlimit überschritten.")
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
        raise ConfigurationError("Kein freier OCR-Ausgabename verfügbar.")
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
        return OcrResult(str(source),status='skipped',message=str(error))


def pdf_flow(
    source,
    destination,
    config,
    tools,
    cancelled,
    *,
    allow_smb=False,
    runner=run_process,
    analyzer=isolated_analysis,
    mode="missing",
    replace_source=False,
    recycle_original=True,
    password=None,
    allow_restricted=False,
    allow_signed=False,
    allow_unprotected_output=False,
    pages=None,
    roots=(),
    before_publish=None,
    authorize_write=None,
    write_origin=None,
    unreadable_action="auto",
    dictionary_path=None,
    request_password=None,
    flatten_forms=False,
    allow_attachment_replace=False,
    mismatch_pages=None,
    compared_identity=None,
):
    source = Path(source)
    destination = Path(destination)
    started = time.monotonic()
    try:
        if mode not in {"auto", "missing", "mixed", "redo"}:
            raise ConfigurationError("Unbekannter OCR-Modus.")
        if mode == "redo" and not tools.redo:
            raise ConfigurationError("Diese OCRmyPDF-Version unterstützt das sichere Erneuern der OCR nicht.")
        if cancelled.is_set():
            raise UserCancelled()
        if not tools.ready:
            return OcrResult(str(source), status="skipped", message=tools.message)
        if network_path(source) and not allow_smb:
            return OcrResult(
                str(source),
                status="skipped",
                message="SMB-Verarbeitung ist nicht ausdrücklich aktiviert.",
            )
        info = source.stat(follow_symlinks=False)
        if getattr(info, "st_file_attributes", 0) & PLACEHOLDER:
            return OcrResult(
                str(source),
                status="skipped",
                message="Online-Platzhalter; wird nicht heruntergeladen.",
            )
        if source.is_symlink() or source.resolve().parent != source.parent.resolve():
            return OcrResult(
                str(source),
                status="skipped",
                message="Dateiverknüpfung wird nicht automatisch verfolgt.",
            )
        if (
            network_path(source.resolve()) or network_path(destination)
        ) and not allow_smb:
            return OcrResult(
                str(source),
                status="skipped",
                message="SMB-Verarbeitung ist nicht ausdrücklich aktiviert.",
            )
        destination_info = destination.stat(follow_symlinks=False)
        if (
            not destination.is_dir()
            or destination.is_symlink()
            or getattr(destination_info, "st_file_attributes", 0)
            & (PLACEHOLDER | 0x400)
        ):
            raise ConfigurationError(
                "Zielordner ist nicht lokal verfügbar oder eine Verknüpfung."
            )
        if os.name == 'nt':
            from .long_paths import path_length
            from .placement import target_path

            intended = source if replace_source else target_path(source, config, roots=roots, collision=False)
            length = path_length(intended)
            if length >= 32767 or path_length(intended.name) > 255:
                raise ConfigurationError(f'Der OCR-Zielpfad hat {length} Zeichen und überschreitet die Windows-Pfadgrenze.')
        maximum = min(config.ocr_max_mb, 128) * 1024 * 1024
        if info.st_size > maximum:
            raise ConfigurationError(
                "PDF überschreitet das OCR-Größenlimit (maximal 128 MiB)."
            )
        before = signature(info)
        with private_directory(prefix="sds-ocr-") as directory:
            root = Path(directory)
            input_file = root / "input.pdf"
            output_file = root / "output.pdf"
            with source.open("rb") as incoming, input_file.open("xb") as outgoing:
                copy_bounded(incoming, outgoing, maximum, cancelled)
            if signature(source.stat()) != before:
                raise ConfigurationError(
                    "Quelldatei wurde während der Vorbereitung geändert."
                )
            checked = analyzer(input_file, cancelled, password=password) if password is not None else analyzer(input_file, cancelled)
            while checked.protection == 'password' and allow_unprotected_output and request_password is not None:
                password = request_password(str(source))
                if password is None:
                    return OcrResult(str(source), status='skipped', message='Übersprungen: geschützt, nicht freigegeben')
                checked = analyzer(input_file, cancelled, password=password)
            from .pages import selected_pages,page_argument
            chosen_pages=selected_pages(pages,checked.pages)
            mismatch = set(selected_pages(mismatch_pages, checked.pages) or ()) if checked.pages else set()
            if mismatch and signature(info, source) != compared_identity:
                return OcrResult(str(source), status='skipped',
                                 message='Die Datei wurde seit dem Textabgleich geändert. Erneut prüfen.')
            if mode=="auto":mode="mixed" if checked.status=="partial" else "missing"
            if checked.status == "uncheckable":
                message = 'Übersprungen: Zertifikatsverschlüsselung nicht unterstützt' if checked.protection == 'certificate' else checked.reason
                return OcrResult(str(source), status="skipped", message=message)
            if checked.restricted and not allow_restricted:
                if request_password is not None:
                    return OcrResult(str(source), status='skipped', message='Übersprungen: geschützt, nicht freigegeben')
                raise ConfigurationError("Bearbeitungs-/Kopierbeschränkungen: dateibezogene Freigabe fehlt.")
            if checked.signed and not allow_signed:
                return OcrResult(str(source), status="skipped", message="Übersprungen: geschützt, nicht freigegeben")
            if checked.signed and not tools.invalidate_signatures:
                raise ConfigurationError("Diese OCRmyPDF-Version unterstützt die bestätigte Signaturentfernung nicht.")
            if checked.encrypted and not allow_unprotected_output:
                raise ConfigurationError("Ausgabeschutz ungeklärt. Ohne ausdrückliche Freigabe wird keine unverschlüsselte Ausgabe erzeugt.")
            chosen = set(chosen_pages or range(1, checked.pages + 1))
            flattened = chosen & set(checked.form_pages) if flatten_forms and not replace_source else set()
            if checked.status == "text" and mode != "redo" and not (flattened or mismatch or checked.scant_scan):
                return OcrResult(str(source), status="skipped", message="Übersprungen: bereits durchsuchbar", pages=checked.pages)
            if checked.attachments and replace_source and not allow_attachment_replace:
                return OcrResult(str(source), status='skipped', message='Übersprungen: Original mit Anhängen nicht freigegeben')
            unreadable = chosen & (set(checked.unreadable) | mismatch)
            scant_scan = chosen & set(checked.scant_scan)
            missing = chosen & set(checked.no_text) & set(checked.image_pages)
            if chosen_pages is not None:
                missing |= chosen & set(checked.graphics)
            regular = (chosen if mode == "redo" else missing) - unreadable - scant_scan
            large = set(checked.large_pages)
            # Darüberlegen braucht Tesseract mit reiner Textebene. Ist eine andere
            # Engine gewählt (PaddleOCR), legt Tesseract nur die Textebene,
            # wenn es bereit ist. Neu aufgebaute Seiten erkennt die gewählte
            # Engine (24.11.2026).
            text_tools = tools if tools.engine == 'tesseract' else None
            needs_layer = scant_scan or regular & large or (unreadable and unreadable_action != 'force')
            if text_tools is None and needs_layer:
                from dataclasses import replace as replace_config
                from .discovery import probe_tesseract
                candidate = probe_tesseract(replace_config(config, ocr_engine='tesseract'), cancelled)
                text_tools = candidate if candidate.ready else None
            text_layer = bool(text_tools and text_tools.textonly_pdf)
            large_overlay = regular & large if text_layer and mode != 'redo' else set()
            regular -= large_overlay
            skipped_unreadable = False
            if skipped_unreadable and not (regular or large_overlay or flattened):
                return OcrResult(str(source), status='skipped', message='Übersprungen: Text nicht lesbar, Tesseract mit Textebene nicht verfügbar')
            scant_overlay = scant_scan if text_layer else set()
            if scant_scan and not (scant_overlay or regular or unreadable or large_overlay or flattened):
                return OcrResult(str(source), status='skipped',
                                 message='Übersprungen: Scan mit wenig Text benötigt Tesseract mit textonly_pdf.')
            if not (regular or unreadable or scant_overlay or large_overlay or flattened):
                return OcrResult(str(source), status="skipped", message="Keine belegten bildbasierten Seiten ohne Text.", pages=checked.pages)
            if mode == "missing" and checked.status == "partial":
                raise ConfigurationError("Gemischtes Dokument: „Fehlende Textstellen ergänzen“ wählen.")
            if replace_source and not checked.writable:
                raise ConfigurationError("Quelldatei ist schreibgeschützt; eine OCR-Kopie erstellen.")
            original_copy = input_file
            if checked.encrypted or flattened:
                input_file = root / "authorized-input.pdf"
                prepared = analyzer(original_copy, cancelled, password=password, prepare_output=input_file,
                                    allow_restricted=allow_restricted, allow_signed=allow_signed,
                                    **({'flatten_pages': sorted(flattened)} if flattened else {}))
                if prepared.status == "uncheckable" or not input_file.is_file():
                    raise ConfigurationError("PDF konnte nicht autorisiert vorbereitet werden.")
            password = None
            from ..pdf_audit.special import attachment_manifest
            attachments = attachment_manifest(input_file) if checked.attachments else ()
            if checked.attachments and not attachments:
                raise ConfigurationError('Eingebettete Anhänge konnten nicht geprüft werden.')
            from .options import command_options
            flags,option_notes=command_options(config,tools,mode)
            from .progress import notify
            for note in option_notes:notify(note)
            options = {'tessdata':config.ocr_tessdata} if config.ocr_tessdata and tools.engine=='tesseract' else {}
            if tools.engine_environment:
                options['engine_environment'] = tools.engine_environment
                if runner is run_process:
                    options['page_total'] = checked.pages
            if tools.ghostscript:options['ghostscript']=tools.ghostscript

            deadline = time.monotonic() + file_timeout(config.ocr_timeout_seconds, len(regular | unreadable | scant_overlay | large_overlay))

            workers = ocr_workers(config)
            from . import timing

            def job(command, settings, number=None, directory=None, chain=None):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ConfigurationError(f'OCR-Zeitlimit erreicht bei Seite {number}.' if number else 'OCR-Zeitlimit erreicht.')
                return dict(command=command, root=directory or root, tesseract=(chain or tools).tesseract,
                            cancelled=cancelled, timeout=remaining, options=settings, page=number)

            def ocr_job(flags_mode, numbers, source_pdf, target_pdf, *, flags=flags, invalidate=False, chain=None):
                chain = chain or tools
                settings = options
                if chain is not tools:
                    settings = {'tessdata': config.ocr_tessdata} if config.ocr_tessdata else {}
                    if chain.ghostscript:
                        settings['ghostscript'] = chain.ghostscript
                return job([
                    chain.executable, '-l', config.ocr_languages, *flags_mode,
                    *(['--invalidate-digital-signatures'] if invalidate else []), *flags,
                    *(['--pages', page_argument(numbers)] if numbers else []),
                    '--sidecar', str(target_pdf.with_suffix('.txt')),
                    '--optimize', '0', '--jobs', str(workers),
                    *(['--verbose', '1'] if chain.engine == 'tesseract' else ['--quiet']), *chain.extra_args,
                    str(source_pdf), str(target_pdf),
                ], settings, chain=chain)

            rebuilt = set()
            overlaid = set()
            scores = {}
            from .recognition import (FRAKTUR_VOWELLESS_FRACTION, MIN_FRAKTUR_WORDS,
                                      MIN_RECOGNIZED_CHARACTERS, page_scores)

            def recognized(target, planned):
                started_at = time.perf_counter()
                report = page_scores(target.with_suffix('.txt'))
                diagnostics.event('ocr_flow_step', phase='sidecar', count=len(planned),
                                  elapsed_ms=round((time.perf_counter() - started_at) * 1000, 2))
                if report is None:
                    return planned
                for page in planned:
                    scores[page] = report.get(page, (0, 0, 0))
                return {page for page in planned if scores[page][0]}
            if unreadable and not skipped_unreadable and unreadable_action in {'overlay', 'repair'} and not text_layer:
                raise ConfigurationError('Tesseract unterstützt die bestätigte Textebene nicht. OCR erneut starten.')
            rebuild = bool(unreadable and not skipped_unreadable and
                           (unreadable_action == 'force' or not text_layer))
            reduced = large & (regular | (unreadable if rebuild else set()))
            if reduced:
                from .text_overlay import rasterize_large_pages

                reduced_input = root / 'reduced-input.pdf'
                rasterize_large_pages(input_file, reduced_input, reduced, cancelled)
                input_file = reduced_input
            if rebuild:
                target = root / 'rebuilt.pdf' if regular else output_file
                force = ('--mode', 'force') if tools.skip[:1] == ('--mode',) else ('--force-ocr',)
                force_flags = (*flags[:-1], 'pdf') if regular else flags
                started_at = time.monotonic()
                yield ocr_job(force, unreadable, input_file, target, flags=force_flags, invalidate=checked.signed)
                timing.record(tools.engine, 'rebuild', len(unreadable), time.monotonic() - started_at, workers)
                input_file = target
                rebuilt = recognized(target, unreadable)

            overlay = scant_overlay | large_overlay | (unreadable if not skipped_unreadable and not rebuild else set())
            regular_recognized = set()
            if regular or not rebuild and (overlay or flattened) and (checked.signed or config.ocr_pdfa):
                target = root / 'base.pdf' if overlay else output_file
                numbers = (regular if unreadable or scant_scan or large_overlay else chosen_pages) if regular else overlay or flattened
                started_at = time.monotonic()
                yield ocr_job(tools.redo if regular and mode == 'redo' else tools.skip,
                              numbers, input_file, target, invalidate=checked.signed and not rebuild)
                if regular:
                    timing.record(tools.engine, 'ocr', len(regular), time.monotonic() - started_at, workers)
                input_file = target
                regular_recognized = recognized(target, regular)

            repaired = set()
            repair_similarity = {}
            repair_requested = (unreadable_action == 'repair' and unreadable and not checked.signed
                                and not config.ocr_pdfa)
            if overlay:
                from .text_overlay import DPI, render_document, render_page
                settings = {'tessdata': config.ocr_tessdata} if config.ocr_tessdata else {}
                if workers > 1:
                    # Mehrere Seiten gleichzeitig: Tesseract selbst einfädig.
                    settings['engine_environment'] = (('OMP_THREAD_LIMIT', '1'),)
                pending = sorted(overlay)
                layers, samples = {}, {}
                pages_started = 0
                overlay_started = time.monotonic()
                with render_document(input_file) as document:
                    while pending:
                        batch, pending = pending[:workers], pending[workers:]
                        if cancelled.is_set():
                            raise UserCancelled()
                        pages_started += len(batch)
                        notify(f'Textebene: Seite {pages_started} von {len(overlay)} in Arbeit')
                        jobs = []
                        for number in batch:
                            directory = root / f'overlay-{number}'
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
                                reduced.add(number)
                            box_args = []
                            if repair_requested and number in unreadable:
                                from PySide6.QtGui import QImageReader

                                size = QImageReader(str(image)).size()
                                samples[number] = (layer_base.with_suffix('.box'), size.width(), size.height())
                                box_args = ['-c', 'tessedit_create_boxfile=1']
                            jobs.append(job([text_tools.tesseract, str(image), str(layer_base), '-l', config.ocr_languages,
                                             '--dpi', str(dpi), '-c', 'textonly_pdf=1', '-c', 'tessedit_create_pdf=1', *box_args],
                                            dict(settings), number, directory, chain=text_tools))
                        batch_started = time.perf_counter()
                        yield jobs[0] if len(jobs) == 1 else {'batch': jobs, 'page': batch[0]}
                        diagnostics.event('ocr_flow_step', phase='tesseract', offset=batch[0], count=len(batch),
                                          elapsed_ms=round((time.perf_counter() - batch_started) * 1000, 2))
                if samples:
                    from .character_mapping import repair

                    repair_target = root / 'repaired.pdf'
                    repair_started = time.perf_counter()
                    try:
                        dictionary = None
                        if dictionary_path:
                            from ..search.related_terms import Thesaurus

                            candidate = Thesaurus(dictionary_path)
                            if candidate.path.is_file():
                                dictionary = candidate
                        repaired_pages, repair_similarity = repair(
                            input_file, repair_target, samples, cancelled, dictionary=dictionary)
                    except UserCancelled:
                        raise
                    except Exception as error:
                        diagnostics.failure('ocr_font_mapping', error)
                        repaired_pages = ()
                    repaired = set(repaired_pages)
                    diagnostics.event('ocr_flow_step', phase='font_mapping', count=len(repaired),
                                      elapsed_ms=round((time.perf_counter() - repair_started) * 1000, 2))
                    if repaired:
                        input_file = repair_target
                        for number in repaired:
                            layers.pop(number, None)
                if layers:
                    overlay_scores, overlaid = compose_overlay(
                        input_file, output_file, layers, root, cancelled, deadline,
                        keep_output=bool(regular_recognized or flattened or repaired),
                    )
                else:
                    output_file = input_file
                    overlay_scores, overlaid = {}, set()
                scores.update(overlay_scores)
                timing.record('tesseract', 'overlay', len(overlay), time.monotonic() - overlay_started, workers)

            weak = tuple(sorted(page for page, score in scores.items() if score[0] < MIN_RECOGNIZED_CHARACTERS))
            low_yield = scores and sum(score[0] for score in scores.values()) < MIN_RECOGNIZED_CHARACTERS * len(scores)
            words = sum(score[1] for score in scores.values())
            without_vowels = sum(score[2] for score in scores.values())
            fraktur = (words >= MIN_FRAKTUR_WORDS and without_vowels > words * FRAKTUR_VOWELLESS_FRACTION
                       and 'deu_latf' not in config.ocr_languages.split('+'))
            if not flattened and (low_yield or not (rebuilt or overlaid or regular_recognized or repaired)):
                message = 'Kaum Text erkannt (Handschrift, sehr blasse oder grobe Vorlage?)'
                if fraktur:
                    message += ' · Sprachpaket „Deutsch (Fraktur)“ (deu_latf) prüfen.'
                return OcrResult(str(source), status='skipped', message=message, weak_pages=weak)
            if flattened and not output_file.exists():
                output_file = input_file
            if cancelled.is_set():
                raise UserCancelled()
            if (
                not output_file.is_file()
                or not 0 < output_file.stat().st_size <= maximum
            ):
                raise ConfigurationError(
                    "OCR-Ausgabe fehlt oder überschreitet das Größenlimit."
                )
            result = analyzer(output_file, cancelled)
            if result.status == "uncheckable" or result.pages != checked.pages or result.encrypted or result.signed:
                raise ConfigurationError(
                    "OCR-Ausgabe ist nicht vollständig lesbar oder hat eine andere Seitenzahl."
                )
            if attachments and attachment_manifest(output_file) != attachments:
                raise ConfigurationError('Eingebettete Anhänge fehlen oder wurden verändert. Keine Ergebnisdatei abgelegt.')
            if flattened & set(result.form_pages):
                raise ConfigurationError('Formularwerte konnten nicht vollständig in die Seite übernommen werden.')
            required = (set(checked.image_pages) if mode == "redo" else set(checked.no_text) & set(checked.image_pages))
            if chosen_pages is not None:required&=set(chosen_pages)
            required = (required & regular_recognized) | rebuilt
            if required & set(result.no_text):
                raise ConfigurationError(
                    "OCR-Ausgabe enthält auf betroffenen Bildseiten weiterhin keinen extrahierbaren Text. Keine Kopie veröffentlicht."
                )
            if rebuilt & set(result.unreadable):
                raise ConfigurationError('Neu aufgebaute Seiten enthalten weiterhin unlesbaren Text.')
            if signature(source.stat()) != before:
                raise ConfigurationError(
                    "Original wurde während OCR verändert; Ergebnis wird nicht veröffentlicht."
                )
            if digest(source) != digest(original_copy):
                raise ConfigurationError("Originalinhalt während OCR verändert; keine Veröffentlichung.")
            backup = journal = ""
            if replace_source:
                if before_publish is not None:
                    before_publish(source, digest(output_file))
                backup, journal = replace_original(
                    source, output_file, original_copy, before, cancelled,
                    recycle=recycle_original, authorize_write=authorize_write, origin=write_origin,
                )
                target = source
            else:
                from .placement import publish_result
                target=publish_result(output_file,source,config,maximum,cancelled,roots=roots,before_publish=before_publish, authorize_write=authorize_write)
            if repaired:
                summary = f'Zeichenzuordnung repariert ({len(repaired)} Seiten)'
                if overlaid:
                    summary += f' · Textebene ergänzt ({len(overlaid)} Seiten)'
            elif rebuilt:
                summary = f'Seiten neu aufgebaut ({len(rebuilt)} Seiten)'
            elif overlaid:
                summary = f'Unlesbaren Text überlagert ({len(overlaid)} Seiten)'
            else:
                summary = "OCR erstellt. Qualität bitte prüfen."
            if skipped_unreadable:
                summary += ' · Übersprungen: Text nicht lesbar, Tesseract mit Textebene nicht verfügbar'
            engines_used = []
            if regular_recognized or rebuilt:
                engines_used.append(tools.engine)
            if (overlaid or repaired) and 'tesseract' not in engines_used:
                engines_used.append('tesseract')
            diagnostics.event('ocr_engines_used', engines=engines_used)
            return OcrResult(
                str(source),
                str(target),
                "replaced" if replace_source else "created",
                tools.message+". "+" ".join(option_notes)+f" Textebene: {mode}. "+("Original ersetzt. " if replace_source else "") + summary + " Die Volltextsuche auf der NAS findet den neuen Text möglicherweise erst nach der nächsten Indizierung.",
                result.pages,
                str(backup), str(journal), mode, tuple(sorted(regular_recognized | rebuilt | overlaid | flattened | repaired)),
                tuple(sorted(overlaid & unreadable)), tuple(sorted(rebuilt)), skipped_unreadable,
                'replace' if replace_source else config.ocr_placement,
                tuple(sorted(flattened)), weak, tuple(sorted(reduced & (regular_recognized | rebuilt | overlaid))),
                engine='+'.join(engines_used), repaired_pages=tuple(sorted(repaired)),
                repair_similarity=repair_similarity or None,
            )
    except UserCancelled:
        raise
    except ReplacementUnconfirmed as error:
        return OcrResult(str(source), message=str(error), backup=str(error.backup), journal=str(error.journal))
    except EngineProcessError as error:
        return OcrResult(str(source), message=str(error), engine=error.engine, engine_failed=error.engine == tools.engine)
    except ConfigurationError as error:
        return OcrResult(str(source), message=str(error))
    except Exception as error:
        diagnostics.failure("ocr", error)
        return OcrResult(
            str(source),
            message="OCR fehlgeschlagen. Datei, Zielrechte und Installation prüfen. Vorhandene Sicherungen bleiben erhalten.",
        )
    finally:
        password = None
        diagnostics.event(
            "ocr_finished", engine=tools.engine, elapsed_ms=round((time.monotonic() - started) * 1000)
        )


def run_batch(runner, jobs):
    """Seiten gleichzeitig erkennen; erster Fehler bricht ab und wird gemeldet."""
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
    flow=pdf_flow(*args,**kwargs)
    try:
        job = next(flow)
        while True:
            try:
                if 'batch' in job:
                    run_batch(runner, job['batch'])
                else:
                    runner(job['command'],job['root'],job['tesseract'],job['cancelled'],job['timeout'],**job['options'])
            except Exception as error:
                if job['page'] and isinstance(error, ConfigurationError) and 'OCR-Zeitlimit' in str(error):
                    error = ConfigurationError(f'OCR-Zeitlimit erreicht bei Seite {job["page"]}.')
                job = flow.throw(error)
            else:
                job = next(flow)
    except StopIteration as ended:
        return ended.value
    finally:flow.close()
