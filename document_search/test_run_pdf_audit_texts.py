"""Synthetic PDF check windows and PDF check messages shared by the test suite and the test run.

Every value is invented: no NAS, no OCR program and no user settings are read. The
dialog runs with temporary settings, a temporary cache and small generated PDFs.
Worker threads are not started; their ``run`` methods are called in the GUI thread
with replaced dependencies, so each message comes from the code that shows it.
"""

from contextlib import ExitStack, contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace

from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QMenu, QTableView, QWidget

from .text_snapshot import isolated, normalized, widget_texts
from .test_run_wait import wait_ms
from .ui.theme import apply_application_style


FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
BASELINE = FIXTURES / "texts_de" / "pdf_audit.json"
SIZE = (1100, 780)
_DATE = re.compile(r"\b\d{2}\.\d{2}\.(?:\d{4})?")
_SIZE = re.compile(r"\b\d+(?:[.,]\d+)? (?:[Bb]ytes|KB|MB)\b")


def german_reference():
    return json.loads(BASELINE.read_text(encoding="utf-8"))


@contextmanager
def _swap(target, name, value):
    """Replace one attribute for the duration of a capture (no unittest in the Windows build)."""
    previous = getattr(target, name)
    setattr(target, name, value)
    try:
        yield
    finally:
        setattr(target, name, previous)


@contextmanager
def _owned(own, window):
    """Register a window with the current test-run step while it is shown (see test_run_ocr_texts)."""
    release = own(window) if own is not None else None
    try:
        yield window
    finally:
        if release is not None:
            release()


@contextmanager
def _quiet_failures():
    """Keep the synthetic worker errors out of the real diagnostics (log, RECENT_ERRORS).

    The test run counts a ``failure`` event during a step as a surface error. The workers
    call ``diagnostics.failure`` through the module, so one replacement covers them.
    """
    from . import diagnostics

    with _swap(diagnostics, "failure", lambda kind, exc, **values: None):
        yield


def _raise(error):
    def call(*args, **kwargs):
        raise error
    return call


def _wait_for(check, state, seconds=10):
    deadline = monotonic() + seconds
    while not check() and monotonic() < deadline:
        wait_ms(10)
    if not check():
        raise AssertionError(f"PDF check did not settle: {state}")


def _segment(value):
    return re.sub(r"[/%.~\[\]]", lambda match: f"%{ord(match[0]):03d}", str(value))


def _clean(text, directory):
    text = str(text).replace(directory, "[path]")
    if os.name == "nt":
        # A folder path can end with a separator (…\synthetic\); it becomes "/" as on Linux.
        text = re.sub(r"\[path\](?:\\[^\\\s:*?\"<>|→·\n]+)+\\?",
                      lambda match: match[0].replace("\\", "/"), text)
    return normalized(_SIZE.sub("[size]", _DATE.sub("[date]", text)))


def _replacements(root, directory):
    """Pairs for the widget collector, found in the texts the root currently shows.

    Snapshot keys contain digests of their branch, so every volatile part (the
    temporary folder, elided paths, file sizes, dates) is replaced before collecting.
    """
    from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt
    from PySide6.QtWidgets import QAbstractButton, QAbstractItemView, QComboBox, QLabel, QLineEdit, QPlainTextEdit, QTextEdit
    from .ui.kit import PathLabel

    pairs = {directory: "[path]"}
    values = []
    if os.name == "nt":
        # Every file and folder of the temporary tree, also where only an item view shows it.
        for parent, folders, names in os.walk(directory):
            for name in (*folders, *names):
                path = os.path.join(parent, name)
                pairs[path] = _clean(path, directory)
                pairs[path + "\\"] = _clean(path, directory) + "/"
    for widget in (root, *root.findChildren(QWidget)):
        values += [widget.windowTitle(), widget.toolTip(), widget.accessibleName()]
        if os.name == "nt":
            # Base-class calls: some widgets of the window use these names for their own attributes.
            values += [text for action in QWidget.actions(widget) for text in (action.text(), action.toolTip())]
            model = (QAbstractItemView.model(widget) if isinstance(widget, QAbstractItemView)
                     else QComboBox.model(widget) if isinstance(widget, QComboBox) else None)
            top = QModelIndex()
            # List models hide columnCount; they have one column.
            try:
                columns = 0 if model is None else 1 if isinstance(model, QAbstractListModel) else model.columnCount(top)
            except TypeError:
                columns = 1
            if model is not None and model.rowCount(top) * columns <= 2000:
                values += [str(model.index(row, column).data(role) or "")
                           for row in range(model.rowCount(top)) for column in range(columns)
                           for role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole)]
        if isinstance(widget, PathLabel) and widget.full_path:
            # Elision depends on the temporary folder and the label width.
            pairs[widget.text()] = _clean(widget.full_path, directory)
        if isinstance(widget, (QLabel, QAbstractButton)):
            values.append(widget.text())
        elif isinstance(widget, (QPlainTextEdit, QTextEdit)):
            values.append(widget.toPlainText())
        elif isinstance(widget, QLineEdit):
            values.append(widget.text())
    for value in values:
        for pattern in (_SIZE, _DATE):
            for match in pattern.finditer(value):
                pairs[match[0]] = _clean(match[0], directory)
        if os.name == "nt":
            for match in re.finditer(re.escape(directory) + r"(?:\\[^\\\s:*?\"<>|→·]+)*\\?", value):
                pairs[match[0]] = _clean(match[0], directory)
    pairs.pop("", None)
    return tuple(sorted(pairs.items(), key=lambda pair: -len(pair[0])))


def _cells(root, texts, directory):
    """Table cells and their tooltips are visible text the widget collector leaves out."""
    from pathlib import PurePath

    for view in root.findChildren(QTableView):
        if not view.isVisibleTo(root) or view.model() is None:
            continue
        model = view.model()
        name = _segment(view.objectName() or type(view).__name__)
        for row in range(model.rowCount()):
            if view.isRowHidden(row):
                continue
            item = model.index(row, 0).data(Qt.ItemDataRole.UserRole)
            identity = getattr(item, "path", None) or model.index(row, 0).data() or row
            identity = PurePath(str(identity)).name or identity
            for column in range(model.columnCount()):
                if view.isColumnHidden(column):
                    continue
                index = model.index(row, column)
                for role, suffix in ((Qt.ItemDataRole.DisplayRole, ""), (Qt.ItemDataRole.ToolTipRole, ".tooltip")):
                    value = index.data(role)
                    if isinstance(value, (str, int)) and str(value).strip():
                        texts[f"{name}.cell[{_segment(identity)}][{column}]{suffix}"] = _clean(value, directory)


class _Recorder:
    """Collect message boxes instead of showing them."""

    def __init__(self):
        self.calls = []

    def question(self, parent, title, text, *args, **kwargs):
        from .ui.message_dialog import MessageBox

        self.calls.append((title, text))
        return MessageBox.StandardButton.No

    def information(self, parent, title, text, *args, **kwargs):
        from .ui.message_dialog import MessageBox

        self.calls.append((title, text))
        return MessageBox.StandardButton.Ok

    def take(self):
        calls, self.calls = self.calls, []
        return calls


class _FileDialogs:
    """Answer file dialogs with synthetic paths and record their captions and filters."""

    def __init__(self):
        self.calls = []
        self.directory = ""
        self.file = ""

    def getExistingDirectory(self, parent=None, caption="", directory="", *args):
        self.calls.append(("directory", caption, ""))
        return self.directory

    def getOpenFileName(self, parent=None, caption="", directory="", filter="", *args):
        self.calls.append(("open", caption, filter))
        return self.file, ""

    def getSaveFileName(self, parent=None, caption="", directory="", filter="", *args):
        self.calls.append(("save", caption, filter, directory))
        return self.file, ""

    def take(self):
        calls, self.calls = self.calls, []
        return calls


class _Updates(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.states = {}
        self.abbyy_tasks = ()
        self.requests = []

    def check(self, *args, **kwargs):
        self.requests.append(("check", args))

    def __getattr__(self, name):
        if name in {"language_selected", "manage_languages"}:
            return lambda *args, **kwargs: self.requests.append((name, args))
        raise AttributeError(name)


class _Host(QWidget):
    """Stands in for the main window: configuration, tool states, no polling."""

    def __init__(self, config):
        super().__init__()
        self.config = config
        self.tool_updates = _Updates()
        self.test_run_active = True


def _pdf(path, pages=1, *, encrypted=False):
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    if encrypted:
        writer.encrypt("synthetic-test-password")
    with open(path, "wb") as output:
        writer.write(output)
    return path


def _files(folder):
    """Synthetic PDFs: analysed for real where the analyser supplies the reason."""
    from .pdf_audit.analyzer import PdfResult, analyze

    folder.mkdir()
    scan = _pdf(folder / "scan-a.pdf", 3)
    _pdf(folder / "text.pdf")
    _pdf(folder / "partial.pdf", 2)
    _pdf(folder / "password.pdf", encrypted=True)
    (folder / "broken.pdf").write_bytes(b"synthetic, not a PDF")
    path = str
    rows = [
        replace(analyze(scan), status="none", no_text=(1, 2, 3), image_pages=(1, 2, 3), signed=True,
                protection="signature", attachments=True),
        PdfResult(path(folder / "text.pdf"), "text", pages=1),
        PdfResult(path(folder / "partial.pdf"), "partial", pages=2, no_text=(2,), sparse=(1,), image_pages=(2,),
                  form_pages=(1,), restricted=True, protection="permissions"),
        PdfResult(path(folder / "unreadable.pdf"), "unreadable", pages=4, unreadable=(1, 2), scant_scan=(3,),
                  graphics=(4,), large_pages=(4,), writable=False),
        PdfResult(path(folder / "mismatch.pdf"), "mismatch", pages=2, mismatch=(1,), image_text=(2,),
                  encrypted=True, protection="encrypted", compared=True),
        analyze(folder / "password.pdf"),
        analyze(folder / "broken.pdf"),
        PdfResult(path(folder / "form.pdf"), "text", pages=1, unsupported="xfa"),
        PdfResult(path(folder / "folder.pdf"), "text", pages=1, unsupported="collection"),
        PdfResult(path(folder / "certificate.pdf"), "uncheckable", protection="certificate", encrypted=True),
    ]
    rows.append(_compared(folder))
    return rows


def _compared(folder):
    """A suspicious PDF whose image comparison cannot run without Tesseract."""
    from .config.settings import Config
    from .ocr import discovery
    from .pdf_audit.analyzer import PdfResult
    from .pdf_audit.comparison import compare_results

    rows = [PdfResult(str(folder / "suspicious.pdf"), "partial", pages=2, sparse=(2,), suspicious_page=2)]
    with _swap(discovery, "find_tool", lambda *args, **kwargs: None):
        compare_results(rows, Config(), _Never(), lambda index, row: None, lambda count, total: None)
    return rows[0]


class _Never:
    def is_set(self):
        return False

    def wait(self, timeout=None):
        return False


def _analyzer_reasons(folder):
    """Reasons the analyser and the scan give for files they cannot check."""
    from . import diagnostics
    from .pdf_audit import analyzer, engine

    reasons = {}
    target = folder / "messages"
    target.mkdir(exist_ok=True)
    big = _pdf(target / "large.pdf")
    with _swap(analyzer, "MAX_BYTES", 1):
        reasons["too_large"] = analyzer.analyze(big).reason
    reasons["invalid"] = analyzer.analyze(folder / "broken.pdf").reason
    reasons["password"] = analyzer.analyze(folder / "password.pdf").reason
    with _swap(analyzer, "MAX_PAGES", 0):
        reasons["pages"] = analyzer.analyze(big).reason

    class Reader:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("synthetic")

    import pypdf
    with _swap(pypdf, "PdfReader", Reader), _swap(diagnostics, "failure", lambda *args, **kwargs: None):
        reasons["damaged"] = analyzer.analyze(big).reason
    reasons["missing"] = _scan_reason(target, engine)
    # The results keep reason keys; the windows show them through reason_text.
    from .pdf_audit.labels import reason_text
    return {name: reason_text(key) for name, key in reasons.items()}


def _scan_reason(folder, engine):
    reasons = []
    path = folder / "vanished.pdf"
    _pdf(path)

    def analyzer(source, cancelled):
        path.unlink()
        raise FileNotFoundError(source)

    audit = engine.PdfAudit(folder / "scan.sqlite", analyzer=analyzer)
    audit.scan([str(folder)], _Never(), lambda count, total, result: result and reasons.append(result.reason))
    return reasons[0] if reasons else ""


class _IdleThread:
    """Mixin: a worker that is created and connected but never started."""

    def start(self, *args):
        self.started_idle = True


def _idle(cls):
    return type("Idle" + cls.__name__, (_IdleThread, cls), {})


class _InlineThread:
    """Mixin: run the worker in the GUI thread and report the end like Qt does."""

    def start(self, *args):
        self.run()
        self.finished.emit()


def _inline(cls):
    return type("Inline" + cls.__name__, (_InlineThread, cls), {})


def _ended(worker):
    # Workers send message objects; the windows show them through message_text.
    from .ui.pdf_audit_messages import message_text

    messages = []
    worker.ended.connect(lambda message: messages.append(message_text(message)))
    if hasattr(worker, "stage"):
        worker.stage.connect(lambda message: messages.append("stage: " + message_text(message)))
    worker.run()
    return messages


def _scan_messages(folder, cache):
    """Every text the scan worker reports, from real runs with replaced dependencies."""
    from .errors import UserCancelled
    from .pdf_audit import comparison, engine
    from .pdf_audit.analyzer import ALGORITHM, PdfResult
    from .pdf_audit.labels import csv_report
    from .pdf_audit.cache import AuditCache
    from .ui.pdf_audit_workers import AuditThread, FileAuditThread
    from .config.settings import Config

    messages = {}
    root = str(folder)

    def thread(**options):
        return AuditThread(cache, [root], False, None, **options)

    messages["scan.load_empty"] = _ended(thread(load=True))

    rows = [PdfResult(root + "/a.pdf", "text", pages=1), PdfResult(root + "/b.pdf", "none", pages=1, cached=True)]
    store = AuditCache(cache)
    try:
        store.save_scan(rows, [root], complete=True, total=2)
    finally:
        store.close()
    messages["scan.load_complete"] = _ended(thread(load=True))
    store = AuditCache(cache)
    try:
        store.save_scan(rows[:1], [root], complete=False, total=2)
    finally:
        store.close()
    original = AuditCache.load_scan

    def older(self):
        value = original(self)
        return dict(value, algorithm=ALGORITHM - 1) if value else value

    with _swap(AuditCache, "load_scan", older):
        messages["scan.load_incomplete_outdated"] = _ended(thread(load=True))

    def scan(self, roots, cancelled, progress, *, allow_smb=False):
        progress(0, len(rows), None)
        for index, row in enumerate(rows, 1):
            progress(index, len(rows), row)

    with _swap(engine.PdfAudit, "scan", scan):
        messages["scan.done"] = _ended(thread())

    def compare(results, config, cancelled, changed, progress, **options):
        progress(1, 2)

    with _swap(engine.PdfAudit, "scan", scan), _swap(comparison, "compare_results", compare):
        messages["scan.compare"] = _ended(thread(config=Config()))

    def cancelled_scan(self, roots, cancelled, progress, *, allow_smb=False):
        progress(1, 3, rows[0])
        raise UserCancelled()

    with _swap(engine.PdfAudit, "scan", cancelled_scan):
        messages["scan.cancelled"] = _ended(thread())
    with _swap(engine.PdfAudit, "scan", cancelled_scan), _swap(AuditCache, "save_scan", _raise(OSError("synthetic"))), \
            _quiet_failures():
        messages["scan.cancelled_unsaved"] = _ended(thread())

    many = folder / "many"
    many.mkdir()
    _pdf(many / "one.pdf")
    with _swap(engine, "MAX_FILES", 0):
        messages["scan.too_many"] = _ended(AuditThread(cache, [str(many)], False, None))
    with _swap(engine.PdfAudit, "scan", _raise(RuntimeError("synthetic"))), _quiet_failures():
        messages["scan.failed"] = _ended(thread())
    messages["scan.cleared"] = _ended(thread(clear=True))
    messages["scan.exported"] = _ended(AuditThread(cache, [], False, None,
                                                   export=(str(folder / "export.csv"), *csv_report(rows))))

    missing = folder / "missing.pdf"
    worker = FileAuditThread(cache, [str(missing)], (), None)
    reasons = []
    from .pdf_audit.labels import reason_text
    worker.progress.connect(lambda count, total, result: reasons.append(reason_text(result.reason)))
    messages["selection.done"] = _ended(worker) + reasons
    worker = FileAuditThread(cache, [str(missing)], (), None)
    worker.cancelled.set()
    messages["selection.cancelled"] = _ended(worker)
    with _swap(AuditCache, "__init__", _raise(RuntimeError("synthetic"))), _quiet_failures():
        messages["selection.failed"] = _ended(FileAuditThread(cache, [str(missing)], (), None))
    return {key: " | ".join(value) for key, value in messages.items()}


def _ocr_messages(folder):
    """Texts of the OCR worker of the PDF check (pdf_audit_workers.OcrThread)."""
    from .config.settings import Config
    from .ocr import discovery, engines
    from .ocr.engine import OcrResult
    from .pdf_audit import engine
    from .pdf_audit.analyzer import PdfResult
    from .ui.pdf_audit_workers import OcrThread

    messages = {}
    source = folder / "ocr-source.pdf"
    _pdf(source)
    path = str(source)

    def run(worker, key):
        results = []
        from .ui.pdf_audit_run_results import ocr_message
        worker.progress.connect(lambda count, total, result: result and results.append(ocr_message(result)))
        messages[key] = " | ".join(_ended(worker) + results)

    def searchable(path, cancelled, **options):
        return PdfResult(str(path), "text", pages=1)

    with _swap(engine, "isolated_analysis", searchable):
        run(OcrThread(Config(), [path], False, None, mode="auto"), "ocr.searchable")
    run(OcrThread(Config(), [path], False, None, options={path: {"skip_reason": "protected"}}), "ocr.skipped")

    class Queue:
        def published_output(self, value):
            return value + ".ocr.pdf"

        def finish(self, *args):
            pass

    run(OcrThread(Config(), [path], False, None, queue=Queue()), "ocr.published")

    def tools(ready, engine_key="tesseract"):
        return SimpleNamespace(ready=ready, message="[tools]", engine=engine_key, languages=("deu", "eng"))

    with _swap(discovery, "probe", lambda *args, **kwargs: tools(False)):
        run(OcrThread(Config(), [path], False, None), "ocr.not_ready")
    with _swap(discovery, "probe", lambda *args, **kwargs: tools(True)):
        run(OcrThread(Config(), [], False, None), "ocr.probe_only")
    worker = OcrThread(Config(), [path], False, None)
    worker.cancelled.set()
    run(worker, "ocr.cancelled")
    with _swap(discovery, "probe", _raise(RuntimeError("synthetic"))), _quiet_failures():
        run(OcrThread(Config(), [path], False, None), "ocr.failed")

    class Engine:
        def __init__(self, result):
            self.result = result

        def process(self, *args, **kwargs):
            kwargs["progress"]("[detail]")
            return self.result

    failed = OcrResult(path, message="[paddle]", engine_failed=True)
    fixed = OcrResult(path, path + ".ocr.pdf", "created", "[tesseract]")
    fallback = {"paddleocr": Engine(failed), "tesseract": Engine(fixed)}
    with _swap(discovery, "probe", lambda *args, **kwargs: tools(True, "paddleocr")), \
            _swap(discovery, "probe_tesseract", lambda *args, **kwargs: tools(True)), \
            _swap(engines, "ENGINES", fallback):
        run(OcrThread(Config(ocr_fallback=True), [path], False, None), "ocr.fallback")
    with _swap(discovery, "probe", lambda *args, **kwargs: tools(True, "paddleocr")), \
            _swap(discovery, "probe_tesseract", lambda *args, **kwargs: tools(False)), \
            _swap(engines, "ENGINES", fallback):
        run(OcrThread(Config(ocr_fallback=True), [path], False, None), "ocr.fallback_missing")
    return messages


def _other_worker_messages(folder):
    from .errors import UserCancelled
    from .ocr import replacement
    from .ui.pdf_audit_exchange import ExchangeThread
    from .ui.pdf_audit_preview import PageTrial
    from .config.settings import Config

    messages = {}
    from .ui.pdf_audit_workers import RestoreThread

    with _swap(replacement, "restore_backup", lambda *args, **kwargs: (str(folder / "scan-a.pdf.bak"), "")):
        messages["restore.done"] = _ended(RestoreThread("[journal]"))
    with _swap(replacement, "restore_backup", _raise(UserCancelled())):
        messages["restore.cancelled"] = _ended(RestoreThread("[journal]"))
    with _swap(replacement, "restore_backup", _raise(RuntimeError("synthetic"))), _quiet_failures():
        messages["restore.failed"] = _ended(RestoreThread("[journal]"))

    store = folder / "exchange.sqlite"
    messages["exchange.cancelled"] = _ended(ExchangeThread(store, _raise(UserCancelled()), "", None))
    with _quiet_failures():
        messages["exchange.failed"] = _ended(ExchangeThread(store, _raise(RuntimeError("synthetic")), "", None))

    page = _pdf(folder / "trial.pdf")
    messages["trial.missing_page"] = _ended(PageTrial(Config(), str(page), 9, None))
    with _quiet_failures():
        messages["trial.failed"] = _ended(PageTrial(Config(), str(folder / "absent.pdf"), 0, None))
    worker = PageTrial(Config(), str(page), 0, None)
    worker.cancelled.set()
    messages["trial.cancelled"] = _ended(worker)
    return {key: " | ".join(value) for key, value in messages.items()}


def _label_messages(rows):
    """Labels the PDF check derives from stored keys: protection, hints, OCR results."""
    from .ocr.engine import OcrResult
    from .pdf_audit.analyzer import PdfResult
    from .pdf_audit.keys import PROTECTIONS
    from .pdf_audit.special import hint_labels
    from .ui.pdf_audit_dialog import protection_label
    from .ui.pdf_audit_run_results import placement_label, result_label

    messages = {}
    for key in PROTECTIONS:
        messages[f"protection[{key}]"] = protection_label(PdfResult("/synthetic/a.pdf", "text", protection=key))
    messages["protection[combined]"] = protection_label(
        PdfResult("/synthetic/a.pdf", "text", restricted=True, encrypted=True, writable=False))
    for row in rows:
        name = Path(row.path).name
        if hint_labels(row):
            messages[f"hints[{name}]"] = " | ".join(hint_labels(row))
            messages[f"hints[{name}].full"] = " | ".join(hint_labels(row, full=True))
    for key, result in _ocr_results().items():
        messages[f"ocr_result[{key}]"] = result_label(result)
        messages[f"ocr_placement[{key}]"] = placement_label(result)
    legacy = OcrResult("/synthetic/a.pdf", status="skipped", message="Übersprungen: bereits durchsuchbar (alt)")
    messages["ocr_result[legacy_searchable]"] = result_label(legacy)
    return messages


def _ocr_results():
    from .ocr.engine import OcrResult

    return {
        "created": OcrResult("/synthetic/scan-a.pdf", "/synthetic/scan-a_OCR.pdf", "created", "[message]",
                             processed_pages=(1, 2, 3), overlay_pages=(1,), engine="tesseract",
                             weak_pages=(3,), reduced_pages=(2,), placement="adjacent"),
        "replaced": OcrResult("/synthetic/partial.pdf", "/synthetic/partial.pdf", "replaced", "[message]",
                              processed_pages=(1, 2), rebuilt_pages=(1,), flattened_pages=(2,),
                              repaired_pages=(2,), overlay_pages=(1,), engine="paddleocr",
                              skipped_unreadable=True, backup="/synthetic/partial.pdf.bak"),
        "repaired": OcrResult("/synthetic/unreadable.pdf", "/synthetic/OCR/unreadable.pdf", "created", "[message]",
                              processed_pages=(1,), repaired_pages=(1,), placement="subfolder"),
        "folder": OcrResult("/synthetic/text.pdf", "/synthetic/out/text.pdf", "created", "[message]",
                            processed_pages=(1,), placement="folder"),
        "error": OcrResult("/synthetic/mismatch.pdf", status="error", message="[error]"),
        "searchable": OcrResult("/synthetic/text.pdf", status="skipped", message="[skipped]", reason="searchable"),
        "certificate": OcrResult("/synthetic/certificate.pdf", status="skipped", message="[skipped]",
                                 reason="certificate"),
        "plain": OcrResult("/synthetic/form.pdf", "/synthetic/form_OCR.pdf", "created", "[message]"),
    }


def _menu_capture(capture, name):
    """A QMenu whose exec() records the menu instead of blocking."""
    class Menu(QMenu):
        def exec(self, *args):
            capture(name, self)
            return None
    return Menu


def _dialog_states(capture, directory, own, recorder, files):
    from .config.settings import Config
    from .ocr.engine import OcrResult
    from .ocr.exchange import ExchangeStore, OcrExchangeTexts, ReturnRow
    from .ocr.abbyy_tasks import TaskFile
    from .ui import pdf_audit_dialog, pdf_audit_exchange, pdf_audit_filters, pdf_audit_scan
    from .ui.pdf_audit_dialog import PdfAuditDialog
    from .ui.pdf_audit_workers import AuditThread

    folder = Path(directory)
    data = folder / "synthetic"
    rows = _files(data)
    messages = {}
    config = Config(ocr_languages="deu+eng", external_ocr_directory=str(folder / "handoff"))
    host = _Host(config)
    settings = QSettings(str(folder / "layout.ini"), QSettings.Format.IniFormat)
    dialog = PdfAuditDialog(folder / "pdf.sqlite", settings, host, config=config)
    stack = ExitStack()
    for module in (pdf_audit_dialog, pdf_audit_scan, pdf_audit_exchange):
        stack.enter_context(_swap(module, "QFileDialog", files))
    stack.enter_context(_owned(own, dialog))
    with stack:
        try:
            dialog.setFont(QFont("Sans Serif", 10))
            dialog.resize(*SIZE)
            dialog.show()
            _wait_for(lambda: dialog.settled and dialog.isEnabled(), "empty")
            capture("empty", dialog)

            files.directory = str(data)
            dialog.choose_root()
            capture("folders", dialog)

            with _swap(pdf_audit_scan, "AuditThread", _idle(AuditThread)):
                dialog.begin()
                worker = dialog.worker
                capture("scan_started", dialog)
                dialog.auditScan.receive(0, len(rows), None)
                dialog.auditScan.receive(1, len(rows), rows[0])
                capture("scan_running", dialog)
                dialog.pause()
                capture("scan_cancelling", dialog)
                worker.ended.emit("[cancelled]")
                worker.finished.emit()
                capture("scan_cancelled", dialog)

                dialog.begin()
                worker = dialog.worker
                for count, row in enumerate(rows, 1):
                    dialog.auditScan.receive(count, len(rows), row)
                worker.ended.emit("[done]")
                worker.finished.emit()
            _wait_for(lambda: dialog.worker is None, "results")
            capture("results", dialog)

            dialog.filters.choose("status", "all")
            _select(dialog, rows[3].path)
            capture("results_all", dialog)
            with _swap(pdf_audit_filters, "QMenu", _menu_capture(capture, "filter_menu")):
                dialog.filters.menu()
            with _swap(pdf_audit_filters, "QMenu", _menu_capture(capture, "filter_menu_status")):
                dialog.filters.menu("status")
            menu = dialog.result_context_menu()
            try:
                capture("result_context_menu", menu)
            finally:
                menu.deleteLater()
            menu = dialog.column_menu()
            try:
                capture("column_menu", menu)
            finally:
                menu.deleteLater()

            for key, value in (("marked", "unmarked"), ("protection", "protected"), ("hints", "with"),
                               ("folder", str(data))):
                dialog.filters.choose(key, value)
            capture("results_filtered", dialog)
            dialog.filters.choose("protection", "unprotected")
            dialog.filters.choose("hints", "without")
            dialog.filters.choose("marked", "marked")
            dialog.filters.search.setText("synthetic-absent")
            capture("no_results", dialog)
            dialog.filters.search.clear()
            for key, value in (("marked", "all"), ("protection", "all"), ("hints", "all"), ("folder", "")):
                dialog.filters.choose(key, value)
            for status in ("needs_text", "attention", "error", "text", "partial", "none", "unreadable", "mismatch",
                           "uncheckable"):
                dialog.filters.choose("status", status)
                messages[f"filter_chips[{status}]"] = " | ".join(chip.item.text for chip in dialog.filters.chips)
            dialog.filters.choose("status", "all")

            decision = dialog.auditScan.thorough_decision()
            with _owned(own, decision):
                try:
                    decision.show()
                    capture("thorough_decision", decision)
                finally:
                    decision.close()
            decision.deleteLater()
            dialog.model.rows[1] = replace(dialog.model.rows[1], text_page=1)
            decision = dialog.auditScan.thorough_decision()
            messages["thorough_decision.known"] = _decision_text(decision)
            decision.deleteLater()

            dialog.model.change_marks([rows[0].path, rows[2].path], True)
            _select(dialog, rows[0].path)
            # The text-layer notice follows the page count once the viewer has read the PDF.
            _wait_for(lambda: dialog.page_preview.pages.count() == 3
                      and dialog.page_preview.preview.notice.text(), "preview")
            dialog.page_preview.pages.selectRow(1)
            capture("preview", dialog.page_preview)
            dialog.open_section(2)
            capture("ocr_internal", dialog)

            dialog.ocr_route.setCurrentIndex(1)
            wait_ms(0)
            capture("exchange", dialog)
            files.directory = str(folder / "handoff")
            dialog.exchange.choose(dialog.exchange.folder, dialog.exchange.folder_titles[0].text())
            dialog.exchange.patterns.setText("*_synthetic.pdf")
            capture("exchange_changed", dialog.exchange)
            dialog.exchange.reset_recognition()

            job = {"count": 2, "id": "synthetic-job"}
            with _swap(pdf_audit_exchange, "ExchangeThread", _inline(pdf_audit_exchange.ExchangeThread)), \
                    _swap(ExchangeStore, "export", lambda self, *args, **kwargs: job):
                dialog.exchange.export()
            capture("exchange_exported", dialog.exchange)
            messages["exchange.exported_status"] = dialog.status.text()

            done = OcrExchangeTexts.tr("Done, checked. Original unchanged.")
            waiting = OcrExchangeTexts.tr("Waiting for a changed PDF with a text layer.")
            problem = OcrExchangeTexts.tr("Original changed since the export.")
            exported = "2026-01-02T03:04:00+00:00"
            return_rows = (
                ReturnRow("scan-a.pdf", "ready", done, rows[0].path, str(data / "scan-a_OCR.pdf"), job="j",
                          exported_at=exported),
                ReturnRow("partial.pdf", "waiting", waiting, rows[2].path, job="j", exported_at=exported),
                ReturnRow("text.pdf", "processing", waiting, rows[1].path, job="j", exported_at="synthetic"),
                ReturnRow("unreadable.pdf", "unchanged", waiting, rows[3].path, job="j", exported_at=exported),
                ReturnRow("mismatch.pdf", "conflict", problem, rows[4].path, job="j", exported_at=exported),
                ReturnRow("form.pdf", "error", problem, rows[7].path, job="j", exported_at=exported),
                ReturnRow("folder.pdf", "found", waiting, rows[8].path, job="j", exported_at=exported),
                ReturnRow("certificate.pdf", "imported", str(data / "certificate_OCR.pdf"), rows[9].path,
                          str(data / "certificate_OCR.pdf"), job="j", exported_at=exported),
            )
            dialog.exchange.auto_file.setChecked(False)
            dialog.exchange.show_rows(return_rows)
            capture("exchange_rows", dialog.exchange)

            def imported(self, identifier, event, *, on_result, **options):
                on_result(OcrResult(rows[0].path, str(data / "scan-a_OCR.pdf"), "created", done,
                                    processed_pages=(1, 2, 3), engine="tesseract", mode="external"))
                on_result(OcrResult(rows[2].path, message=problem, mode="external"))

            with _swap(pdf_audit_exchange, "ExchangeThread", _inline(pdf_audit_exchange.ExchangeThread)), \
                    _swap(ExchangeStore, "import_results", imported):
                dialog.exchange.import_results()
            capture("exchange_imported", dialog)
            messages["exchange.imported_status"] = dialog.status.text()

            dialog.run_results.tabs.setCurrentIndex(0)
            dialog.exchange.exported_paths.clear()
            dialog.open_section(2)
            with _swap(pdf_audit_exchange, "ExchangeThread", _inline(pdf_audit_exchange.ExchangeThread)), \
                    _swap(ExchangeStore, "export", _raise(RuntimeError("synthetic"))), _quiet_failures():
                dialog.exchange.export()
            capture("exchange_export_error", dialog.exchange)
            messages["exchange.export_error_status"] = dialog.status.text()

            task = TaskFile(folder / "synthetic-task.xml", "Synthetic task", valid=True,
                            incoming=str(folder / "abbyy-in"), outgoing=str(folder / "abbyy-out"), mrc=True, jpeg=60)
            other = replace(task, name="Second task", problems=("[problem]",), mrc=False, jpeg=40)
            # The state of the program is set here, never read from this computer.
            dialog.exchange.check_program = lambda: None
            host.tool_updates.abbyy_tasks = (task, other)
            dialog.exchange.refresh_tasks()
            dialog.exchange.method.setCurrentIndex(dialog.exchange.method.findData("Synthetic task"))
            dialog.exchange.placement.buttons["replace"].setChecked(True)
            capture("exchange_abbyy", dialog.exchange)
            for name, state in (("closed", False), ("running", True)):
                dialog.exchange.program_running = state
                dialog.exchange.show_program()
                messages[f"exchange.program_{name}"] = dialog.exchange.watch_state.text()
            dialog.exchange.program_running = None
            dialog.exchange.show_program()
            dialog.exchange.toggle_task()
            dialog.exchange.method.setCurrentIndex(dialog.exchange.method.findData("Second task"))
            capture("exchange_abbyy_problem", dialog.exchange)
            dialog.exchange.toggle_task()
            dialog.exchange.placement.buttons["adjacent"].setChecked(True)
            with _swap(pdf_audit_exchange, "ExchangeThread", _inline(pdf_audit_exchange.ExchangeThread)), \
                    _swap(ExchangeStore, "export", lambda self, *args, **kwargs: job):
                dialog.exchange.method.setCurrentIndex(dialog.exchange.method.findData("Synthetic task"))
                dialog.model.rows[2] = replace(dialog.model.rows[2], unreadable=(1,))
                dialog.exchange.export()
            messages["exchange.abbyy_export_status"] = dialog.status.text()
            dialog.exchange.method.setCurrentIndex(dialog.exchange.method.findData("other"))
            dialog.ocr_route.setCurrentIndex(0)

            dialog.run_results.begin()
            for result in _ocr_results().values():
                dialog.run_results.collect(result)
            dialog.run_results.finish()
            capture("ocr_results", dialog)
            dialog.run_results.toggle_original()
            messages["ocr_results.original_button"] = dialog.run_results.original.text()
            dialog.run_results.tabs.setCurrentIndex(0)

            dialog.clear_cache()
            dialog.model.ocr_results[rows[0].path] = OcrResult(rows[0].path, status="replaced", journal="")
            _select(dialog, rows[0].path)
            files.file = str(data / ".sds-ocr-synthetic.json")
            dialog.restore_original()
            files.file = str(folder / "export.csv")
            with _swap(pdf_audit_scan, "AuditThread", _idle(AuditThread)):
                dialog.export()
                messages["export.status"] = dialog.status.text()
                dialog.worker.finished.emit()
            files.directory = ""
            dialog.exchange.choose(dialog.exchange.result_folder, dialog.exchange.folder_titles[1].text())
            for number, call in enumerate(files.take(), 1):
                messages[f"file_dialog.{number}"] = " | ".join(call[1:])
            for number, (title, text) in enumerate(recorder.take(), 1):
                messages[f"message.{number}.title"] = title
                messages[f"message.{number}.text"] = text

            dialog.roots.clear()
            dialog.begin()
            messages["begin.without_folder"] = dialog.status.text()
            dialog.auditScan.begin_thorough()
            messages["thorough.without_folder"] = dialog.status.text()

            dialog.auditScan.load_last_scan()
            messages["load.status"] = dialog.status.text()
            _wait_for(lambda: dialog.worker is None, "load")
            messages["load.ended"] = dialog.status.text()
            dialog.model.clear()
            with _swap(pdf_audit_scan, "FileAuditThread", _idle(pdf_audit_scan.FileAuditThread)):
                dialog.auditScan.accept_files([rows[0].path, rows[1].path], skipped=2)
                worker = dialog.worker
                messages["accept.status"] = dialog.status.text()
                messages["accept.busy"] = (dialog.auditScan.accept_files([rows[0].path]), dialog.status.text())[1]
                worker.finished.emit()
            messages["accept.finished"] = dialog.status.text()
        finally:
            dialog.closing = False
            dialog.exchange.stop_polling()
            dialog.page_preview.close_preview()
            dialog.done(0)
            dialog.deleteLater()
            host.deleteLater()
            wait_ms(0)
    return messages, _analyzer_reasons(data), rows


def _select(dialog, path):
    for row in range(dialog.proxy.rowCount()):
        if dialog.proxy.index(row, 0).data(Qt.ItemDataRole.UserRole).path == path:
            dialog.table.selectRow(row)
            return
    raise AssertionError(f"Row not shown: {Path(path).name}")


def _decision_text(dialog):
    from PySide6.QtWidgets import QLabel

    return " | ".join(label.text() for label in dialog.findChildren(QLabel) if label.text())


# The frame keeps saved layout values, installed programs and the network out of the snapshot.
@isolated()
def pdf_audit_texts(*, inspect=None, own=None):
    """Exercise the PDF check windows and messages with synthetic values and isolated settings.

    ``own`` registers each shown window with a test-run runner, see ``_owned``.
    """
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    states = {}
    recorder = _Recorder()
    files = _FileDialogs()
    from .ui.pdf_audit_dialog import PdfAuditDialog
    from .ui.message_dialog import MessageBox

    with TemporaryDirectory() as directory, ExitStack() as stack:
        stack.enter_context(_swap(MessageBox, "question", recorder.question))
        stack.enter_context(_swap(MessageBox, "information", recorder.information))
        # The storage state of the temporary files depends on the platform (Linux: NAS only,
        # Windows: unknown); the snapshot shows the same state everywhere.
        from . import storage_status
        stack.enter_context(_swap(storage_status, "storage_status", lambda path, hit=None: storage_status.NAS_ONLY))

        def capture(name, root):
            # Open jobs are read on a worker; the texts are complete once they are shown.
            app.processEvents()
            exchange = next((window.exchange for window in app.topLevelWidgets() if isinstance(window, PdfAuditDialog)
                             and window.isVisible()), None)
            if exchange is not None and exchange.reading:
                _wait_for(lambda: not exchange.reading, name)
            app.processEvents()
            wait_ms(0)
            if inspect is not None:
                inspect(name, root)
            texts = widget_texts(root, replacements=_replacements(root, directory))
            _cells(root, texts, directory)
            texts = {key: _clean(value, directory) for key, value in texts.items()}
            if not texts:
                raise AssertionError(f"No visible text captured: {name}")
            states[name] = texts

        windows, reasons, rows = _dialog_states(capture, directory, own, recorder, files)
        folder = Path(directory)
        states["messages_windows"] = windows
        states["messages_reasons"] = reasons
        states["messages_labels"] = _label_messages(rows)
        (folder / "scan").mkdir()
        states["messages_scan"] = _scan_messages(folder / "scan", folder / "scan.sqlite")
        states["messages_ocr"] = _ocr_messages(folder)
        states["messages_workers"] = _other_worker_messages(folder)
        for name in [name for name in states if name.startswith("messages_")]:
            states[name] = {key: _clean(value, directory) for key, value in states[name].items() if value}
        app.processEvents()
    return states


# Paths, names and values of the synthetic fixtures. Everything else must come
# from the catalogue: in the pseudo-language it is enclosed in brackets.
# Values of the invented test data and the PDF metadata of the preview, not interface texts.
_SAMPLE_VALUES = {"synthetic", "PDF", "pypdf"}
_FIXTURE_TEXT = re.compile(
    r"(?:\[[a-z ]+\]|\[path\][\w./ -]*|/synthetic/[\w./-]*|\s*[\w.-]*\.(?:pdf|csv|json|bak|xml)|stage:|"
    r"Tesseract|PaddleOCR|OCRmyPDF|ABBYY(?: FineReader)?|_?OCR\b|PDF/A|"
    r"Synthetic task|Second task|synthetic-absent|\*_synthetic\.pdf|(?<![\w-])synthetic(?![\w-])|(?<!\w)(?:deu|eng)(?!\w)|\{name\}[^;]*;?|"
    r"[\d\s/%,.:·—–×()\[\]+-]+|\d+ (?:s|min|h)|→|➔)"
)
_BRACKETED = re.compile(r"\[[^\[\]]*\]")
# Replacements of the snapshot ([path]/…, [date], [size]); removed before the pseudo brackets.
_PLACEHOLDER = re.compile(r"\[path\][\w./ -]*|\[[a-z ]+\]")


def pseudo_defects(states):
    missing = {}
    for state, texts in states.items():
        for key, text in texts.items():
            if text in _SAMPLE_VALUES:
                continue
            remaining = _PLACEHOLDER.sub("", text)
            while _BRACKETED.search(remaining):
                remaining = _BRACKETED.sub("", remaining)
            remaining = _FIXTURE_TEXT.sub("", remaining)
            if remaining.strip(" :.;,·|=+−\n"):
                missing[f"{state}/{key}"] = text
    return missing


def _settle(root, rounds=20):
    """Wait until a text change has finished resizing the window (scroll areas follow one event later)."""
    from PySide6.QtWidgets import QWidget

    def sizes():
        return tuple((widget.width(), widget.height()) for widget in (root, *root.findChildren(QWidget)))

    before = None
    for _ in range(rounds):
        wait_ms(25)
        current = sizes()
        if current == before:
            return
        before = current


def measured_pdf_audit(*, own=None):
    from .test_run_44_43_a import measure_dialog

    clipped = []
    geometry = {}
    outside = []
    scroll_content = 0

    def inspect(state, root):
        nonlocal scroll_content
        _settle(root)
        result = measure_dialog(root, include_geometry=True)
        geometry.update((f"{state}/{key}", value) for key, value in result["text_geometry"].items())
        clipped.extend(f"{state}/{key}" for key in result["clipped_without_tooltip"])
        outside.extend(f"{state}/{key}" for key in result["outside"])
        scroll_content += result["outside_in_scroll_areas"]

    states = pdf_audit_texts(inspect=inspect, own=own)
    return {
        "texts": states,
        "texts_without_brackets": pseudo_defects(states),
        "clipped_without_tooltip": clipped,
        "text_geometry": geometry,
        "outside": outside,
        "outside_in_scroll_areas": scroll_content,
    }
