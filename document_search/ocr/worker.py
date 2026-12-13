"""Isolated OCR process tree; invoked before Qt imports in the frozen application."""
from document_search import console_process


import json
import os
from pathlib import Path
import re
import subprocess
from time import perf_counter
from ..pdf_audit.resource_limit import limit_memory
from .discovery import environment, prepare_external_loader

WORKER_MEMORY = 3 * 1024**3
JOB_NAME_ENV = 'SDS_OCR_WORKER_JOB'


def job_join_report(result):
    return Path(result).with_suffix('.joined')


def isolate_worker(result):
    name = os.environ.pop(JOB_NAME_ENV, '')
    if os.name == 'nt' and name:
        from ..windows_job import WindowsJob

        WindowsJob.join_current_process(name)
        job_join_report(result).touch()
        return True
    return limit_memory(memory_bytes=WORKER_MEMORY, kill_children=True)


def run_with_page_progress(command, directory, env):
    """Keep only OCRmyPDF's numeric page prefix from its diagnostic stream."""
    progress = Path(directory) / 'progress.json'
    staging = progress.with_suffix('.tmp')
    page_prefix = re.compile(rb'^ {0,7}([1-9]\d{0,4}) +\S')
    seen = set()
    with console_process.popen(command, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, purpose='ocr_engine') as process:
        while line := process.stdout.readline(4096):
            match = page_prefix.match(line)
            if match:
                page = int(match[1])
                if page not in seen and len(seen) < 100000:
                    # Bei mehreren Kernen kommen Seiten durcheinander; gemeldet
                    # wird die Zahl begonnener Seiten, damit die Anzeige steigt.
                    seen.add(page)
                    staging.write_text(json.dumps({'page': page, 'count': len(seen), 'done': False}), encoding='utf-8')
                    try:
                        staging.replace(progress)
                    except PermissionError:
                        pass  # Windows can briefly hold the previous progress file open.
        return process.wait()


def write_overlay(directory, options):
    from pypdf import PdfWriter

    from .recognition import text_score
    from .text_overlay import add_text_layer

    timings = []

    def record(phase, page, started):
        timings.append((phase, page, round((perf_counter() - started) * 1000, 2)))

    started = perf_counter()
    writer = PdfWriter(clone_from=options['input'])
    record('clone', 0, started)
    scores = {}
    recognized = []
    for page in options['pages']:
        started = perf_counter()
        text = add_text_layer(writer, page, Path(directory) / f'overlay-{page}' / 'ocr-layer.pdf')
        record('merge', page, started)
        started = perf_counter()
        scores[page] = text_score(text)
        record('score', page, started)
        if text:
            recognized.append(page)
    if recognized or options['keep_output']:
        started = perf_counter()
        writer.write(options['output'])
        record('write', 0, started)
    return {'code': 0, 'scores': scores, 'recognized': recognized, 'timings': timings}


def overlay_report(directory, options):
    """Overlay failures go back as key and page; the GUI process shows the text."""
    from .text_overlay import OverlayError

    try:
        return write_overlay(directory, options)
    except OverlayError as error:
        return {'code': -1, 'message_key': error.key, 'message_page': error.page}


def run_job(job_file, result_file):
    result = {"code": -1}
    prepare_external_loader()
    try:
        if not isolate_worker(result_file):
            raise ValueError("Process isolation unavailable")
        raw = Path(job_file).read_bytes()
        if len(raw) > 1024**2:
            raise ValueError("Job too large")
        job = json.loads(raw)
        if 'overlay' in job:
            result = overlay_report(job['directory'], job['overlay'])
            Path(result_file).write_text(json.dumps(result), encoding="utf-8")
            return 0
        if len(raw) > 32000:
            raise ValueError("Job too large")
        env=environment(job["tesseract"],job.get("tessdata",""),job.get('ghostscript',''))
        extra=job.get("engine_environment",{})
        if not set(extra)<={"SDS_PADDLE_MODELS","SDS_OCR_PROGRESS","SDS_PADDLE_FAMILY","SDS_PADDLE_RECOGNIZER","SDS_PADDLE_LANGUAGES","SDS_PADDLE_READY","OMP_THREAD_LIMIT"} or not all(isinstance(value,str) for value in extra.values()):
            raise ValueError("Unsupported engine environment")
        env.update(extra)
        if job.get('track_pages'):
            result['code'] = run_with_page_progress(job['command'], job['directory'], env)
        else:
            result["code"] = console_process.run(
                job["command"],
                cwd=job["directory"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                purpose='ocr_engine',
            ).returncode
    except Exception:
        pass
    Path(result_file).write_text(json.dumps(result), encoding="utf-8")
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(run_job(sys.argv[1], sys.argv[2]))
