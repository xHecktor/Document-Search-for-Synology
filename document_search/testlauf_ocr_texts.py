"""Synthetic OCR windows and OCR messages shared by the test suite and the test run.

Every value is invented: no NAS, no installed OCR program and no user settings
are read. Messages from ``document_search.ocr`` are captured as the interface
shows them, keyed by a stable name that does not depend on the language.
"""

from contextlib import ExitStack, contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QListWidget, QTableView, QWidget

from .text_snapshot import isolated, widget_texts
from .testlauf_wait import wait_ms
from .ui.theme import apply_application_style


FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
BASELINE = FIXTURES / "texte_de" / "ocr.json"
SIZE = (900, 680)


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
    """Register a window as a window of the current test-run step while it is shown.

    ``own(window)`` registers it and returns a callable that releases it after the
    window is closed. Without a test-run runner (unit tests) ``own`` is None.
    """
    release = own(window) if own is not None else None
    try:
        yield window
    finally:
        if release is not None:
            release()


def _raise(error):
    def call(*args, **kwargs):
        raise error
    return call


def german_reference():
    return json.loads(BASELINE.read_text(encoding="utf-8"))


# An absolute folder on every platform; Windows paths are shown with "/" in the reference.
SYNTHETIC = "C:/synthetic" if os.name == "nt" else "/synthetic"
_WINDOWS_PATH = re.compile(r'(?:[A-Za-z]:)?\\synthetic(?:\\[^\\\s:*?"<>|→]+)*|\[path\](?:\\[^\\\s:*?"<>|→]+)+')


def _portable(text):
    """Write synthetic Windows paths the way the reference shows them."""
    if os.name != "nt" or not isinstance(text, str):
        return text
    text = text.replace(SYNTHETIC, "/synthetic")
    return _WINDOWS_PATH.sub(lambda match: re.sub(r"^(?:[A-Za-z]:)?\\synthetic", "/synthetic", match[0]).replace("\\", "/"), text)


def _path_replacements(root, directory):
    """Pairs for the widget collector, found in the texts the root currently shows."""
    pairs = {directory: "[path]"}
    if os.name == "nt":
        pairs[SYNTHETIC] = "/synthetic"
        from PySide6.QtWidgets import QAbstractButton, QPlainTextEdit, QTextEdit

        values = []
        for widget in (root, *root.findChildren(QWidget)):
            values += [widget.windowTitle(), widget.toolTip(), widget.accessibleName()]
            if isinstance(widget, (QLabel, QAbstractButton)):
                values.append(widget.text())
            elif isinstance(widget, (QPlainTextEdit, QTextEdit)):
                values.append(widget.toPlainText())
        for value in values:
            value = value.replace(directory, "[path]")
            for match in _WINDOWS_PATH.finditer(value):
                pairs[match[0]] = _portable(match[0])
    return tuple(sorted(pairs.items(), key=lambda pair: -len(pair[0])))


def _segment(value):
    return re.sub(r"[/%.~\[\]]", lambda match: f"%{ord(match[0]):03d}", str(value))


def _cells(root, texts, directory):
    """Table cells and list item tooltips are visible text the widget collector leaves out."""
    for view in root.findChildren(QTableView):
        if not view.isVisibleTo(root) or view.model() is None:
            continue
        model = view.model()
        name = _segment(view.objectName() or type(view).__name__)
        for row in range(model.rowCount()):
            if view.isRowHidden(row):
                continue
            item = model.index(row, 0).data(Qt.ItemDataRole.UserRole)
            identity = getattr(item, "code", None) or model.index(row, 0).data()
            for column in range(model.columnCount()):
                if view.isColumnHidden(column):
                    continue
                index = model.index(row, column)
                for role, suffix in ((Qt.ItemDataRole.DisplayRole, ""), (Qt.ItemDataRole.ToolTipRole, ".tooltip")):
                    value = index.data(role)
                    if isinstance(value, str) and value.strip():
                        texts[f"{name}.cell[{_segment(identity)}][{column}]{suffix}"] = value.replace(directory, "[path]")
    for view in root.findChildren(QListWidget):
        if not view.isVisibleTo(root):
            continue
        name = _segment(view.objectName() or type(view).__name__)
        for row in range(view.count()):
            item = view.item(row)
            identity = item.data(Qt.ItemDataRole.UserRole) or item.text()
            if item.toolTip():
                texts[f"{name}.choice[{_segment(identity)}].tooltip"] = item.toolTip()


class _Recorder:
    """Collect message boxes and decision dialogs instead of showing them."""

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


def _record_messages(result, prefix, calls):
    for number, (title, text) in enumerate(calls, 1):
        result[f"{prefix}.{number}.title"] = title
        result[f"{prefix}.{number}.text"] = text


class _Updates(QObject):
    changed = Signal()

    def __init__(self, inventories):
        super().__init__()
        from .external_tools import ToolInfo

        self.states = {key: ToolInfo(key) for key in ("tesseract", "ocrmypdf", "paddleocr", "abbyy")}
        self.model_inventories = {}
        self.active = set()
        self.jobs = {}
        self.inventories = inventories
        self.requests = []

    def binding(self, key):
        return ""

    def inventory_models(self, key, callback):
        rows, error = self.inventories.get(key, ((), ""))
        if error:
            callback(rows, error)
        else:
            callback(rows)
        return None

    def __getattr__(self, name):
        if name in {"install_languages", "install_families", "remove_language", "check_languages", "uninstall"}:
            return lambda *args, **kwargs: self.requests.append((name, args, kwargs))
        raise AttributeError(name)


class _Window(QWidget):
    def __init__(self, inventories, config):
        super().__init__()
        self.tool_updates = _Updates(inventories)
        self.config = config


def _tesseract_rows():
    from .ocr.model_inventory import ModelLanguage, custom_model, model_mismatch, origin_text
    from .ocr.language_names import language_name as name

    return (
        ModelLanguage("deu", name("deu"), True, True, True, True, True, origin_text("app"), "[path]/deu.traineddata"),
        ModelLanguage("eng", name("eng"), True, True, False, False, True, origin_text("external"),
                      "[path]/eng.traineddata"),
        ModelLanguage("fra", name("fra"), installable=True, origin=origin_text("catalog")),
        ModelLanguage("ita", name("ita"), True, True, False, True, True, origin_text("unconfirmed"),
                      "[path]/ita.traineddata", model_mismatch()),
        ModelLanguage("spa", name("spa"), True, False, False, True, True, origin_text("app"), "[path]/spa.traineddata"),
        ModelLanguage("nld", name("nld"), True, False, False, False, True,
                      origin_text("copied"), "[path]/nld.traineddata", system_missing=True, copied=True),
        ModelLanguage("custom", custom_model("custom"), True, True, False, False, False,
                      origin_text("external"), "[path]/custom.traineddata"),
        ModelLanguage("swa", name("swa"), installable=False, origin=origin_text("catalog")),
    )


def _paddle_rows():
    from .ocr.model_inventory import ModelLanguage
    from .ocr.paddle_families import FAMILIES
    from .ocr.language_names import language_name
    from .ocr.languages import tesseract_catalog
    from .ocr.model_inventory import origin_text

    catalog = tesseract_catalog()
    rows = []
    for key, installed in (("latin", True), ("cyrillic", False), ("korean", False)):
        for code, _ in FAMILIES[key].languages[:5]:
            # Synthetic rows: codes outside the Tesseract catalog keep their code.
            name = language_name(code) if code in catalog else code
            origin = origin_text("family_own" if installed else "family_official", key)
            rows.append(ModelLanguage(code, name, installed, installed, installed, installed, True, origin,
                                      shared=True, family=key, path="[path]/models/" + key if installed else "",
                                      version="a" * 40 if installed else ""))
    return tuple(rows)


def _download_progress(directory):
    """Run the real model download against a synthetic response."""
    from .errors import ConfigurationError
    from .ocr import tool_models

    class Response:
        def __init__(self):
            self.blocks = [b"x" * 2048]

        def read(self, size):
            return self.blocks.pop() if self.blocks else b""

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    opener = SimpleNamespace(open=lambda request, timeout: Response())
    messages = []
    try:
        tool_models.install_models(threading.Event(), directory=Path(directory) / "models", opener=opener,
                                   languages=("afr",), progress=messages.append)
    except ConfigurationError as error:
        return messages[-1], str(error)
    raise AssertionError("The synthetic download was accepted")


def _decision_states(capture, recorder, directory, own=None):
    from .ocr.engine import skip_message
    from .ocr.entry import confirmation
    from .ui.pdf_audit_ocr import resume_label
    from .ocr.engines import CHOICES
    from .config.settings import Config
    from .pdf_audit.analyzer import PdfResult
    from .ui.kit import DecisionDialog
    from .ui import ocr_decision

    results = (
        PdfResult("/synthetic/scan-a.pdf", "none", pages=3, signed=True),
        PdfResult("/synthetic/scan-b.pdf", "partial", pages=2),
        PdfResult("/synthetic/text.pdf", "text", pages=1),
    )
    engine = dict((value, label) for label, value in CHOICES)["tesseract"]
    text = confirmation(results, Config(ocr_deskew=True), engine=engine, language="[languages]", mode="auto",
                        mode_label="[mode]", replace_source=True, skipped=1, smb=True)
    abbyy = confirmation(results, Config(ocr_engine="abbyy", abbyy_page_reserve=200), engine="ABBYY",
                         language="[languages]", mode="redo", mode_label="[mode]", replace_source=True,
                         compression_unknown=True, used_pages=20)
    lossy = confirmation(results[:1], Config(ocr_engine="abbyy"), engine="ABBYY", language="[languages]",
                         mode="redo", mode_label="[mode]", replace_source=True, lossy=True)
    copy = confirmation(results[:2], Config(), engine=engine, language="[languages]", mode="redo",
                        mode_label="[mode]", replace_source=False)

    protected = (
        PdfResult("/synthetic/password.pdf", "none", protection="password", encrypted=True, restricted=True),
        PdfResult("/synthetic/restricted.pdf", "none", protection="permissions", restricted=True),
        PdfResult("/synthetic/signed.pdf", "none", signed=True, writable=False),
        PdfResult("/synthetic/encrypted.pdf", "none", protection="encrypted", encrypted=True),
        PdfResult("/synthetic/certificate.pdf", "none", protection="certificate", encrypted=True),
    )
    cases = (
        ("decision_confirmation", dict(confirmation=text, replacing=True)),
        ("decision_copy", dict(confirmation=copy)),
        ("decision_abbyy", dict(confirmation=abbyy + "\n\n" + lossy, replacing=True, engine="abbyy")),
        ("decision_protected", dict(protected=protected, form_files=2, attachment_files=1, replacing=True,
                                    confirmation=text)),
        ("decision_forms", dict(form_files=1, confirmation=copy)),
        ("decision_unreadable", dict(unreadable=(1, 1), engine="tesseract", textonly_pdf=True, form_files=1)),
        ("decision_unreadable_other", dict(unreadable=(2, 5), mismatch=(1, 2), engine="paddleocr",
                                           confirmation=text, attachment_files=2, replacing=True)),
        ("decision_mismatch", dict(mismatch=(1, 1), repair_recommended=True)),
        ("decision_mismatch_pages", dict(mismatch=(3, 7), engine="tesseract", textonly_pdf=False)),
        ("decision_resume", dict(protected=protected[:2], accept=resume_label())),
    )
    for name, options in cases:
        dialog = ocr_decision.ocr_decision(None, **options)
        with _owned(own, dialog):
            try:
                dialog.resize(*SIZE)
                dialog.show()
                capture(name, dialog)
            finally:
                dialog.close()
        dialog.deleteLater()

    shown = []

    def exec_dialog(dialog):
        with _owned(own, dialog):
            try:
                dialog.resize(*SIZE)
                dialog.show()
                capture("decision_password", dialog)
                shown.append(dialog)
            finally:
                # A real exec() returns only after the window is closed.
                dialog.close()
        return QDialog.DialogCode.Rejected

    with _swap(DecisionDialog, "exec", exec_dialog):
        ocr_decision.retry_password(None, "/synthetic/password.pdf")
    if not shown:
        raise AssertionError("The password dialog was not shown")

    skipped = {}
    for result in protected:
        options = ocr_decision.permissions_for(result, {})
        if "skip_reason" in options:
            skipped[Path(result.path).stem] = skip_message(options["skip_reason"])
    return skipped


def _model_states(capture, recorder, directory, own=None):
    from .config.settings import Config
    from .errors import ConfigurationError
    from .ui.ocr_models_dialog import OcrModelsDialog
    from .ocr.model_inventory import packages

    progress, download_error = _download_progress(directory)
    inventories = {"tesseract": (_tesseract_rows(), ""), "paddleocr": (_paddle_rows(), "")}
    window = _Window(inventories, Config(ocr_languages="deu+eng+fra"))
    messages = {}
    with _swap(OcrModelsDialog, "schedule_proof", lambda self, rows: None):
        dialog = OcrModelsDialog(window, "tesseract")
        release = own(dialog) if own is not None else None
        try:
            dialog.finish_contents()
            dialog.resize(*SIZE)
            dialog.show()
            wait_ms(0)
            dialog.table.selectRow(0)
            capture("models_tesseract", dialog)

            dialog.table.clearSelection()
            for row in range(dialog.proxy.rowCount()):
                item = dialog.model.rows[dialog.proxy.mapToSource(dialog.proxy.index(row, 0)).row()]
                dialog.status.clear()
                dialog.row_action(dialog.proxy.index(row, dialog.model.action_column))
                _record_messages(messages, f"models.action[{item.code}]", recorder.take())
                if dialog.status.text():
                    messages[f"models.action[{item.code}].status"] = dialog.status.text()
            dialog.table.selectAll()
            dialog.install_selected()
            _record_messages(messages, "models.install_selected", recorder.take())

            dialog.filter.setCurrentIndex(dialog.filter.findData("missing"))
            dialog.search.setText("synthetic-absent")
            capture("models_empty", dialog)
            dialog.search.clear()
            dialog.filter.setCurrentIndex(dialog.filter.findData("all"))

            dialog.set_engine("paddleocr")
            dialog.table.selectRow(0)
            dialog.package_languages.setChecked(True)
            capture("models_paddle", dialog)
            for row in packages(_paddle_rows()):
                dialog.remove_row(row) if row.installed else dialog.install_rows([row])
                _record_messages(messages, f"models.paddle[{row.family}]", recorder.take())

            window.tool_updates.inventories["tesseract"] = (_tesseract_rows()[:2], download_error)
            dialog.set_engine("tesseract")
            capture("models_error", dialog)

            window.tool_updates.active.add("tesseract")
            window.tool_updates.states["tesseract"] = replace(window.tool_updates.states["tesseract"], status=progress)
            dialog.refresh()
            capture("models_download", dialog)
        finally:
            dialog.close()
            if release is not None:
                release()
            dialog.deleteLater()
            window.deleteLater()
    return messages


def _placement_states(capture, own=None):
    from .config.settings import Config
    from .ui.ocr_placement import PlacementForm

    host = QWidget()
    form = PlacementForm(Config(ocr_destination_directory=SYNTHETIC + "/output"), host, job=True)
    release = own(host) if own is not None else None
    try:
        host.resize(*SIZE)
        form.resize(*SIZE)
        host.show()
        form.set_source(SYNTHETIC + "/scan.pdf", (SYNTHETIC,))
        for value in ("adjacent", "subfolder", "folder", "replace"):
            form.buttons[value].setChecked(True)
            capture(f"placement_{value}", host)
        form.buttons["adjacent"].setChecked(True)
        form.suffixes[0].setText("")
        form.suffix_changed(form.suffixes[0], "")
        capture("placement_error", host)
        form.buttons["folder"].setChecked(True)
        form.folder.setText("relative")
        capture("placement_folder_error", host)
        form.restore()
        capture("placement_default", host)
    finally:
        host.close()
        if release is not None:
            release()
        host.deleteLater()


def _language_states(capture, own=None):
    from .external_tools import ToolInfo
    from .ui.ocr_languages import OcrLanguages

    states = {
        "tesseract": ToolInfo("tesseract", True, languages=("deu", "eng", "fra", "spa"), functional=True,
                              ready_languages=("deu", "eng")),
        "paddleocr": ToolInfo("paddleocr", True, languages=("deu", "eng", "fra"), functional=True,
                              ready_languages=("deu", "fra")),
    }
    cases = (
        ("languages_tesseract", dict(value="deu+eng+fra+xyz", engine="tesseract", states=states), True, False),
        ("languages_auto", dict(value="deu+fra", engine="auto", states=states), True, False),
        ("languages_paddle", dict(value="", engine="paddleocr", states=states), True, False),
        ("languages_missing", dict(value="deu", engine="tesseract", states={}), True, False),
        ("languages_plain", dict(value="deu+eng", engine="tesseract", states=states), False, True),
        ("languages_abbyy", dict(value="deu", engine="abbyy", states=states), False, False),
        ("languages_abbyy_plain", dict(value="deu", engine="abbyy", states=states), False, True),
    )
    for name, options, expanded, plain in cases:
        host = QWidget()
        picker = OcrLanguages(options["value"], host, engine=options["engine"], states=options["states"])
        with _owned(own, host):
            try:
                host.resize(*SIZE)
                picker.resize(SIZE[0], SIZE[1])
                host.show()
                if plain:
                    picker.set_plain()
                picker.button.setChecked(expanded)
                capture(name, host)
            finally:
                host.close()
        host.deleteLater()


def _recovery_states(capture, recorder, directory, own=None):
    from .config.settings import Config
    from .ocr.recovery import RecoveryFile
    from .ui import ocr_recovery
    from .ui.kit import ListWidget

    class Queue:
        path = Path(directory) / "absent-queue.sqlite"

        def __init__(self, error=None):
            self.error = error

        def try_lock(self):
            return SimpleNamespace(unlock=lambda: None)

        def load(self):
            if self.error:
                raise self.error
            return None, ()

        def discard(self):
            pass

    dialog = QDialog()
    dialog.auditOcr = SimpleNamespace(resume=lambda: None)
    dialog.cache_path = Path(directory) / "audit.sqlite"
    dialog.roots = ListWidget()
    dialog.model = SimpleNamespace(rows=())
    dialog.config = Config()
    dialog.status = QLabel(dialog)
    dialog.worker = None
    dialog.closing = False
    messages = {}
    release = own(dialog) if own is not None else None
    try:
        section = ocr_recovery.OcrRecovery(dialog, Queue())
        dialog.resize(*SIZE)
        section.resize(*SIZE)
        dialog.show()
        files = (RecoveryFile(Path("/synthetic/.sds-ocr-0123.tmp"), (), True),
                 RecoveryFile(Path("/synthetic/scan.pdf.pre-ocr-4567.bak"), (), False))
        section.present((3, files))
        capture("recovery", dialog)
        section.present((0, files[1:]))
        capture("recovery_files_only", dialog)
        failing = ocr_recovery.OcrRecovery(dialog, Queue(ValueError("synthetic")))
        failing.present(failing.inspect(Config(), {Path("/synthetic")}))
        messages["recovery.inspect_failed"] = dialog.status.text()
        failing.deleteLater()
        with _swap(section, "backup_paths", lambda: ()), \
                _swap(ocr_recovery, "remove_files", lambda files, backups: files), \
                _swap(section, "refresh", lambda: None):
            section.discard_queue()
            section.cleanup()
            _record_messages(messages, "recovery.confirm", recorder.take())
            with _swap(section, "confirm", lambda title, text: True):
                section.cleanup()
            messages["recovery.cleaned"] = dialog.status.text()
    finally:
        dialog.close()
        if release is not None:
            release()
        dialog.deleteLater()
    return messages


def _audit_messages(recorder, directory):
    from .config.settings import Config
    from .pdf_audit.analyzer import PdfResult
    from .ocr.engine import OcrResult
    from .ui import pdf_audit_ocr
    from .ui.kit import ProgressBar

    status = QLabel()
    progress = ProgressBar()
    placement = SimpleNamespace(error=QLabel(), values=lambda: {})
    marked = []
    model = SimpleNamespace(marked_results=lambda: tuple(marked), pages_for=lambda result: (1,),
                            record_ocr=lambda result: None, account_colors={}, rowCount=lambda: 0,
                            marks={}, ocr_results={})
    proxy = SimpleNamespace(beginFilterChange=lambda: None, endFilterChange=lambda direction: None,
                            Direction=SimpleNamespace(Rows=0))
    owner = SimpleNamespace(run_results=SimpleNamespace(collect=lambda result: None))
    language = SimpleNamespace(text=lambda: "", button=SimpleNamespace(text=lambda: "[languages]"))
    combo = SimpleNamespace(currentData=lambda: None, currentText=lambda: "")
    controls = SimpleNamespace(
        setup_ocr_requested=None, dialog_parent=None, placement=placement, status=status, model=model,
        current_config=lambda: Config(), ocr_engine=combo, ocr_language=language, ocr_rotate=SimpleNamespace(isChecked=lambda: False),
        ocr_deskew=SimpleNamespace(isChecked=lambda: False), ocr_pdfa=SimpleNamespace(isChecked=lambda: False),
        show_details=lambda: None, progress=progress, proxy=proxy, cache_path=Path(directory) / "audit.sqlite",
    )
    audit = pdf_audit_ocr.AuditOcr(controls, SimpleNamespace(worker=None))
    messages = {}
    audit.setup_ocr()
    _record_messages(messages, "audit.setup", recorder.take())
    audit.begin_ocr()
    messages["audit.no_selection"] = status.text()
    marked.append(PdfResult("/synthetic/scan.pdf", "none", pages=1))
    audit.begin_ocr()
    messages["audit.no_language"] = status.text()
    placement.error.setText("[placement error]")
    audit.begin_ocr()
    placement.error.clear()
    controls.dialog_parent = owner
    audit.audit_state.worker = SimpleNamespace(queue=object())
    audit.receive_ocr(2, 5, OcrResult("/synthetic/scan.pdf", status="error", message="[message]"))
    messages["audit.result"] = status.text()
    messages["audit.progress"] = progress.format()
    audit.audit_state.worker = None
    messages["audit.labels"] = " | ".join(f"{key}={value}" for key, value in pdf_audit_ocr.labels().items())
    progress.deleteLater()
    return messages


@contextmanager
def _fake_worker(code=None, progress=None):
    """Replace the OCR process with an object that runs until its deadline or exits at once."""
    from .ocr import engine

    class Process:
        returncode = code

        def poll(self):
            return code

        def wait(self, timeout=None):
            return code

    def start(executable):
        if progress is not None:
            Path(executable[-1]).with_name("progress.json").write_text(json.dumps(progress), encoding="utf-8")
        return Process(), None

    with _swap(engine, "_start_worker", start), _swap(engine, "stop_tree", lambda process: None):
        yield


def _message(call):
    from .errors import ConfigurationError, UserCancelled

    try:
        value = call()
    except (ConfigurationError, ValueError) as error:
        return str(error)
    except UserCancelled:
        return "[cancelled]"
    return value


def _engine_messages(directory):
    from .config.settings import Config
    from .errors import ConfigurationError
    from .ocr import capacity, engine, entry, options, pages, placement, progress, queue, timing, recycle
    from .ocr.discovery import OcrToolchain

    root = Path(directory)
    messages = {}
    messages["progress.file"] = progress.file_progress(2, 5)
    messages["progress.file_page"] = progress.file_progress(2, 5, progress.page_progress(3, 10, False))
    messages["progress.page_done"] = progress.page_progress(4, None, True)
    notes = []
    with _swap(capacity, "for_run", lambda config: (2, 4)), progress.observe(notes.append):
        engine.ocr_workers(Config())
    messages["progress.low_memory"] = notes[0]

    event = threading.Event()
    job = root / "job.json"
    result = root / "status.json"
    messages["timeout.none_left"] = _message(lambda: engine.run_worker(job, result, event, 0))
    with _fake_worker():
        messages["timeout.before_first_page"] = _message(lambda: engine.run_worker(job, result, event, 0.15))
    pages_seen = []
    with _fake_worker(progress={"page": 3, "count": 2, "done": False}), progress.observe(pages_seen.append):
        messages["timeout.page"] = _message(lambda: engine.run_worker(job, result, event, 0.25, progress_file=root / "progress.json",
                                                                     page_total=9))
    messages["progress.worker_page"] = pages_seen[0] if pages_seen else ""
    with _fake_worker(code=1):
        messages["worker.failed"] = _message(lambda: engine.run_worker(job, result, event, 5))
    with _swap(engine, "run_worker", lambda *args, **kwargs: {"code": 2}):
        messages["worker.engine_failed"] = _message(lambda: engine.run_process(["ocrmypdf"], root, "tesseract", event, 5))
        messages["worker.overlay_failed"] = _message(lambda: engine.compose_overlay(
            root / "in.pdf", root / "out.pdf", {1: None}, root, event, 10 ** 9, keep_output=False))
    overlay = _overlay_failure(root)
    with _swap(engine, "run_worker", lambda *args, **kwargs: overlay):
        messages["worker.overlay_page"] = _message(lambda: engine.compose_overlay(
            root / "in.pdf", root / "out.pdf", {1: None}, root, event, 10 ** 9, keep_output=False))
    import io

    messages["publish.size_limit"] = _message(lambda: engine.copy_bounded(io.BytesIO(b"xx"), io.BytesIO(), 1, event))
    with _swap(engine, "_process_pdf", _raise(ConfigurationError("[detail]"))):
        messages["process.skipped"] = engine.process_pdf("/synthetic/scan.pdf", root, Config(), None, event).message

    tools = OcrToolchain("ready", "", engine="tesseract")
    messages["options.abbyy"] = " | ".join(options.command_options(Config(), replace(tools, engine="abbyy"), "auto")[1])
    messages["options.notes"] = " | ".join(options.command_options(Config(ocr_rotate_pages=True, ocr_deskew=True), tools, "redo")[1])
    messages["options.pdfa"] = _message(lambda: options.command_options(Config(ocr_pdfa=True), tools, "auto"))
    messages["options.summary"] = options.summary(Config(ocr_rotate_pages=True, ocr_deskew=False, ocr_pdfa=True))
    messages["options.summary_abbyy"] = options.summary(Config(), "abbyy")
    for mode in ("auto", "missing", "mixed", "redo"):
        messages[f"options.mode[{mode}]"] = options.mode_help(mode)

    for key, config in (
        ("unknown", Config(ocr_placement="synthetic")),
        ("adjacent", Config(ocr_placement="adjacent", ocr_name_suffix="")),
        ("separator", Config(ocr_placement="subfolder", ocr_subfolder="a/b")),
        ("subfolder", Config(ocr_placement="subfolder", ocr_subfolder=" ")),
        ("folder", Config(ocr_placement="folder", ocr_destination_directory="relative")),
    ):
        messages[f"placement.validate[{key}]"] = _message(lambda: placement.validate(config))
    messages["placement.same_name"] = _message(lambda: placement.target_path(
        SYNTHETIC + "/scan.pdf", Config(ocr_placement="folder", ocr_destination_directory=SYNTHETIC, ocr_name_suffix="")))
    for label, value in placement.modes():
        messages[f"placement.mode[{value}]"] = label

    messages["pages.empty"] = _message(lambda: pages.selected_pages((), 3))
    messages["pages.outside"] = _message(lambda: pages.selected_pages((5,), 3))
    store = queue.OcrQueue(root / "queue.sqlite")
    store.save({"synthetic": True}, ())
    messages["queue.pending"] = _message(lambda: store.save({"synthetic": True}, ()))
    messages["queue.changed"] = _message(lambda: store.expect_output("/synthetic/absent.pdf", "/synthetic/out.pdf", ""))
    for seconds in (12, 600, 9000):
        messages[f"timing.duration[{seconds}]"] = timing.duration_text(seconds)
    with _swap(recycle, "os", SimpleNamespace(name="posix")):
        messages["recycle.unavailable"] = recycle.availability(Path("/synthetic/scan.pdf"))[1]
    from .pdf_audit import engine as audit_engine

    with _swap(audit_engine, "network_path", lambda path: True):
        with _swap(recycle, "recycle_root", lambda source: None):
            messages["recycle.share_missing"] = recycle.availability(Path("/synthetic/scan.pdf"))[1]
        with _swap(recycle, "recycle_root", lambda source: Path("/synthetic/#recycle")):
            messages["recycle.share"] = recycle.availability(Path("/synthetic/scan.pdf"))[1]
    messages["entry.confirmation_plain"] = entry.confirmation(
        (), Config(), engine="[engine]", language="[languages]", mode="auto", mode_label="[mode]", replace_source=False)
    messages.update(_flow_messages(root))
    return messages


def _flow_messages(root):
    """OCR results for one synthetic PDF, with a scripted analysis and recognizer."""
    from . import diagnostics
    from .config.settings import Config
    from .ocr import capacity, engine, timing
    from .ocr.discovery import OcrToolchain
    from .pdf_audit.analyzer import PdfResult

    folder = root / "flow"
    output = folder / "output"
    output.mkdir(parents=True)
    source = folder / "scan.pdf"
    source.write_bytes(b"%PDF-1.4 synthetic")
    tools = OcrToolchain("ready", "[ready]", "/synthetic/ocrmypdf", "/synthetic/tesseract", skip=("--mode", "skip"),
                         redo=("--mode", "redo"))
    scan = PdfResult(str(source), "none", pages=2, no_text=(1, 2), image_pages=(1, 2))
    cases = {
        "not_ready": (dict(tools=replace(tools, status="broken", message="[not ready]")), scan),
        "redo_unsupported": (dict(tools=replace(tools, redo=()), mode="redo"), scan),
        "certificate": ({}, replace(scan, status="uncheckable", protection="certificate")),
        "restricted": ({}, replace(scan, restricted=True)),
        "restricted_job": (dict(request_password=lambda path: None), replace(scan, restricted=True)),
        "signed": ({}, replace(scan, signed=True)),
        "signature_unsupported": (dict(allow_signed=True), replace(scan, signed=True)),
        "encrypted": ({}, replace(scan, encrypted=True)),
        "password": (dict(allow_unprotected_output=True, request_password=lambda path: None),
                     replace(scan, protection="password", encrypted=True)),
        "searchable": ({}, replace(scan, status="text", no_text=())),
        "attachments": (dict(replace_source=True), replace(scan, attachments=True)),
        "scant_scan": ({}, replace(scan, no_text=(), scant_scan=(1,))),
        "nothing": ({}, replace(scan, no_text=())),
        "mixed": ({}, replace(scan, status="partial", no_text=(2,))),
        "read_only": (dict(replace_source=True), replace(scan, writable=False)),
        "compared": (dict(mismatch_pages=(1,), compared_identity="synthetic"), replace(scan, status="text", no_text=())),
        "pages": (dict(pages=(5,)), scan),
        "unexpected": ({}, None),
    }
    messages = {}

    def run(case, options, checked, *, sidecar="", output_result=None):
        def analyzer(path, cancelled, **kwargs):
            if checked is None:
                raise RuntimeError("synthetic")
            if Path(path).name == "input.pdf" or output_result is None:
                return checked
            return output_result

        def runner(command, directory, tesseract, cancelled, timeout, **options):
            target = Path(command[-1])
            target.write_bytes(b"%PDF-1.4 recognized")
            target.with_suffix(".txt").write_text(sidecar, encoding="utf-8")

        settings = dict(dict(tools=tools, mode="missing"), **options)
        result = engine.process_pdf(source, output, Config(ocr_placement="folder", ocr_destination_directory=str(output)),
                                    settings.pop("tools"), threading.Event(), analyzer=analyzer, runner=runner,
                                    **settings)
        messages[f"flow[{case}]"] = result.message.replace(str(root), "[path]")

    # flow[unexpected] raises on purpose. Its failure must not reach the real
    # diagnostics (log, RECENT_ERRORS), where the test run counts it as a surface error.
    with _swap(capacity, "for_run", lambda config: (1, 1)), \
            _swap(timing, "record", lambda *args, **kwargs: None), \
            _swap(diagnostics, "failure", lambda kind, exc, **values: None):
        for case, (options, checked) in cases.items():
            run(case, options, checked)
        run("weak", {}, scan, sidecar="")
        run("created", {}, scan, sidecar="Synthetischer erkannter Text " * 40 + "\f" + "Weitere Seite mit Text " * 40,
            output_result=replace(scan, status="text", no_text=(), image_pages=(1, 2)))
        run("unreadable_output", {}, scan, sidecar="Synthetischer erkannter Text " * 40 + "\f" + "Text " * 80,
            output_result=replace(scan, status="uncheckable"))
        run("still_empty", {}, scan, sidecar="Synthetischer erkannter Text " * 40 + "\f" + "Text " * 80,
            output_result=scan)
    return messages


def _overlay_failure(root):
    """The OCR worker process reports a text layer failure for one page."""
    from pypdf import PdfWriter

    source = root / "overlay-source.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with source.open("wb") as handle:
        writer.write(handle)
    return _worker_overlay(root, source)


def _worker_overlay(root, source):
    from .ocr import worker

    return worker.overlay_report(root, {"input": str(source), "output": str(root / "overlay.pdf"),
                                        "pages": [1], "keep_output": False})


def _discovery_messages():
    from .config.settings import Config
    from .errors import ConfigurationError
    from .ocr import discovery, engines
    from .ocr.discovery import OcrToolchain

    messages = {}
    config = Config(ocr_languages="deu+eng+fra")
    with _swap(discovery, "find_tool", lambda name, configured="": None):
        messages["discovery.ocr_missing"] = discovery._probe(config).message
    with _swap(discovery, "find_tool", lambda name, configured="": "/synthetic/ocrmypdf" if name == "ocrmypdf" else None):
        messages["discovery.tesseract_missing"] = discovery._probe(config).message
    outputs = {
        ("ocrmypdf", "--version"): "17.13.0\n",
        ("ocrmypdf", "--help"): "--output-type --optimize --jobs --quiet --mode {skip,redo}",
        ("tesseract", "--version"): "tesseract 5.5.0\n",
        ("tesseract", "--list-langs"): "List of available languages:\ndeu\neng\n",
        ("tesseract", "--print-parameters"): "",
    }

    def capture(command, env, cancelled):
        return outputs[(Path(command[0]).name, command[1])]

    with _swap(discovery, "find_tool", lambda name, configured="": "/synthetic/" + name), \
            _swap(discovery, "capture", capture):
        messages["discovery.language_missing"] = discovery._probe(config, isolated=True).message
        messages["discovery.ready"] = discovery._probe(Config(), isolated=True).message
        outputs[("ocrmypdf", "--help")] = ""
        messages["discovery.broken"] = discovery._probe(Config(), isolated=True).message

    @contextmanager
    def busy(*names):
        raise ConfigurationError("busy")
        yield

    from . import tool_usage

    with _swap(tool_usage, "using", busy):
        messages["discovery.busy"] = discovery.probe_tesseract(Config()).message

    class Probe:
        def __init__(self, result):
            self.result = result

        def probe(self, config, cancelled):
            return self.result

    paddle = OcrToolchain("paddle_unavailable", "PaddleOCR: [status]. [message]", engine="paddleocr")
    tesseract = OcrToolchain("ready", "[tesseract]")
    choices = {"paddleocr": Probe(paddle), "tesseract": Probe(tesseract)}
    messages["engines.automatic"] = engines.resolve(Config(ocr_engine="auto"), engines=choices).message
    messages["engines.fallback"] = engines.resolve(Config(ocr_engine="paddleocr", ocr_fallback=True), engines=choices).message
    for label, value in engines.CHOICES:
        messages[f"engines.choice[{value}]"] = label
    messages["engines.not_automatic"] = _message(lambda: engines.Tesseract().process(
        Path("/synthetic/scan.pdf"), Path("/synthetic"), Config(), OcrToolchain("ready", "", engine="paddleocr"), threading.Event()))

    from .external_tools import ToolInfo
    from .ocr import paddle_runtime

    def paddle_probe(info):
        provider = SimpleNamespace(probe=lambda event, updates=False: info)
        with _swap(paddle_runtime, "PaddleProvider", lambda config: provider):
            return engines.Paddle().probe(Config(ocr_engine="paddleocr", ocr_languages="deu+fra"), threading.Event()).message

    messages["engines.paddle_unavailable"] = paddle_probe(ToolInfo("paddleocr", status="[status]", message="[message]"))
    messages["engines.paddle_languages"] = paddle_probe(ToolInfo("paddleocr", functional=True, ready_languages=("deu",)))
    return messages


def _tool_messages(directory):
    """Program checks with synthetic executables, registry rows and command output."""
    from .config.settings import Config
    from .ocr import tools
    from .ocr.paddle_runtime import PaddleProvider

    messages = {}

    def record(prefix, info):
        for field in ("status", "action", "source", "message"):
            value = getattr(info, field)
            if value:
                messages[f"{prefix}.{field}"] = value.replace(directory, "[path]")
        for number, (label, value) in enumerate(info.checks, 1):
            messages[f"{prefix}.check[{number}]"] = f"{label}: {value}".replace(directory, "[path]")

    def runner(outputs):
        def run(command, event, **options):
            for key, value in outputs.items():
                if key in command:
                    return value
            return 1, ""
        return run

    event = threading.Event()
    config = Config(ocr_languages="deu+eng+fra")
    nothing = dict(finder=lambda name, configured="": None, registry=lambda: (), platform="nt",
                   latest=lambda package, event: "5.6.0", ocr_latest=lambda event: "17.14.0")
    record("tesseract.unsupported", tools.TesseractProvider(config, **dict(nothing, platform="posix")).probe(event))
    record("tesseract.absent", tools.TesseractProvider(config, which=lambda name: "/synthetic/winget", **nothing).probe(event))
    record("tesseract.no_winget", tools.TesseractProvider(config, which=lambda name: None, **nothing).probe(event))
    registered = dict(nothing, registry=lambda: ({"DisplayName": "Tesseract-OCR"},))
    record("tesseract.registered", tools.TesseractProvider(config, which=lambda name: None, **registered).probe(event))
    found = dict(nothing, finder=lambda name, configured="": "/synthetic/tesseract")
    outputs = {"--version": (0, "tesseract 5.5.0\n"), "--list-langs": (0, 'List of available languages in "/synthetic/tessdata/":\ndeu\neng\n')}
    record("tesseract.languages", tools.TesseractProvider(config, which=lambda name: None, runner=runner(outputs), **found).probe(event))
    old = {"--version": (0, "tesseract 4.0.0\n"), "--list-langs": (0, "deu\neng\nfra\n")}
    record("tesseract.old", tools.TesseractProvider(config, which=lambda name: None, runner=runner(old), **found).probe(event))
    record("tesseract.failed", tools.TesseractProvider(config, which=lambda name: None, runner=runner({}), **found).probe(event))
    unread = {"--version": (0, "unknown\n")}
    record("tesseract.version", tools.TesseractProvider(config, which=lambda name: None, runner=runner(unread), **found).probe(event))
    messages["tesseract.prepare_absent"] = _message(lambda: tools.TesseractProvider(
        config, which=lambda name: None, **nothing).prepare(event))

    record("ocrmypdf.absent", tools.OcrProvider(config, which=lambda name: None, runner=runner({}), **nothing).probe(event))
    record("ocrmypdf.uv_offer", tools.OcrProvider(config, which=lambda name: "/synthetic/winget", runner=runner({}), **nothing).probe(event))
    uv = dict(nothing, finder=lambda name, configured="": "/synthetic/uv" if name == "uv" else None)
    uv_outputs = {"--version": (0, "uv 0.9.0\n"), "list": (0, "")}
    record("ocrmypdf.uv_ready", tools.OcrProvider(config, which=lambda name: None, runner=runner(uv_outputs), **uv).probe(event))
    record("ocrmypdf.uv_broken", tools.OcrProvider(config, which=lambda name: None, runner=runner({}), **uv).probe(event))
    ocr = dict(nothing, finder=lambda name, configured="": "/synthetic/ocrmypdf" if name == "ocrmypdf" else None)
    record("ocrmypdf.manual", tools.OcrProvider(config, which=lambda name: None,
                                                runner=runner({"--version": (0, "17.13.0\n")}), **ocr).probe(event))
    record("ocrmypdf.unreadable", tools.OcrProvider(config, which=lambda name: None, runner=runner({}), **ocr).probe(event))
    messages["ocrmypdf.prepare_absent"] = _message(lambda: tools.OcrProvider(
        config, which=lambda name: None, runner=runner({}), **nothing).prepare(event))

    messages["ghostscript.absent"] = tools.ghostscript(event, finder=lambda name, configured="": None)
    messages["ghostscript.unreadable"] = tools.ghostscript(event, runner=lambda command, event, **options: (0, "x"),
                                                         finder=lambda name, configured="": "/synthetic/gs")
    messages["ghostscript.failed"] = tools.ghostscript(event, runner=lambda command, event, **options: (0, "10.05.1\n"),
                                                     finder=lambda name, configured="": "/synthetic/gs")

    base = Path(directory) / "paddle"
    paddle = PaddleProvider(config, base=base, which=lambda name: None, platform="posix", **{
        key: value for key, value in nothing.items() if key not in {"platform"}})
    record("paddleocr.absent", paddle.probe(event))
    paddle = PaddleProvider(config, base=base, which=lambda name: "/synthetic/" + name, platform="nt",
                            runner=runner({}), **{key: value for key, value in nothing.items() if key not in {"platform"}})
    record("paddleocr.foreign", paddle.probe(event))
    base.mkdir(parents=True, exist_ok=True)
    (base / "active.json").write_text('{"generation": "synthetic"}', encoding="utf-8")
    record("paddleocr.unconfirmed", paddle.probe(event))
    messages["paddleocr.prepare_posix"] = _message(lambda: PaddleProvider(
        config, base=Path(directory) / "paddle-empty", which=lambda name: None, platform="posix",
        runner=runner({}), **{key: value for key, value in nothing.items() if key not in {"platform"}}).prepare(event))
    return messages


def _catalog_messages():
    from .external_tools import ToolInfo
    from .ocr.languages import Language, languages, tesseract_catalog
    from .ocr.language_names import language_name
    from .ocr.model_inventory import ModelLanguage, PACKAGE_NAMES, package_name, packages
    from .ocr.paddle_checks import check_unavailable
    from .ocr.paddle_families import FAMILIES
    from .ui.theme import language_state

    messages = {}
    catalog = tesseract_catalog()
    for code in sorted(catalog):
        messages[f"language[{code}]"] = language_name(code)
    paddle = {code for family in FAMILIES.values() for code, _ in family.languages} - set(catalog)
    for code in sorted(paddle):
        messages[f"language.paddle[{code}]"] = language_name(code)
    for key in sorted(PACKAGE_NAMES):
        messages[f"package[{key}]"] = package_name(key)
    for name, language in (
        ("unsupported", Language("xyz", "x", False, False, False)),
        ("ready_engines", Language("deu", "x", True, True, True, ("Paddle", "Tesseract"))),
        ("ready", Language("deu", "x", True, True, True)),
        ("installed", Language("deu", "x", True, True, False)),
        ("missing", Language("deu", "x", True, False, False)),
    ):
        messages[f"language.status[{name}]"] = language.status
    state = {"tesseract": ToolInfo("tesseract", True, languages=("deu",), functional=True)}
    custom = [row for row in languages("tesseract", state, "deu+xyz") if row.code == "xyz"]
    messages["language.custom"] = custom[0].name
    rows = {
        "error": ModelLanguage("ita", "x", True, True, managed=True, installable=True, error="[error]"),
        "unchecked_error": ModelLanguage("ita", "x", True, True, error=check_unavailable("[detail]"), unchecked=True),
        "ready": ModelLanguage("deu", "x", True, True, True, True),
        "recognized": ModelLanguage("eng", "x", True, True),
        "present": ModelLanguage("spa", "x", True, managed=True),
        "system": ModelLanguage("nld", "x", True, system_missing=True),
        "external": ModelLanguage("custom", "x", True, True, error="[error]"),
        "shared": ModelLanguage("fra", "x", True, True, managed=True, shared=True),
        "missing": ModelLanguage("swa", "x", installable=True),
        "manual": ModelLanguage("swa", "x"),
        "foreign": ModelLanguage("swa", "x", True, True),
    }
    for name, row in rows.items():
        messages[f"model.status[{name}]"] = row.status
        messages[f"model.action[{name}]"] = row.action
        messages[f"model.state[{name}]"] = " · ".join(language_state(row))
    messages["model.origin_default"] = ModelLanguage("x", "x").origin
    for row in packages(_paddle_rows()):
        messages[f"model.package[{row.family}]"] = row.name
    return messages


# The frame keeps saved layout values, installed programs and the network out of the snapshot.
@isolated()
def ocr_texts(*, inspect=None, own=None):
    """Exercise OCR windows and messages with synthetic values and isolated settings.

    ``own`` registers each shown window with a test-run runner, see ``_owned``.
    """
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    states = {}
    recorder = _Recorder()
    from .ui.message_dialog import MessageBox

    with TemporaryDirectory() as directory, ExitStack() as stack:
        stack.enter_context(_swap(MessageBox, "question", recorder.question))
        stack.enter_context(_swap(MessageBox, "information", recorder.information))

        def capture(name, root):
            root.setFont(QFont("Sans Serif", 10))
            app.processEvents()
            wait_ms(0)
            if inspect is not None:
                inspect(name, root)
            texts = widget_texts(root, replacements=_path_replacements(root, directory))
            _cells(root, texts, directory)
            texts = {key: _portable(value) for key, value in texts.items()}
            if not texts:
                raise AssertionError(f"No visible text captured: {name}")
            states[name] = texts

        skipped = _decision_states(capture, recorder, directory, own)
        model_messages = _model_states(capture, recorder, directory, own)
        _placement_states(capture, own)
        _language_states(capture, own)
        recovery_messages = _recovery_states(capture, recorder, directory, own)
        states["messages_windows"] = {
            **{f"decision.skip[{key}]": value for key, value in skipped.items()},
            **model_messages, **recovery_messages, **_audit_messages(recorder, directory),
        }
        states["messages_engine"] = _engine_messages(directory)
        states["messages_discovery"] = _discovery_messages()
        states["messages_tools"] = _tool_messages(directory)
        states["messages_catalog"] = _catalog_messages()
        for name in [name for name in states if name.startswith("messages_")]:
            states[name] = {key: _portable(value.replace(directory, "[path]")) for key, value in states[name].items()}
        app.processEvents()
    return states


# Paths, codes and values of the synthetic fixtures. Everything else must come
# from the catalogue: in the pseudo-language it is enclosed in brackets.
_FIXTURE_TEXT = re.compile(
    r"(?:\[[a-z ]+\]|/synthetic/[\w./-]*|(?:/[\w.-]+)+/?|\[path\][\w./-]*|[\w.-]+\.(?:pdf|tmp|bak|traineddata)|"
    r"Tesseract|PaddleOCR|OCRmyPDF|ABBYY|_?OCR\b|"
    # Family, state and verdict keys the recorder writes in front of a translated text.
    r"(?:latin|cyrillic|eslav|arabic|devanagari|korean|standard|error|warning|ready|neutral|info|success)\b|"
    r"(?:text|partial|none|uncheckable)=|"
    r"custom|xyz|synthetic-absent|relative|[a-z]{3}(?:_[a-z]+)?|→|"
    r"[\d\s/%,.:·—×()\[\]+-]+|\d+ (?:s|min|h|Bytes)|a{12,40})"
)
_BRACKETED = re.compile(r"\[[^\[\]]*\]")


def pseudo_defects(states):
    missing = {}
    for state, texts in states.items():
        for key, text in texts.items():
            remaining = text
            while _BRACKETED.search(remaining):
                remaining = _BRACKETED.sub("", remaining)
            remaining = _FIXTURE_TEXT.sub("", remaining)
            if remaining.strip(" :.;,·|=+−\n"):
                missing[f"{state}/{key}"] = text
    return missing


def measured_ocr(*, own=None):
    from .testlauf_44_43_a import measure_dialog

    clipped = []
    geometry = {}
    outside = []
    scroll_content = 0

    def inspect(state, root):
        nonlocal scroll_content
        wait_ms(25)
        result = measure_dialog(root, include_geometry=True)
        geometry.update((f"{state}/{key}", value) for key, value in result["text_geometrie"].items())
        clipped.extend(f"{state}/{key}" for key in result["abgeschnitten_ohne_tooltip"])
        outside.extend(f"{state}/{key}" for key in result["ausserhalb"])
        scroll_content += result["ausserhalb_in_bildlaufbereichen"]

    states = ocr_texts(inspect=inspect, own=own)
    return {
        "texte": states,
        "texte_ohne_klammern": pseudo_defects(states),
        "abgeschnitten_ohne_tooltip": clipped,
        "text_geometrie": geometry,
        "ausserhalb": outside,
        "ausserhalb_in_bildlaufbereichen": scroll_content,
    }
