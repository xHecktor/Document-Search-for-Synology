"""Images for the GitHub page and the manual from invented example data (no NAS, no real files).

Usage: QT_QPA_PLATFORM=offscreen python scripts/github_images.py docs/images
Writes one folder per language (``en``, ``de``), each made by its own process, so that dates follow the language too.
One language only: --language en docs/images/en
Only the language menu in both languages: --language-menu <output folder>
Only the map, on Windows with a real screen (WebView2, tiles from OpenStreetMap): --map docs/images
"""
import io
import os
import subprocess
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
FILES_DE = (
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
FILES_EN = (
    ('Invoice electrician kitchen 2026-0417.pdf', '/home/Drive/House/Invoices', 'pdf', 184_320, '2026-04-17'),
    ('Invoice bicycle repair.pdf', '/home/Drive/Bicycle', 'pdf', 96_256, '2026-06-02'),
    ('Example invoices table.xlsx', '/home/Drive/Finance', 'xlsx', 41_984, '2026-01-11'),
    ('Invoice bathroom renovation.pdf', '/home/Drive/House/Bathroom', 'pdf', 1_245_184, '2025-11-28'),
    ('Invoice garden work.pdf', '/home/Drive/House/Garden', 'pdf', 210_944, '2026-05-09'),
    ('Electricity 2025 with invoice.pdf', '/home/Drive/House/Energy', 'pdf', 362_496, '2026-02-03'),
    ('Invoice holiday apartment.pdf', '/home/Drive/Holiday/2026', 'pdf', 158_720, '2026-07-21'),
    ('Invoice template club.docx', '/home/Drive/Club', 'docx', 27_648, '2025-09-14'),
    ('Receipt invoice tools.jpg', '/home/Photos/Receipts', 'jpg', 2_621_440, '2026-03-30'),
    ('Invoice veterinarian.pdf', '/home/Drive/Pets', 'pdf', 88_064, '2026-08-12'),
    ('Invoice numbers.csv', '/home/Drive/Club', 'csv', 6_144, '2026-02-19'),
    ('Invoice heating maintenance.pdf', '/home/Drive/House/Heating', 'pdf', 133_120, '2025-10-06'),
)

INVOICE_DE = dict(
    company='Elektro Sonnenschein', address='Beispielweg 7 · 12345 Musterstadt · Beispieldaten',
    title='Rechnung Nr. 2026-0417', dates='Rechnungsdatum: 17.04.2026    Leistungsdatum: 14.04.2026',
    rows=(('Pos.', 'Leistung', 'Menge', 'Betrag'), ('1', 'Austausch Unterverteilung Küche', '1', '412,00 €'),
          ('2', 'Steckdosen Arbeitsplatte (Doppel)', '4', '196,00 €'),
          ('3', 'Fehlerstromschutzschalter prüfen', '1', '58,00 €'), ('4', 'Anfahrt', '1', '35,00 €')),
    sums=(('Netto', '701,00 €'), ('USt. 19 %', '133,19 €')), total=('Rechnungsbetrag', '834,19 €'),
    note='Zahlbar innerhalb von 14 Tagen ohne Abzug. Diese Rechnung ist ein erfundenes Beispiel.')
INVOICE_EN = dict(
    company='Example Electrician', address='7 Example Street · Example Town · sample data',
    title='Invoice no. 2026-0417', dates='Invoice date: 17 April 2026    Date of work: 14 April 2026',
    rows=(('No.', 'Work', 'Quantity', 'Amount'), ('1', 'Replace the kitchen fuse box', '1', '€412.00'),
          ('2', 'Double sockets for the worktop', '4', '€196.00'),
          ('3', 'Test the circuit breaker', '1', '€58.00'), ('4', 'Travel', '1', '€35.00')),
    sums=(('Net', '€701.00'), ('VAT 19 %', '€133.19')), total=('Invoice total', '€834.19'),
    note='Payable within 14 days. This invoice is an invented example.')

CONTRACT_DE = dict(
    lines=('Zwischen Max Mustermann, Beispielweg 3, 12345 Musterstadt (Verkäufer)',
           'und Erika Beispiel, Musterallee 9, 12345 Musterstadt (Käuferin)',
           'wird folgender Vertrag geschlossen.', '',
           '§ 1 Gegenstand', 'Verkauft wird ein Personenkraftwagen, Erstzulassung 2019, 84.000 km.', '',
           '§ 2 Kaufpreis', 'Der Kaufpreis beträgt 12.500 Euro und ist bei Übergabe fällig.', '',
           '§ 3 Gewährleistung', 'Das Fahrzeug wird unter Ausschluss der Sachmängelhaftung verkauft.', '',
           'Dieses Dokument ist ein erfundenes Beispiel.'),
    page='Seite', left='Ort, Datum, Unterschrift Verkäufer', right='Ort, Datum, Unterschrift Käuferin')
CONTRACT_EN = dict(
    lines=('Between Max Example, 3 Example Street, Example Town (seller)',
           'and Erika Example, 9 Example Road, Example Town (buyer)',
           'the following contract is concluded.', '',
           '1. Subject', 'The seller sells a used car, first registered in 2019, 84,000 km.', '',
           '2. Price', 'The price is 12,500 euros, payable on handover.', '',
           '3. Warranty', 'The car is sold as seen, without any warranty.', '',
           'This document is an invented example.'),
    page='Page', left='Place, date, signature of the seller', right='Place, date, signature of the buyer')

# Scans for the PDF check: file name, result, pages, pages without text.
SCANS_DE = (('Kaufvertrag Gebrauchtwagen.pdf', 'none', 3, (1, 2, 3)),
            ('Mietvertrag Wohnung Beispielstraße.pdf', 'partial', 12, (4, 5)),
            ('Rechnung Elektro Sonnenschein 2026-0417.pdf', 'text', 1, ()),
            ('Garantiekarte Waschmaschine.pdf', 'none', 1, (1,)),
            ('Zeugnis Grundschule (Beispiel).pdf', 'none', 2, (1, 2)),
            ('Bedienungsanleitung Rasenmäher.pdf', 'text', 48, ()),
            ('Versicherungsschein Hausrat.pdf', 'partial', 6, (6,)))
SCANS_EN = (('Contract used car.pdf', 'none', 3, (1, 2, 3)),
            ('Lease contract apartment.pdf', 'partial', 12, (4, 5)),
            ('Invoice electrician kitchen 2026-0417.pdf', 'text', 1, ()),
            ('Warranty card washing machine.pdf', 'none', 1, (1,)),
            ('School report (example).pdf', 'none', 2, (1, 2)),
            ('Manual lawn mower.pdf', 'text', 48, ()),
            ('Household insurance.pdf', 'partial', 6, (6,)))

SETS = {
    'de': dict(word='Rechnung', files=FILES_DE, invoice=INVOICE_DE, contract=CONTRACT_DE, scans=SCANS_DE,
               folder=r'D:\Beispiele\Scans', inbox=r'D:\Beispiele\Hotfolder', outbox=r'D:\Beispiele\Hotfolder Ausgabe',
               task='Archiv', author='Beispiel', saved=('Rechnungen 2026', 'Verträge Haus'),
               users=('erika', 'max'), accounts=('Privat', 'Verein'), locale='de_DE.UTF-8'),
    'en': dict(word='Invoice', files=FILES_EN, invoice=INVOICE_EN, contract=CONTRACT_EN, scans=SCANS_EN,
               folder=r'D:\Examples\Scans', inbox=r'D:\Examples\Hotfolder', outbox=r'D:\Examples\Hotfolder output',
               task='Archive', author='Example', saved=('Invoices 2026', 'Contracts house'),
               users=('erika', 'max'), accounts=('Home', 'Club'), locale='en_GB.UTF-8'),
}
DATA = SETS['de']


class ExampleService(DemoService):
    def search(self, keyword, mode, offset, cancelled, *, size=None, filters=None, query_id=None, query_serial=None):
        size = self.config.page_size if size is None else size
        rows = DATA['files'][offset:offset + size]
        hits = tuple(SearchHit(name, f'{folder}/{name}', '', False, extension, length, modified)
                     for name, folder, extension, length, modified in rows)
        return SearchResults(SearchPage(hits, len(DATA['files']), offset, size), (None,) * len(hits), keyword, mode)

    def preview(self, hit, cancelled):
        return Preview('pdf', invoice_pdf())


def new_page():
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    data = io.BytesIO()
    return data, canvas.Canvas(data, pagesize=A4), A4


def invoice_pdf():
    from reportlab.lib.units import mm
    texts = DATA['invoice']
    data, page, (_, height) = new_page()
    page.setFont('Helvetica-Bold', 16)
    page.drawString(20 * mm, height - 30 * mm, texts['company'])
    page.setFont('Helvetica', 9)
    page.drawString(20 * mm, height - 36 * mm, texts['address'])
    page.setFont('Helvetica-Bold', 13)
    page.drawString(20 * mm, height - 60 * mm, texts['title'])
    page.setFont('Helvetica', 10)
    page.drawString(20 * mm, height - 68 * mm, texts['dates'])
    y = height - 85 * mm
    for number, (pos, text, amount, price) in enumerate(texts['rows']):
        page.setFont('Helvetica-Bold' if number == 0 else 'Helvetica', 10)
        page.drawString(20 * mm, y, pos)
        page.drawString(35 * mm, y, text)
        page.drawRightString(150 * mm, y, amount)
        page.drawRightString(190 * mm, y, price)
        y -= 8 * mm
    page.line(20 * mm, y + 4 * mm, 190 * mm, y + 4 * mm)
    page.setFont('Helvetica', 10)
    for label, value in texts['sums']:
        page.drawString(120 * mm, y - 2 * mm, label)
        page.drawRightString(190 * mm, y - 2 * mm, value)
        y -= 7 * mm
    page.setFont('Helvetica-Bold', 11)
    page.drawString(120 * mm, y - 2 * mm, texts['total'][0])
    page.drawRightString(190 * mm, y - 2 * mm, texts['total'][1])
    page.setFont('Helvetica', 9)
    page.drawString(20 * mm, 40 * mm, texts['note'])
    page.showPage()
    page.save()
    return data.getvalue()


def document_pdf(title, count, *, scans=()):
    """A contract; with page pictures in ``scans`` the text lies invisibly above them, like after OCR."""
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    texts = DATA['contract']
    data, page, (width, height) = new_page()

    def write(x, y, text, font, size):
        line = page.beginText(x, y)
        line.setFont(font, size)
        line.setTextRenderMode(3 if scans else 0)
        line.textOut(text)
        page.drawText(line)

    for number in range(1, count + 1):
        if scans:
            page.drawImage(ImageReader(io.BytesIO(scans[number - 1])), 0, 0, width, height)
        else:
            page.line(20 * mm, 50 * mm, 80 * mm, 50 * mm)
            page.line(120 * mm, 50 * mm, 180 * mm, 50 * mm)
        heading = title if number == 1 else f'{title} · {texts["page"]} {number}'
        write(20 * mm, height - 30 * mm, heading, 'Helvetica-Bold', 15)
        for index, line in enumerate(texts['lines']):
            write(20 * mm, height - (45 + 6 * index) * mm, line, 'Helvetica', 10)
        write(20 * mm, 45 * mm, texts['left'], 'Helvetica', 8)
        write(120 * mm, 45 * mm, texts['right'], 'Helvetica', 8)
        page.showPage()
    page.save()
    return data.getvalue()


def page_pictures(pdf):
    """Every page as a slightly tinted picture, as a scanner delivers it."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtPdf import QPdfDocument
    source = QBuffer()
    source.setData(QByteArray(pdf))
    source.open(QIODevice.OpenModeFlag.ReadOnly)
    document = QPdfDocument()
    document.load(source)
    size = QSize(1240, 1754)
    result = []
    for number in range(document.pageCount()):
        image = QImage(size, QImage.Format.Format_RGB32)
        image.fill(QColor('#f4f1e8'))
        with QPainter(image) as painter:
            painter.drawImage(0, 0, document.render(number, size))
        target = QBuffer()
        target.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(target, 'JPG', 82)
        result.append(bytes(target.data()))
    document.close()
    return result


def scan_pdf(title, count):
    """Pictures only, no text: what a scanner writes."""
    from reportlab.lib.utils import ImageReader
    data, page, size = new_page()
    for picture in page_pictures(document_pdf(title, count)):
        page.drawImage(ImageReader(io.BytesIO(picture)), 0, 0, *size)
        page.showPage()
    page.save()
    return data.getvalue()


def settle(app, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)


def main(output):
    """Both languages, one process each."""
    for language, data in SETS.items():
        environment = {**os.environ, 'LC_ALL': data['locale'], 'LANG': data['locale']}
        subprocess.run([sys.executable, __file__, '--language', language, str(Path(output) / language)],
                       check=True, env=environment)


def one_language(language, output):
    global DATA
    from document_search.i18n import using_language

    DATA = SETS[language]
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    with using_language(app, language):
        pictures(app, language, output)


def pictures(app, language, output):
    class Screen:
        def availableGeometry(self):
            return QRect(0, 0, WIDTH, HEIGHT)

    with tempfile.TemporaryDirectory() as directory:
        config = Config(result_view='compact', preview_information='tabs', ui_language=language)
        with patch.object(QApplication, 'primaryScreen', return_value=Screen()):
            window = MainWindow(config, SettingsStore(Path(directory) / 'settings.json'),
                                service=ExampleService(config), demo=True)
        window.resize(WIDTH, HEIGHT)
        window.show()
        window.search_input.setText(DATA['word'])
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
        search_pictures(app, window, output)
        audit_window(app, Path(directory), output, window.config)
        settings_window(app, window, output)
        word_menu(app, window, Path(directory), output)
        account_pictures(app, Path(directory), output)
        setup_window(app, window, output)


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


# Invented photos at well-known places: name in both languages, latitude, longitude, colors of the drawing.
PHOTOS = (
    ('Hafen Hamburg', 'Hamburg harbour', 53.5436, 9.9666, '#7fb2d9', '#2f5d7c'),
    ('Speicherstadt', 'Warehouse district', 53.5447, 9.9985, '#e0b089', '#7a3b2a'),
    ('Leuchtturm Nordsee', 'Lighthouse North Sea', 54.3750, 8.6450, '#a9d3ee', '#5f8f4e'),
    ('Strand Ostsee', 'Baltic Sea beach', 54.1800, 12.0800, '#9ed0ea', '#e2cf9a'),
    ('Brandenburger Tor', 'Brandenburg Gate', 52.5163, 13.3777, '#c9d9e8', '#b59b6a'),
    ('Tiergarten im Herbst', 'Tiergarten in autumn', 52.5145, 13.3501, '#e9d8a6', '#c9772b'),
    ('Elbufer Dresden', 'Elbe in Dresden', 51.0540, 13.7410, '#f0c9a0', '#4c6b4f'),
    ('Brocken im Harz', 'Brocken in the Harz', 51.7990, 10.6156, '#d5dfe6', '#5b6f63'),
    ('Rhein bei Köln', 'Rhine in Cologne', 50.9413, 6.9583, '#b8cfe0', '#54687a'),
    ('Weinberge Mosel', 'Vineyards Moselle', 49.9150, 7.0700, '#cfe3ef', '#6f9a3d'),
    ('Marienplatz München', 'Marienplatz Munich', 48.1374, 11.5755, '#c5dcef', '#a0785a'),
    ('Englischer Garten', 'English Garden', 48.1642, 11.6056, '#d8ecd0', '#4f8a45'),
    ('Alpsee mit Bergen', 'Alpine lake', 47.5500, 10.7200, '#b5d8f2', '#3f6f8c'),
    ('Bodensee Abend', 'Lake Constance evening', 47.6600, 9.1800, '#f3b98b', '#4a5f8a'),
)


def photo_drawing(hit):
    """A simple landscape in the colors of the invented photo."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF

    row = next(photo for photo in PHOTOS if hit.name.startswith((photo[0], photo[1])))
    number, sky, ground = PHOTOS.index(row), QColor(row[4]), QColor(row[5])
    image = QImage(320, 320, QImage.Format.Format_RGB32)
    image.fill(sky)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#fff4c2'))
        painter.drawEllipse(QPointF(70 + number * 53 % 180, 75), 26, 26)
        for shade, base, peak in ((130, 210, 100 + number * 37 % 120), (100, 250, 230 - number * 29 % 150)):
            painter.setBrush(ground.lighter(shade))
            painter.drawPolygon(QPolygonF([QPointF(-20, 330), QPointF(-20, base), QPointF(peak, base - 90),
                                           QPointF(340, base + 10), QPointF(340, 330)]))
    return image


def map_window(output):
    """The map with invented photos; the native WebView2 window appears only in a picture of the screen."""
    from document_search.ui.photo_map_web import initialize_webview

    initialize_webview()
    app = QApplication.instance() or QApplication([])
    apply_application_style(app)
    from PySide6.QtCore import QSettings, Qt

    from document_search.i18n import using_language
    from document_search.ui import photo_map

    for column, (language, word, folder) in enumerate((('de', 'Urlaub', 'Urlaub'), ('en', 'Holiday', 'Holiday'))):
        class PhotoService(DemoService):
            def search(self, keyword, mode, offset, cancelled, *, size=None, filters=None, query_id=None, query_serial=None):
                hits = tuple(SearchHit(f'{row[column]}.jpg', f'/home/Photos/{folder}/{row[column]}.jpg', '', False, 'jpg',
                                       2_400_000 + 91_000 * number, f'2026-0{number % 9 + 1}-1{number % 9}',
                                       photo_coordinates=(row[2], row[3]))
                             for number, row in enumerate(PHOTOS))[offset:]
                return SearchResults(SearchPage(hits, len(PHOTOS), offset, 50), (None,) * len(hits), keyword, mode)

        with using_language(app, language), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory, \
                patch.object(photo_map, 'load_thumbnail', lambda service, hit, *_: photo_drawing(hit)):
            config = Config(ui_language=language)
            layout = QSettings(str(Path(directory) / 'layout.ini'), QSettings.Format.IniFormat)
            layout.setValue('preview_visible', False)
            window = MainWindow(config, SettingsStore(Path(directory) / 'settings.json'), service=PhotoService(config),
                                demo=True, layout_settings=layout)
            window.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
            window.setGeometry(0, 0, 1440, 900)
            window.show()
            window.search_input.setText(word)
            window.start_search()
            settle(app, 2)
            window.set_result_view('map', save=False)
            view = window.tiles.photo_map
            deadline = time.monotonic() + 60
            while not view.ready and time.monotonic() < deadline:
                settle(app, 0.5)
            print(language, 'ready', view.ready, 'points', len(view.points), 'notice', view.notice.text(), flush=True)
            window.table.setCurrentIndex(window.proxy.index(10, 0))
            settle(app, 2)
            view.fit()
            settle(app, 12)
            target = Path(output) / language
            target.mkdir(parents=True, exist_ok=True)
            print(app.primaryScreen().geometry(), window.geometry(), flush=True)
            app.primaryScreen().grabWindow(0, 0, 0, window.width(), window.height()).save(str(target / 'view-map.png'))
            window.close()
            settle(app, 2)


def show(app, widget, size, target):
    widget.resize(*size)
    widget.show()
    settle(app, 1.0)
    widget.grab().save(str(target))
    widget.hide()


def compose(window, popups, target, size=None):
    """The window with its open popups in one picture."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QPixmap

    image = QPixmap(*(size or (window.width(), window.height())))
    for widget in (window, *popups):
        widget.render(image, window.mapFromGlobal(widget.mapToGlobal(QPoint(0, 0))))
    image.save(str(target))


def first_result(app, window):
    """Results and preview as in the main picture, with room for the header of the result filters."""
    from PySide6.QtWidgets import QSplitter

    outer, inner = [splitter for splitter in window.findChildren(QSplitter) if splitter.sizes()][:2]
    outer.setSizes([280, 1160])
    inner.setSizes([660, 500])
    window.table.setCurrentIndex(window.proxy.index(0, 0))
    settle(app, 1.0)


def search_pictures(app, window, output):
    """Search help, search filters, saved searches, result filters, views and the menu of a result."""
    from PySide6.QtGui import QCursor

    from document_search.search.nas_query import NasQuery
    from document_search.ui.nas_query_dialog import NasQueryDialog

    window.resize(1440, 810)
    settle(app, 0.5)
    first_result(app, window)
    # The mouse must not lie above a control, or its tooltip gets into the picture.
    QCursor.setPos(5, 5)
    window.search_help()
    settle(app, 0.8)
    compose(window, (window.search_help_popup(),), output / 'search-help.png')
    window.search_help_popup().hide()

    bar = window.chip_bar
    bar.open_picker()
    settle(app, 0.8)
    compose(window, (bar.field_menu,), output / 'search-filter-add.png', (1000, 620))
    bar.field_menu.hide()

    conditions = (dict(field='SYNOMDExtension', operator='exact', value='pdf', end=''),
                  dict(field='SYNOMDContentModificationDate', operator='atleast', value='2026-01-01', end=''),
                  dict(field='SYNOMDAuthors', operator='contains', value=DATA['author'], end=''))
    query = NasQuery(text=DATA['word'], extra_criteria=conditions)
    dialog = NasQueryDialog(query, window)
    show(app, dialog, (900, 520), output / 'search-filter-editor.png')
    dialog.close()

    window.nas_filters.restore(query)
    settle(app, 0.3)
    window.start_search()
    settle(app, 1.5)
    first_result(app, window)
    window.grab(QRect(0, 0, 1440, 420)).save(str(output / 'search-filter-chips.png'))
    for name in DATA['saved']:
        window.saved_store.save_query(name, query, window.filters.values())
    window.fill_saved_menu()
    menu = window.saved_load_menu
    button = window.saved_button
    menu.popup(button.mapToGlobal(button.rect().bottomLeft()))
    settle(app, 0.5)
    compose(window, (menu,), output / 'saved-searches.png', (1440, 420))
    menu.hide()
    window.nas_filters.restore(NasQuery(text=DATA['word']))
    window.start_search()
    settle(app, 1.5)

    from dataclasses import replace
    panel = window.filters
    panel.restore(replace(panel.values(), extensions='pdf', date_from='2026-01-01'))
    settle(app, 1.0)
    first_result(app, window)
    window.grab().save(str(output / 'result-filters.png'))
    panel.reset_button.click()
    settle(app, 0.8)

    window.tiles.set_mode('tiles_medium', save=False)
    first_result(app, window)
    window.grab().save(str(output / 'view-tiles.png'))
    window.tiles.set_mode('compact', save=False)

    first_result(app, window)
    menu = window.results_part.result_context_menu(*window.selected())
    place = window.table.visualRect(window.proxy.index(0, 0)).bottomLeft()
    place.setX(160)
    menu.popup(window.table.viewport().mapToGlobal(place))
    settle(app, 0.5)
    compose(window, (menu,), output / 'result-menu.png')
    menu.hide()
    window.preview.tabs.setCurrentIndex(1)
    settle(app, 1.0)
    window.preview.grab().save(str(output / 'preview-information.png'))
    window.preview.tabs.setCurrentIndex(0)


def account_pictures(app, directory, output):
    """The settings pages that need NAS accounts, with invented accounts and a staged sign-in."""
    from dataclasses import replace
    from types import SimpleNamespace

    from document_search import test_run_settings_account_texts as staged
    from document_search.config.settings import Account, PathMapping
    from document_search.drive.account_bindings import Bindings, DriveTask
    from document_search.drive.share_probe import ShareProbe
    from document_search.drive.windows_shares import Connection
    from document_search.ui import add_account, deferred, settings_accounts, settings_nas

    users = DATA['users']
    main = Config(dsm_url=staged.NAS, username=users[0], network_servers=(staged.ADDRESS,),
                  local_mappings=(PathMapping('/home/Drive', staged.DRIVE_FOLDER),),
                  smb_mappings=(PathMapping('/photo', 'Z:\\'),)).with_account_settings()
    second = Account.from_config(Config(dsm_url=staged.NAS, username=users[1]), name=DATA['accounts'][1], used=('blue',))
    config = replace(main, accounts=(replace(main.accounts[0], name=DATA['accounts'][0]), second))
    folder = directory / 'accounts'
    folder.mkdir()
    jobs = staged._Jobs()
    context = SimpleNamespace(folder=folder, own=None, jobs=jobs)
    patches = [patch.object(module, 'submit', jobs.submit) for module in (deferred, add_account, settings_accounts, settings_nas)]
    for item in patches:
        item.start()
    try:
        for page in ('connection', 'accounts', 'storage'):
            with staged._settings(context, config, page) as (window, dialog):
                if page == 'storage':
                    photo = Connection(f'\\\\{staged.SERVER}\\photo', 'Z:', users[0])
                    task = DriveTask('home', '/home/Drive', staged.DRIVE_FOLDER, False, 1)
                    bindings = Bindings(drive_user=users[0], drive_tasks=(task,), known_servers=frozenset({staged.SERVER}))
                    window.storage.windows_pending = 1
                    window.storage.completed(1, 'storage_windows', ((staged.NAS, users[0]), (photo,), bindings,
                                                                    {staged.SERVER: dialog.storage_accounts.config.account_id}))
                    window.storage.windows_pending = None
                    rows = {dialog.mappings.item(row, 0).text(): dialog.mapping_root(row)
                            for row in range(dialog.mappings.rowCount())}
                    dialog.mapping_checked('/home/Drive', rows['/home/Drive'], ShareProbe('ready', 'C:'))
                    dialog.mapping_checked('/photo', rows['/photo'], ShareProbe('ready', 'Z:', users[0]))
                jobs.run()
                dialog.resize(1200, 900)
                settle(app, 0.8)
                dialog.grab().save(str(output / f'settings-{page}.png'))
    finally:
        for item in patches:
            item.stop()

def audit_window(app, directory, output, config):
    from PySide6.QtCore import QSettings
    from document_search.pdf_audit.analyzer import PdfResult
    from document_search.ui.pdf_audit_dialog import PdfAuditDialog
    folder = directory / 'Scans'
    folder.mkdir()
    rows = DATA['scans']
    settings = QSettings(str(directory / 'layout.ini'), QSettings.Format.IniFormat)
    dialog = PdfAuditDialog(directory / 'audit.sqlite', settings, config=config)
    for name, status, pages, missing in rows:
        path = folder / name
        make = scan_pdf if status == 'none' else document_pdf
        path.write_bytes(invoice_pdf() if name.startswith(DATA['word']) else make(name[:-4], min(pages, 3)))
        dialog.model.add(PdfResult(str(path), status, pages=pages, no_text=missing, image_pages=missing))
    dialog.filters.choose('status', 'all')
    dialog.roots.addItem(DATA['folder'])
    from document_search.ui.pdf_audit_marks import FILE_COLUMN
    dialog.resize(1440, 900)
    dialog.show()
    settle(app, 0.5)
    for row in range(dialog.proxy.rowCount()):
        if dialog.proxy.index(row, FILE_COLUMN).data() == rows[0][0]:
            dialog.table.setCurrentIndex(dialog.proxy.index(row, FILE_COLUMN))
    dialog.show_details()
    settle(app, 1.0)
    from document_search.ui.preview.toolbar import PdfDisplay
    dialog.open_section(1)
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
    ocr_pictures(app, dialog, folder, output)
    dialog.close()


def step_picture(app, dialog, folder, step, target, height=900):
    """One open step of the window alone; the example names the folder of the example data."""
    dialog.resize(1440, height)
    for index, section in enumerate(dialog.sections):
        section.set_expanded(index == step)
    settle(app, 1.0)
    for form in (dialog.placement, dialog.exchange.placement):
        form.example.value.set_path(form.example.text().replace(str(folder), DATA['folder']).replace('/', '\\'))
    settle(app, 0.2)
    dialog.sections[step].grab().save(str(target))


def word_menu(app, window, directory, output):
    """The menu of a search word with related terms, from an invented dictionary."""
    from types import SimpleNamespace

    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QPixmap

    from document_search import test_run_search_words as words

    window.resize(1100, 640)
    window.show()
    runner = SimpleNamespace(window=window, directory=directory)
    with words.meant_session(runner) as session:
        words.type_slowly(session['field'], DATA['word'])
        settle(app, 1.0)
        menu, _ = words.open_menu(session['bar'], DATA['word'])
        settle(app, 1.0)
        image = QPixmap(window.width(), 520)
        for widget in (window, menu):
            widget.render(image, window.mapFromGlobal(widget.mapToGlobal(QPoint(0, 0))))
        image.save(str(output / 'related-terms.png'))
        words.close_menu(menu)


def ocr_pictures(app, dialog, folder, output):
    """Step 3 in the app and with ABBYY, then the results with the recognized text."""
    from dataclasses import replace
    from datetime import datetime, timedelta

    from document_search.ocr.abbyy_tasks import read_task
    from document_search.ocr.engine import OcrResult
    from document_search.ocr.exchange import ReturnRow

    marked = [row for row in DATA['scans'] if row[1] != 'text']
    dialog.model.change_marks([str(folder / row[0]) for row in marked], True)
    dialog.show()
    settle(app, 1.0)
    step_picture(app, dialog, folder, 2, output / 'ocr-in-app.png')

    panel = dialog.exchange
    panel.stop_polling()
    panel.check_program = lambda: None
    task = replace(read_task(ROOT / 'tests/fixtures/abbyy/Universal_Search.hft'), name=DATA['task'],
                   incoming=DATA['inbox'], outgoing=DATA['outbox'])
    panel.tasks = {task.name: task}
    panel.method.insertItem(0, f'ABBYY Hot Folder: {task.name}', task.name)
    dialog.ocr_route.setCurrentIndex(1)
    settle(app, 0.5)
    panel.stop_polling()
    panel.method.setCurrentIndex(0)
    panel.program_running = True
    handed = (datetime.now().astimezone() - timedelta(minutes=2)).isoformat()
    panel.show_rows(tuple(
        ReturnRow(row[0], state, source=str(folder / row[0]), job='example', exported_at=handed,
                  result=row[0][:-4] + '_OCR.pdf' if state == 'imported' else '')
        for row, state in zip(marked, ('imported', 'ready', 'processing', 'waiting', 'waiting'))))
    step_picture(app, dialog, folder, 2, output / 'ocr-abbyy.png', 1200)

    dialog.ocr_route.setCurrentIndex(0)
    dialog.run_results.begin()
    for name, _status, pages, missing in marked:
        count = min(pages, 3)
        target = folder / f'{name[:-4]}_OCR.pdf'
        target.write_bytes(document_pdf(name[:-4], count, scans=page_pictures(document_pdf(name[:-4], count))))
        dialog.run_results.collect(OcrResult(str(folder / name), str(target), 'created', '', count,
                                             processed_pages=missing, engine='tesseract', placement='adjacent'))
    dialog.run_results.finish()
    settle(app, 1.5)
    step_picture(app, dialog, folder, 1, output / 'ocr-results.png')


def settings_window(app, window, output):
    from document_search.ui.dialogs import SettingsDialog
    dialog = SettingsDialog(window.config, window)
    dialog.tabs.set_page('files')
    show(app, dialog, (1200, 900), output / 'settings-files.png')
    for page, name in (('general', 'general'), ('search', 'search'), ('photos', 'photos'), ('processing', 'ocr')):
        dialog.tabs.set_page(page)
        show(app, dialog, (1200, 420 if page == 'general' else 900), output / f'settings-{name}.png')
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
    elif sys.argv[1:2] == ['--map']:
        map_window(sys.argv[2])
    elif sys.argv[1:2] == ['--language']:
        one_language(sys.argv[2], sys.argv[3])
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else 'github-images')
