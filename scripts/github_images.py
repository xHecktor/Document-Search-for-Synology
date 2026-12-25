"""Images for the GitHub page from invented example data (no NAS, no real files).

Usage: QT_QPA_PLATFORM=offscreen python scripts/github_images.py <output folder>
Only the language menu in both languages: --language-menu <output folder>
"""
import io
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from document_search.config.settings import Config, SettingsStore
from document_search.preview.reader import Preview
from document_search.search.models import SearchHit, SearchPage
from document_search.search.service import SearchResults
from document_search.ui.demo import DemoService
from document_search.ui.main_window import MainWindow
from document_search.ui.theme import apply_application_style

WIDTH, HEIGHT = 1600, 900

# Invented files; names, companies and places are made up.
FILES = (
    ('Rechnung Elektro Sonnenschein 2026-0417.pdf', '/home/Drive/Haus/Rechnungen', 'pdf', 184_320, '2026-04-17'),
    ('Rechnung Fahrradwerkstatt Kettenblatt.pdf', '/home/Drive/Fahrrad', 'pdf', 96_256, '2026-06-02'),
    ('Beispielrechnungen Tabelle.xlsx', '/home/Drive/Finanzen', 'xlsx', 41_984, '2026-01-11'),
    ('Handwerkerrechnung Badsanierung.pdf', '/home/Drive/Haus/Bad', 'pdf', 1_245_184, '2025-11-28'),
    ('Rechnung Gartenbau Grünzeit.pdf', '/home/Drive/Haus/Garten', 'pdf', 210_944, '2026-05-09'),
    ('Stromabrechnung 2025 mit Rechnung.pdf', '/home/Drive/Haus/Energie', 'pdf', 362_496, '2026-02-03'),
    ('Rechnung Ferienwohnung Seeblick.pdf', '/home/Drive/Urlaub/2026', 'pdf', 158_720, '2026-07-21'),
    ('Rechnungsvorlage Verein.docx', '/home/Drive/Verein', 'docx', 27_648, '2025-09-14'),
    ('Kassenbon Rechnung Baumarkt.jpg', '/home/Photos/Belege', 'jpg', 2_621_440, '2026-03-30'),
    ('Rechnung Tierarzt Pfotenglück.pdf', '/home/Drive/Haustier', 'pdf', 88_064, '2026-08-12'),
    ('Rechnungsnummern Kreis.csv', '/home/Drive/Verein', 'csv', 6_144, '2026-02-19'),
    ('Rechnung Heizungswartung.pdf', '/home/Drive/Haus/Heizung', 'pdf', 133_120, '2025-10-06'),
)


class ExampleService(DemoService):
    def search(self, keyword, mode, offset, cancelled, *, size=None, filters=None, query_id=None, query_serial=None):
        size = self.config.page_size if size is None else size
        rows = FILES[offset:offset + size]
        hits = tuple(SearchHit(name, f'{folder}/{name}', '', False, extension, length, modified)
                     for name, folder, extension, length, modified in rows)
        return SearchResults(SearchPage(hits, len(FILES), offset, size), (None,) * len(hits), keyword, mode)

    def preview(self, hit, cancelled):
        return Preview('pdf', invoice_pdf())


def invoice_pdf(count=1):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    data = io.BytesIO()
    page = canvas.Canvas(data, pagesize=A4)
    width, height = A4
    page.setFont('Helvetica-Bold', 16)
    page.drawString(20 * mm, height - 30 * mm, 'Elektro Sonnenschein')
    page.setFont('Helvetica', 9)
    page.drawString(20 * mm, height - 36 * mm, 'Beispielweg 7 · 12345 Musterstadt · Beispieldaten')
    page.setFont('Helvetica-Bold', 13)
    page.drawString(20 * mm, height - 60 * mm, 'Rechnung Nr. 2026-0417')
    page.setFont('Helvetica', 10)
    page.drawString(20 * mm, height - 68 * mm, 'Rechnungsdatum: 17.04.2026    Leistungsdatum: 14.04.2026')
    rows = (('Pos.', 'Leistung', 'Menge', 'Betrag'),
            ('1', 'Austausch Unterverteilung Küche', '1', '412,00 €'),
            ('2', 'Steckdosen Arbeitsplatte (Doppel)', '4', '196,00 €'),
            ('3', 'Fehlerstromschutzschalter prüfen', '1', '58,00 €'),
            ('4', 'Anfahrt', '1', '35,00 €'))
    y = height - 85 * mm
    for number, (pos, text, amount, price) in enumerate(rows):
        page.setFont('Helvetica-Bold' if number == 0 else 'Helvetica', 10)
        page.drawString(20 * mm, y, pos)
        page.drawString(35 * mm, y, text)
        page.drawRightString(150 * mm, y, amount)
        page.drawRightString(190 * mm, y, price)
        y -= 8 * mm
    page.line(20 * mm, y + 4 * mm, 190 * mm, y + 4 * mm)
    page.setFont('Helvetica', 10)
    for label, value in (('Netto', '701,00 €'), ('USt. 19 %', '133,19 €')):
        page.drawString(120 * mm, y - 2 * mm, label)
        page.drawRightString(190 * mm, y - 2 * mm, value)
        y -= 7 * mm
    page.setFont('Helvetica-Bold', 11)
    page.drawString(120 * mm, y - 2 * mm, 'Rechnungsbetrag')
    page.drawRightString(190 * mm, y - 2 * mm, '834,19 €')
    page.setFont('Helvetica', 9)
    page.drawString(20 * mm, 40 * mm, 'Zahlbar innerhalb von 14 Tagen ohne Abzug. Diese Rechnung ist ein erfundenes Beispiel.')
    page.showPage()
    for number in range(2, count + 1):
        page.setFont('Helvetica', 11)
        page.drawString(20 * mm, height - 30 * mm, f'Seite {number}: eingescanntes Beispiel ohne Textebene')
        page.showPage()
    page.save()
    return data.getvalue()


def document_pdf(title, count):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    data = io.BytesIO()
    page = canvas.Canvas(data, pagesize=A4)
    width, height = A4
    lines = ('Zwischen Max Mustermann, Beispielweg 3, 12345 Musterstadt (Verkäufer)',
             'und Erika Beispiel, Musterallee 9, 12345 Musterstadt (Käuferin)',
             'wird folgender Vertrag geschlossen.', '',
             '§ 1 Gegenstand', 'Verkauft wird ein Personenkraftwagen, Erstzulassung 2019, 84.000 km.', '',
             '§ 2 Kaufpreis', 'Der Kaufpreis beträgt 12.500 Euro und ist bei Übergabe fällig.', '',
             '§ 3 Gewährleistung', 'Das Fahrzeug wird unter Ausschluss der Sachmängelhaftung verkauft.', '',
             'Dieses Dokument ist ein erfundenes Beispiel.')
    for number in range(1, count + 1):
        page.setFont('Helvetica-Bold', 15)
        page.drawString(20 * mm, height - 30 * mm, title if number == 1 else f'{title} · Seite {number}')
        page.setFont('Helvetica', 10)
        y = height - 45 * mm
        for line in lines:
            page.drawString(20 * mm, y, line)
            y -= 6 * mm
        page.line(20 * mm, 50 * mm, 80 * mm, 50 * mm)
        page.line(120 * mm, 50 * mm, 180 * mm, 50 * mm)
        page.setFont('Helvetica', 8)
        page.drawString(20 * mm, 45 * mm, 'Ort, Datum, Unterschrift Verkäufer')
        page.drawString(120 * mm, 45 * mm, 'Ort, Datum, Unterschrift Käuferin')
        page.showPage()
    page.save()
    return data.getvalue()


def settle(app, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)


def main(output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)

    class Screen:
        def availableGeometry(self):
            return QRect(0, 0, WIDTH, HEIGHT)

    with tempfile.TemporaryDirectory() as directory:
        config = Config(result_view='compact', preview_information='tabs')
        with patch.object(QApplication, 'primaryScreen', return_value=Screen()):
            window = MainWindow(config, SettingsStore(Path(directory) / 'settings.json'),
                                service=ExampleService(config), demo=True)
        window.resize(WIDTH, HEIGHT)
        window.show()
        window.search_input.setText('Rechnung')
        window.start_search()
        deadline = time.monotonic() + 5
        while (window.jobs or window.prefetch_pending) and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.005)
        from PySide6.QtWidgets import QSplitter
        outer, inner = [splitter for splitter in window.findChildren(QSplitter) if splitter.sizes()][:2]
        outer.setSizes([250, WIDTH - 250])
        inner.setSizes([760, WIDTH - 250 - 760])
        window.table.setCurrentIndex(window.proxy.index(0, 0))
        settle(app, 1.5)
        window.grab().save(str(output / 'main-window.png'))
        audit_window(app, Path(directory), output, window.config)
        settings_window(app, window, output)
        setup_window(app, window, output)
        return window, app


def language_menu(output):
    """The Help menu with the open language submenu above the main window, English and German."""
    from PySide6.QtCore import QPoint, QSettings
    from PySide6.QtGui import QPixmap

    from document_search.i18n import using_language

    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    for language in ('en', 'de'):
        with using_language(app, language), tempfile.TemporaryDirectory() as directory:
            config = Config(ui_language=language)
            layout = QSettings(str(Path(directory) / 'layout.ini'), QSettings.Format.IniFormat)
            layout.setValue('preview_visible', False)
            window = MainWindow(config, SettingsStore(Path(directory) / 'settings.json'),
                                service=ExampleService(config), demo=True, layout_settings=layout)
            window.resize(720, 600)
            window.show()
            window.search_input.setText('Rechnung')
            window.start_search()
            settle(app, 1.5)
            menu, submenu = window.application_menus[-1], window.language_menu
            bar = window.application_menu_bar
            menu.popup(bar.mapToGlobal(bar.actionGeometry(menu.menuAction()).bottomLeft()))
            menu.setActiveAction(submenu.menuAction())
            submenu.popup(menu.mapToGlobal(menu.actionGeometry(submenu.menuAction()).topRight()))
            settle(app, 0.3)
            # Twice the resolution, independent of the scale factor of the screen.
            image = QPixmap(2 * window.width(), 2 * 330)
            image.setDevicePixelRatio(2)
            for widget in (window, menu, submenu):
                widget.render(image, window.mapFromGlobal(widget.mapToGlobal(QPoint(0, 0))))
            image.save(str(output / f'language-menu-{language}.png'))
            submenu.hide()
            menu.hide()
            window.close()
            settle(app, 1.0)


def show(app, widget, size, target):
    widget.resize(*size)
    widget.show()
    settle(app, 1.0)
    widget.grab().save(str(target))
    widget.hide()


def audit_window(app, directory, output, config):
    from PySide6.QtCore import QSettings
    from document_search.pdf_audit.analyzer import PdfResult
    from document_search.ui.pdf_audit_dialog import PdfAuditDialog
    folder = directory / 'Scans'
    folder.mkdir()
    rows = (('Kaufvertrag Gebrauchtwagen.pdf', 'none', 3, (1, 2, 3)),
            ('Mietvertrag Wohnung Beispielstraße.pdf', 'partial', 12, (4, 5)),
            ('Rechnung Elektro Sonnenschein 2026-0417.pdf', 'text', 1, ()),
            ('Garantiekarte Waschmaschine.pdf', 'none', 1, (1,)),
            ('Zeugnis Grundschule (Beispiel).pdf', 'none', 2, (1, 2)),
            ('Bedienungsanleitung Rasenmäher.pdf', 'text', 48, ()),
            ('Versicherungsschein Hausrat.pdf', 'partial', 6, (6,)))
    settings = QSettings(str(directory / 'layout.ini'), QSettings.Format.IniFormat)
    dialog = PdfAuditDialog(directory / 'audit.sqlite', settings, config=config)
    for name, status, pages, missing in rows:
        path = folder / name
        path.write_bytes(invoice_pdf() if name.startswith('Rechnung') else document_pdf(name[:-4], min(pages, 3)))
        dialog.model.add(PdfResult(str(path), status, pages=pages, no_text=missing, image_pages=missing))
    dialog.filters.choose('status', 'all')
    dialog.roots.addItem(r'D:\Beispiele\Scans')
    from document_search.ui.pdf_audit_marks import FILE_COLUMN
    dialog.resize(1440, 900)
    dialog.show()
    settle(app, 0.5)
    for row in range(dialog.proxy.rowCount()):
        if dialog.proxy.index(row, FILE_COLUMN).data().startswith('Kaufvertrag'):
            dialog.table.setCurrentIndex(dialog.proxy.index(row, FILE_COLUMN))
    dialog.show_details()
    settle(app, 1.0)
    from document_search.ui.kit import Section
    from document_search.ui.preview.toolbar import PdfDisplay
    for section in dialog.findChildren(Section):
        if section.collapsible and section.title_label.text().startswith(('PDF-Dateien', 'OCR')):
            section.set_expanded(False)
    for display in dialog.findChildren(PdfDisplay):
        display.setCurrentIndex(0)
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QSplitter
    from document_search.ui.preview_pane import PreviewPane
    panes = dialog.findChildren(PreviewPane)
    for splitter in dialog.findChildren(QSplitter):
        if splitter.orientation() == Qt.Orientation.Vertical and len(splitter.sizes()) == 2 \
                and any(pane.isAncestorOf(splitter) for pane in panes):
            total = sum(splitter.sizes())
            splitter.setSizes([total, 0])
    settle(app, 2.0)
    show(app, dialog, (1440, 900), output / 'pdf-check.png')
    dialog.close()


def settings_window(app, window, output):
    from document_search.ui.dialogs import SettingsDialog
    dialog = SettingsDialog(window.config, window)
    dialog.tabs.set_page('files')
    show(app, dialog, (1200, 900), output / 'settings-files.png')
    dialog.close()


def setup_window(app, window, output):
    from document_search.ui.setup_assistant import SetupAssistant
    dialog = SetupAssistant(window, inspect_only=True)
    dialog.url.setText('https://nas.example:5001')
    dialog.username.setText('erika')
    show(app, dialog, (1100, 520), output / 'setup-assistant.png')
    dialog.close()


if __name__ == '__main__':
    if sys.argv[1:2] == ['--language-menu']:
        language_menu(sys.argv[2] if len(sys.argv) > 2 else 'github-images')
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else 'github-images')
