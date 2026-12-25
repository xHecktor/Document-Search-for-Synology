"""One run of ``process_pdf`` with invented analysis results and recognizers; files are real."""
from contextlib import contextmanager
from pathlib import Path
import shutil
import threading
from types import SimpleNamespace
from unittest.mock import patch

from document_search.config.settings import Config
from document_search.ocr import character_mapping, discovery, engine, recycle, text_overlay, timing
from document_search.ocr.discovery import OcrToolchain
from document_search.ocr.progress import observe
from document_search.pdf_audit import special
from document_search.pdf_audit.analyzer import PdfResult

GOOD = 'enough readable words on this page'
READY = OcrToolchain('ready', 'synthetic tools', 'ocr', 'tesseract', skip=('--mode', 'skip'), redo=('--mode', 'redo'),
                     textonly_pdf=True, invalidate_signatures=True)


class OcrFlow:
    """``checked`` is the analysis of the source, ``result`` that of the output; ``log`` notes every step."""

    def __init__(self, folder, *, checked=None, result=None, tools=READY, config=None, workers=1, dpi=300, pages=2):
        self.folder, self.tools, self.workers, self.dpi = Path(folder), tools, workers, dpi
        self.source = self.folder / 'example.pdf'
        self.source.write_bytes(b'original')
        self.checked = dict(status='none', pages=pages, no_text=(1, 2), image_pages=(1, 2)) | (checked or {})
        self.result = dict(status='text', pages=pages) | (result or {})
        self.config = Config(**(config or {}))
        self.event = threading.Event()
        self.log = []
        self.sidecar = dict.fromkeys(range(1, pages + 1), GOOD)
        self.overlay_scores = None
        self.analyses = []
        self.manifests = None
        self.repaired = ()
        self.on_run = lambda command: None

    def analyzer(self, path, cancelled, *, password=None, prepare_output=None, **options):
        if prepare_output is not None:
            self.log.append(('prepare', password, options))
            if options.get('flatten_pages') != ['fails']:
                Path(prepare_output).write_bytes(b'prepared')
            return PdfResult('', 'none')
        if Path(path).name == 'input.pdf':
            self.log.append(('check', password))
            return PdfResult('', **(self.analyses.pop(0) if self.analyses else self.checked))
        return PdfResult('', **self.result)

    def runner(self, command, root, tesseract, cancelled, timeout, **options):
        shown = [value.replace(str(root), '').replace('\\', '/') for value in command]
        self.log.append(('run', shown, tesseract, options))
        self.on_run(command)
        if '--sidecar' in command:
            target = Path(command[-1])
            target.write_bytes(b'recognized')
            if self.sidecar is not None:
                target.with_suffix('.txt').write_text('\f'.join(self.sidecar.values()), encoding='utf-8')

    def _compose(self, source, target, layers, root, cancelled, deadline, *, keep_output):
        self.log.append(('compose', Path(source).name, sorted(layers), keep_output))
        Path(target).write_bytes(b'composed')
        scores = self.overlay_scores or dict.fromkeys(layers, (30, 5, 0))
        return scores, {page for page, score in scores.items() if score[0]}

    def _repair(self, source, target, samples, cancelled, *, dictionary=None):
        self.log.append(('repair', {page: sample[0].name for page, sample in samples.items()}, dictionary is not None))
        if isinstance(self.repaired, BaseException):
            raise self.repaired
        Path(target).write_bytes(b'repaired')
        return self.repaired, dict(before=0.1, after=0.9)

    def _reduce(self, source, target, pages, cancelled):
        self.log.append(('reduce', sorted(pages)))
        shutil.copyfile(source, target)

    def _manifest(self, path):
        return self.manifests.pop(0) if self.manifests else ('attachment',)

    @contextmanager
    def _document(self, path):
        yield Path(path).name

    def _event(self, name, **values):
        self.log.append((name, {key: value for key, value in values.items() if key != 'elapsed_ms'}))

    def _recycle(self, candidate, source):
        target = self.folder / 'trash.bak'
        candidate.rename(target)
        return str(target)

    @contextmanager
    def doubles(self):
        diagnostics = SimpleNamespace(event=self._event, failure=lambda name, error: self.log.append((name, repr(error))))
        with patch.object(engine, 'diagnostics', diagnostics), patch.object(engine, 'ocr_workers', lambda config: self.workers), \
                patch.object(engine, 'compose_overlay', self._compose), patch.object(character_mapping, 'repair', self._repair), \
                patch.object(text_overlay, 'rasterize_large_pages', self._reduce), \
                patch.object(text_overlay, 'render_document', self._document), \
                patch.object(text_overlay, 'render_page', lambda document, number, image: self.dpi), \
                patch.object(special, 'attachment_manifest', self._manifest), \
                patch.object(timing, 'record', lambda name, route, pages, seconds, workers: self.log.append((name, route, pages))), \
                patch.object(discovery, 'probe_tesseract', lambda config, cancelled: self.tesseract), \
                patch.object(recycle, 'availability', lambda source: (True, '')), \
                patch.object(recycle, 'recycle_original', self._recycle):
            yield

    tesseract = OcrToolchain('missing', '')

    def run(self, **options):
        with self.doubles(), observe(lambda text: self.log.append(('progress', text))):
            return engine.process_pdf(self.source, self.folder, self.config, self.tools, self.event,
                                      **dict(dict(analyzer=self.analyzer, runner=self.runner, mode='auto'), **options))

    def commands(self):
        return [entry[1] for entry in self.log if entry[0] == 'run']

    def steps(self, *names):
        return [entry[1:] for entry in self.log if entry[0] in names]

    def files(self):
        return sorted(path.name for path in self.folder.iterdir())
