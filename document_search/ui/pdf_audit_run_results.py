"""OCR run results share the inspection workspace and its preview."""
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTableWidgetItem

from ..errors import ConfigurationError
from ..pdf_audit.analyzer import PdfResult
from .kit import Banner, Button, STATE_ROLE, TabStrip, TableWidget
from .theme import set_enabled


def result_label(result):
    if result.status == 'error':
        return 'Fehler: ' + result.message
    if result.status in {'created', 'replaced'} and result.processed_pages:
        overlay, rebuilt, flattened = len(result.overlay_pages), len(result.rebuilt_pages), len(result.flattened_pages)
        ordinary = len(set(result.processed_pages) - set(result.overlay_pages) - set(result.rebuilt_pages) - set(result.flattened_pages) - set(result.repaired_pages))
        parts = [
            f'{phrase} ({count} {"Seite" if count == 1 else "Seiten"})'
            for phrase, count in (('Unlesbaren Text überlagert', overlay), ('Seiten neu aufgebaut', rebuilt),
                                  ('Text ergänzt', ordinary), ('Formularwerte übernommen', flattened)) if count
        ]
        if result.repaired_pages:
            repaired = 'Zeichenzuordnung repariert auf: ' + ', '.join(map(str, result.repaired_pages))
            if result.overlay_pages:
                repaired = 'Gemischt · ' + repaired + ' · Textebene auf: ' + ', '.join(map(str, result.overlay_pages))
            parts.insert(0, repaired)
        if result.engine:
            parts.append(result.engine.replace('paddleocr', 'PaddleOCR').replace('tesseract', 'Tesseract'))
        if result.weak_pages:
            parts.append('Kaum Text auf: ' + ', '.join(map(str, result.weak_pages)))
        if result.reduced_pages:
            parts.append('mit verringerter Auflösung')
        if result.skipped_unreadable:
            parts.append('Übersprungen: Text nicht lesbar, Tesseract mit Textebene nicht verfügbar')
        return ' · '.join(parts)
    if result.reason == 'searchable' or result.message.startswith('Übersprungen: bereits durchsuchbar'):
        return 'Übersprungen: bereits durchsuchbar'
    return result.message


def placement_label(result):
    if not result.output:
        return 'keine Datei'
    if result.status == 'replaced':
        return 'Original ersetzt'
    if result.placement:
        return {'adjacent': 'neben Original', 'subfolder': 'Unterordner',
                'folder': 'Eigener Ordner'}.get(result.placement, '')
    return 'neben Original' if Path(result.output).parent == Path(result.source).parent else 'Unterordner'


class RunResults:
    def __init__(self, dialog):
        self.dialog = dialog
        self.pending = None
        self.rows = ()
        self.show_original = False
        self.check_display = None
        self.banner = Banner('ready', '', closable=True)
        self.banner.hide()
        self.banner.closed.connect(dialog.fit_steps)
        self.tabs = TabStrip()
        self.table = TableWidget(0, 3, fill=0, key='pdf-audit-ocr-results')
        self.table.setHorizontalHeaderLabels(('Ergebnisdatei', 'Ergebnis', 'Ablage'))
        self.table.setSelectionBehavior(self.table.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(self.table.SelectionMode.SingleSelection)
        self.table.setEditTriggers(self.table.EditTrigger.NoEditTriggers)
        self.folder = Button('Im Ordner zeigen')
        self.open = Button('Öffnen')
        self.original = Button('Original zeigen')
        self.folder.clicked.connect(lambda: self.open_file(folder=True))
        self.open.clicked.connect(self.open_file)
        self.original.clicked.connect(self.toggle_original)
        self.tabs.add('Prüfergebnisse (0)', dialog.table,
                      (dialog.mark_selected, dialog.unmark, dialog.mark_all))
        self.tabs.add('OCR-Ergebnisse', self.table, (self.folder, self.open, self.original))
        self.tabs.setTabEnabled(1, False)
        self.tabs.currentChanged.connect(self.page_changed)
        self.table.itemSelectionChanged.connect(self.select_row)

    def active(self):
        return self.tabs.currentIndex() == 1

    def update_check_count(self):
        caption = f'Prüfergebnisse ({self.dialog.proxy.rowCount()})'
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
                item.setToolTip(result.message if column == 1 else filename if column == 0 else text)
                self.table.setItem(index, column, item)
            if account := accounts.get(result.account_id):
                name = self.table.item(index, 0)
                name.setIcon(icons.account_dot(account.color, self.table))
                name.setToolTip(f'{filename} · {account.name}')
            if result.status in {'created', 'replaced', 'error'}:
                self.table.item(index, 1).setData(STATE_ROLE, 'error' if result.status == 'error' else 'ready')
            if result.reason == 'certificate' or 'Zertifikatsverschlüsselung' in result.message:
                self.table.item(index, 1).setToolTip(
                    'Zertifikatsverschlüsselung wird nicht unterstützt. Ein PDF-Drucker erzeugt die Seiten neu.')
        self.tabs.setTabText(1, f'OCR-Ergebnisse · letzter Lauf ({len(self.rows)})')
        self.tabs.setTabEnabled(1, True)
        success = sum(result.status in {'created', 'replaced'} for result in self.rows)
        skipped = sum(result.status == 'skipped' for result in self.rows)
        errors = len(self.rows) - success - skipped
        text = f'OCR abgeschlossen: {len(self.rows)} PDFs · {success} bearbeitet · {skipped} übersprungen'
        if errors:
            text += f' · {errors} Fehler'
        self.banner.set_text('error' if errors else 'ready', text + '. Zeile wählen, um das Ergebnis in der Vorschau zu prüfen.')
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
            set_enabled(button, bool(output), 'Zu dieser Zeile gibt es keine Ergebnisdatei.')
        set_enabled(self.original, bool(alternative), 'Zu dieser Zeile gibt es keine separate Originaldatei.')
        self.original.setText('Ergebnis zeigen' if self.show_original else 'Original zeigen')
        preview = self.dialog.page_preview
        if not output:
            # Ohne Ergebnisdatei das Original zeigen, damit sichtbar bleibt,
            # warum nichts entstanden ist (Windows-Prüfung 0.42.0).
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
            self.dialog.status.setText('Die Ergebnisdatei oder ihr Ordner konnte nicht geöffnet werden.')
