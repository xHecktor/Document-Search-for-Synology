"""OCR run results share the inspection workspace and its preview."""
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QTableWidgetItem

from ..config.legacy_names import LEGACY_CERTIFICATE, LEGACY_SEARCHABLE
from ..errors import ConfigurationError
from ..formatting import number
from ..pdf_audit.analyzer import PdfResult
from .kit import Banner, Button, STATE_ROLE, TabStrip, TableWidget
from .theme import set_enabled


# Banner states, not display texts.
READY, ERROR = 'ready', 'error'


class RunResultTexts(QObject):
    pass


def ocr_message(result):
    """Displayed message of an OCR result; results of the PDF check worker store reason keys."""
    if result.fallback:
        failure, used = result.fallback
        text = (RunResultTexts.tr("PaddleOCR failed: %1 Fallback to Tesseract. %2") if used
                else RunResultTexts.tr("PaddleOCR failed: %1 %2"))
        return text.replace('%2', result.message).replace('%1', failure)
    if result.message:
        return result.message
    if result.reason == 'published':
        return RunResultTexts.tr("Already published OCR result recognized.")
    if result.reason == 'searchable' and result.mode == 'auto':
        return RunResultTexts.tr("Skipped: already searchable (fully searchable)")
    from ..ocr.engine import skip_message
    return skip_message(result.reason) if result.reason else ''


def result_label(result):
    if result.status == 'error':
        return RunResultTexts.tr("Error: %1").replace('%1', ocr_message(result))
    if result.status in {'created', 'replaced'} and result.processed_pages:
        overlay, rebuilt, flattened = len(result.overlay_pages), len(result.rebuilt_pages), len(result.flattened_pages)
        ordinary = len(set(result.processed_pages) - set(result.overlay_pages) - set(result.rebuilt_pages) - set(result.flattened_pages) - set(result.repaired_pages))
        parts = [
            phrase() for phrase, count in (
                (lambda: RunResultTexts.tr("Unreadable text overlaid (%Ln page(s))", "", overlay), overlay),
                (lambda: RunResultTexts.tr("Pages rebuilt (%Ln page(s))", "", rebuilt), rebuilt),
                (lambda: RunResultTexts.tr("Text added (%Ln page(s))", "", ordinary), ordinary),
                (lambda: RunResultTexts.tr("Form values taken over (%Ln page(s))", "", flattened), flattened)) if count
        ]
        if result.repaired_pages:
            repaired = ', '.join(map(str, result.repaired_pages))
            if result.overlay_pages:
                repaired = (RunResultTexts.tr("Mixed · Character mapping repaired on: %1 · Text layer on: %2")
                            .replace('%2', ', '.join(map(str, result.overlay_pages))).replace('%1', repaired))
            else:
                repaired = RunResultTexts.tr("Character mapping repaired on: %1").replace('%1', repaired)
            parts.insert(0, repaired)
        if result.engine:
            parts.append(result.engine.replace('paddleocr', 'PaddleOCR').replace('tesseract', 'Tesseract'))
        if result.weak_pages:
            parts.append(RunResultTexts.tr("Hardly any text on: %1").replace('%1', ', '.join(map(str, result.weak_pages))))
        if result.reduced_pages:
            parts.append(RunResultTexts.tr("with reduced resolution"))
        if result.skipped_unreadable:
            parts.append(RunResultTexts.tr("Skipped: text not readable, Tesseract with text layer not available"))
        return ' · '.join(parts)
    # Results saved before the reason key existed hold only the German message.
    if result.reason == 'searchable' or result.message.startswith(LEGACY_SEARCHABLE):
        return RunResultTexts.tr("Skipped: already searchable")
    return ocr_message(result)


def placement_label(result):
    if not result.output:
        return RunResultTexts.tr("no file")
    if result.status == 'replaced':
        return RunResultTexts.tr("Original replaced")
    if result.placement:
        return {'adjacent': RunResultTexts.tr("next to the original"), 'subfolder': RunResultTexts.tr("Subfolder"),
                'folder': RunResultTexts.tr("Own folder")}.get(result.placement, '')
    if Path(result.output).parent == Path(result.source).parent:
        return RunResultTexts.tr("next to the original")
    return RunResultTexts.tr("Subfolder")


def check_caption(count):
    return RunResultTexts.tr("Check results (%1)").replace('%1', str(count))


class RunResults:
    def __init__(self, dialog, *, deferred=False):
        self.dialog = dialog
        self._steps = self._build(dialog)
        if not deferred:
            for _ in self._steps:
                pass

    def build_steps(self):
        return self._steps

    def _build(self, dialog):
        self.pending = None
        self.rows = ()
        self.show_original = False
        self.check_display = None
        self.banner = Banner(READY, '', closable=True)
        self.banner.hide()
        self.banner.closed.connect(dialog.fit_steps)
        yield
        self.tabs = TabStrip()
        yield
        self.table = TableWidget(0, 3, fill=0, key='pdf-audit-ocr-results')
        self.table.setHorizontalHeaderLabels((RunResultTexts.tr("Result file"), RunResultTexts.tr("Result"), RunResultTexts.tr("Filing")))
        self.table.setSelectionBehavior(self.table.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(self.table.SelectionMode.SingleSelection)
        self.table.setEditTriggers(self.table.EditTrigger.NoEditTriggers)
        yield
        self.folder = Button(RunResultTexts.tr("Show in folder"))
        self.open = Button(RunResultTexts.tr("Open"))
        self.original = Button(RunResultTexts.tr("Show original"))
        self.folder.clicked.connect(lambda: self.open_file(folder=True))
        self.open.clicked.connect(self.open_file)
        self.original.clicked.connect(self.toggle_original)
        yield
        self.tabs.add(check_caption(0), dialog.table,
                      (dialog.mark_selected, dialog.unmark, dialog.mark_all))
        yield
        self.tabs.add(RunResultTexts.tr("OCR results"), self.table, (self.folder, self.open, self.original))
        yield
        self.tabs.setTabEnabled(1, False)
        self.tabs.currentChanged.connect(self.page_changed)
        self.table.itemSelectionChanged.connect(self.select_row)

    def active(self):
        return self.tabs.currentIndex() == 1

    def update_check_count(self):
        caption = check_caption(self.dialog.proxy.rowCount())
        if self.tabs.tabText(0) != caption:
            self.tabs.setTabText(0, caption)

    def begin(self):
        self.pending = []

    def collect(self, result):
        if self.pending is not None:
            self.pending.append(result)

    def finish(self):
        if self.pending is None:
            return
        self.rows, self.pending = tuple(self.pending), None
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.rows))
        from .kit import icons
        config = self.dialog.current_config()
        accounts = {account.id: account for account in config.accounts}
        for index, result in enumerate(self.rows):
            filename = result.output or result.source
            for column, text in enumerate((Path(filename).name, result_label(result), placement_label(result))):
                item = QTableWidgetItem(text)
                item.setToolTip(ocr_message(result) if column == 1 else filename if column == 0 else text)
                self.table.setItem(index, column, item)
            if account := accounts.get(result.account_id):
                name = self.table.item(index, 0)
                name.setIcon(icons.account_dot(account.color, self.table))
                name.setToolTip(' · '.join((filename, account.name)))
            if result.status in {'created', 'replaced', 'error'}:
                self.table.item(index, 1).setData(STATE_ROLE, 'error' if result.status == 'error' else 'ready')
            # Results saved before the reason key existed hold only the German message.
            if result.reason == 'certificate' or LEGACY_CERTIFICATE in result.message:
                self.table.item(index, 1).setToolTip(
                    RunResultTexts.tr("Certificate encryption is not supported. A PDF printer creates the pages again."))
        self.tabs.setTabText(1, RunResultTexts.tr("OCR results · last run (%1)").replace('%1', str(len(self.rows))))
        self.tabs.setTabEnabled(1, True)
        success = sum(result.status in {'created', 'replaced'} for result in self.rows)
        skipped = sum(result.status == 'skipped' for result in self.rows)
        errors = len(self.rows) - success - skipped
        if errors:
            #: %1 processed, %2 skipped, %3 is a text such as "2 errors".
            text = (RunResultTexts.tr("OCR complete: %Ln PDF(s) · %1 processed · %2 skipped · %3. Select a row to check the result in the preview.",
                                      "", len(self.rows)).replace('%3', RunResultTexts.tr("%Ln error(s)", "", errors)))
        else:
            #: %1 processed, %2 skipped.
            text = RunResultTexts.tr("OCR complete: %Ln PDF(s) · %1 processed · %2 skipped. Select a row to check the result in the preview.",
                                     "", len(self.rows))
        text = text.replace('%2', number(skipped)).replace('%1', number(success))
        self.banner.set_text(ERROR if errors else READY, text)
        self.banner.show()
        self.dialog.open_section(1)
        self.tabs.setCurrentIndex(1)
        if self.rows:
            first = next((index for index, result in enumerate(self.rows) if result.output), 0)
            self.table.selectRow(first)
        else:
            self.show_preview()
        self.dialog.fit_steps()

    def selected(self):
        rows = self.table.selectionModel().selectedRows()
        return self.rows[rows[0].row()] if rows and rows[0].row() < len(self.rows) else None

    def source_path(self, result):
        return result.backup if result.status == 'replaced' else result.source

    def page_changed(self, index):
        display = self.dialog.page_preview.preview.pdf_display
        if index == 1:
            self.check_display = display.currentIndex()
            self.show_preview()
        else:
            if self.check_display is not None:
                display.setCurrentIndex(self.check_display)
            self.dialog.show_details()
        self.dialog.fit_steps()

    def select_row(self):
        self.show_original = False
        if self.active():
            self.show_preview()

    def toggle_original(self):
        self.show_original = not self.show_original
        self.show_preview()

    def show_preview(self):
        result = self.selected()
        output = result.output if result else ''
        alternative = self.source_path(result) if output else ''
        for button in (self.open, self.folder):
            set_enabled(button, bool(output), RunResultTexts.tr("There is no result file for this row."))
        set_enabled(self.original, bool(alternative), RunResultTexts.tr("There is no separate original file for this row."))
        self.original.setText(RunResultTexts.tr("Show result") if self.show_original else RunResultTexts.tr("Show original"))
        preview = self.dialog.page_preview
        if not output:
            # Without a result file show the original, so it stays visible
            # why nothing was created (Windows check 0.42.0).
            original = next((row for row in self.dialog.model.rows if result and row.path == result.source), None)
            preview.show_result(original)
            return
        source = next((row for row in self.dialog.model.rows if row.path == result.source),
                      PdfResult(result.source, 'text', result.pages))
        if self.show_original:
            source = replace(source, path=alternative)
        else:
            source = PdfResult(output, 'text', result.pages or source.pages)
        preview.show_result(source, first_page=min(result.processed_pages, default=1),
                            processed=result.processed_pages)
        preview.preview.pdf_display.setCurrentIndex(1)

    def open_file(self, checked=False, *, folder=False):
        from .. import external

        result = self.selected()
        if not result or not result.output:
            return
        try:
            if folder:
                external.reveal((result.output,))
            else:
                external.open_file(result.output)
        except (ConfigurationError, OSError, AttributeError):
            self.dialog.status.setText(RunResultTexts.tr("The result file or its folder could not be opened."))
