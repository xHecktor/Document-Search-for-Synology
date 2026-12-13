"""Design-Tokens des Baukastens: Farben, Abstände, Höhen, Radius, Schrift.

Einzige Quelle für Werte, die das Aussehen bestimmen. Die Farben sind aus
``ui/theme.py`` übernommen (Stand 0.39.2); ``tests/test_ui_kit.py`` prüft,
dass beide Stellen übereinstimmen, solange ``theme.py`` noch existiert.
"""

from dataclasses import dataclass, fields

from PySide6.QtCore import QObject


class KitTexts(QObject):
    pass

from PySide6.QtGui import QColor, QPalette

# Abstände (logische Pixel). Andere Werte sind im Baukasten nicht vorgesehen.
SPACE_XS = 4
SPACE_S = 6
SPACE_M = 8
SPACE_L = 12
SPACE_XL = 16
SPACES = (SPACE_XS, SPACE_S, SPACE_M, SPACE_L, SPACE_XL)

# Höhen
HEIGHT_CONTROL = 28      # Knopf, Eingabefeld, Auswahlliste, Symbolknopf
HEIGHT_ROW = 32          # Tabellenzeile und Tabellenkopf
HEIGHT_PANE_HEADER = 40  # Kopf eines Bereichs (Trefferliste, Vorschau, Seitenleiste)
HEIGHTS = (HEIGHT_CONTROL, HEIGHT_ROW, HEIGHT_PANE_HEADER)

RADIUS = 4
CHIP_RADIUS = 10         # Pille; folgt aus HEIGHT_CHIP / 2
HEIGHT_CHIP = 20

# Schriftgrößen (logische Pixel)
FONT_SMALL = 12          # Hinweise, Zähler, Chips
FONT_BODY = 13           # Standardtext
FONT_TITLE = 18          # Seitentitel
FONT_SIZES = (FONT_SMALL, FONT_BODY, FONT_TITLE)
WEIGHT_BOLD = 600

# Feste Maße einzelner Bausteine
ICON_SIZE = 16           # Liniensymbole
ICON_STROKE = 1.5
DOT_SIZE = 8             # Zustandspunkt
STEP_BADGE = 24          # Nummer im Kreis
SPLITTER_HANDLE = 6
SELECTION_BAR = 3        # Auswahlbalken links in Tabellen und Navigation
LABEL_COLUMN = 200       # Bezeichnungsspalte in FormRow
STEP_LIST_WIDTH = 200    # Schrittleiste links in Assistenten (StepList)
COLUMN_CONTENT_MAX = 240  # Inhaltsbreite einer Nicht-Füllspalte (21c, 9.0)
NUMBER_FIELD = 90        # Zahlenfelder (21c, 9.1)
PROGRESS_BAR = 6         # Fortschrittsbalken (Baukasten Schritt 1)
INSERTION_LINE = 3       # Einfügelinie beim Ziehen (Schritt 1b)
MENU_INFO_WIDTH = 320    # Mindestbreite für Infozeilen in Menüs (menu_row)


@dataclass(frozen=True)
class Palette:
    background: str
    card: str
    border: str
    divider: str
    text: str
    muted: str
    ready: str
    warning: str
    error: str
    checking: str
    info: str
    neutral: str
    selection: str
    selection_text: str
    selection_line: str
    accent: str            # Hauptknopf, aktiver Abschnitt
    accent_line: str       # Fokusrahmen, Hervorhebung
    on_accent: str         # Text auf accent
    chip: str
    chip_border: str
    chip_text: str
    banner_info: str
    banner_warning: str
    banner_error: str
    banner_ready: str
    example: str
    mark: str              # Fundstelle im Text (Hintergrund)
    mark_text: str
    danger: str            # Text destruktiver Knöpfe (Löschen, Entfernen)
    pdf_canvas: str        # Fläche hinter PDF-Seiten
    find_match: str        # Fundstelle auf der PDF-Seite (#AARRGGBB, halbtransparent)
    find_active: str       # aktive Fundstelle
    find_selection: str    # Textauswahl auf der PDF-Seite
    file_line: str         # Dateisymbol: Linie
    file_paper: str        # Dateisymbol: Papier
    pdf_line: str          # PDF-Symbol: Linie
    label_fallback: str    # Synology-Kennzeichnung ohne gültige Farbe

    def color(self, role):
        return QColor(getattr(self, role))

    def roles(self):
        return tuple(field.name for field in fields(self))


LIGHT = Palette(
    background='#f3f5f8', card='#ffffff', border='#d9e1e9', divider='#eceef0',
    text='#172b43', muted='#52657b', ready='#168137', warning='#896000',
    error='#ad2020', checking='#52657b', info='#164d9c', neutral='#52657b',
    selection='#d4e8f4', selection_text='#172b43', selection_line='#164d9c',
    accent='#126b92', accent_line='#237aa6', on_accent='#ffffff',
    chip='#e4eef4', chip_border='#c8dbe6', chip_text='#1b4a60',
    banner_info='#e4eef4', banner_warning='#fbf1dc', banner_error='#fbe4e2',
    banner_ready='#e3f3e8', example='#f3f5f8',
    mark='#ffe28a', mark_text='#172b43',
    danger='#a32222', pdf_canvas='#52565b', find_match='#64ffe050', find_active='#823291ff',
    find_selection='#6e2882e6', file_line='#235779', file_paper='#e9f4fb', pdf_line='#a93434',
    label_fallback='#808080',
)

DARK = Palette(
    background='#17212e', card='#202d3d', border='#435269', divider='#2b3a4e',
    text='#edf3fa', muted='#b1bfd0', ready='#86efac', warning='#ffd479',
    error='#ffb4ab', checking='#b1bfd0', info='#9accff', neutral='#b1bfd0',
    selection='#25465e', selection_text='#edf3fa', selection_line='#9accff',
    accent='#126b92', accent_line='#237aa6', on_accent='#ffffff',
    chip='#25465e', chip_border='#3a6585', chip_text='#edf3fa',
    banner_info='#1f3a52', banner_warning='#3d3320', banner_error='#45272a',
    banner_ready='#1f3d2c', example='#17212e',
    mark='#6b5617', mark_text='#fff4cc',
    danger='#ffb4b4', pdf_canvas='#202d3d', find_match='#64ffe050', find_active='#823291ff',
    find_selection='#6e2882e6', file_line='#9accde', file_paper='#202d3d', pdf_line='#ffb4ab',
    label_fallback='#808080',
)

# Hervorgehobener Hauptknopf (Schritt 1b): in hell und dunkel die helle
# Hinweisfarbe, Text on_accent (Weiß). Kontrast Weiß: Fläche 5,6:1, gedrückt 8,0:1.
ATTENTION = LIGHT.warning
ATTENTION_HOVER = '#b07d00'      # Rand beim Überfahren
ATTENTION_PRESSED = '#6b4b00'    # Fläche gedrückt

# Kontofarben (Auftrag 42): gespeichert wird der Schlüssel, nicht der Farbwert,
# damit die Farbe in hell und dunkel lesbar bleibt. Reihenfolge = Vorgabe für
# neue Konten. Kontrast zur Kartenfläche jeweils mindestens 3:1.
ACCOUNT_COLORS = (
    ('blau', 'Blue', '#1f6fb2', '#7fb8ee'),
    ('gruen', 'Green', '#2b7a3d', '#86d69a'),
    ('orange', 'Orange', '#b85c00', '#ffb366'),
    ('violett', 'Violet', '#7445a8', '#c4a2f0'),
    ('rot', 'Red', '#b3261e', '#ff9e94'),
    ('tuerkis', 'Turquoise', '#00747a', '#6fd6d6'),
    ('braun', 'Brown', '#7a5230', '#d6b08a'),
    ('grau', 'Gray', '#5c6670', '#b8c2cc'),
)
ACCOUNT_COLOR_KEYS = tuple(key for key, *_ in ACCOUNT_COLORS)


def account_color(widget, key):
    """Farbe eines Kontos für hell/dunkel; unbekannter Schlüssel → ``grau``."""
    entry = next((item for item in ACCOUNT_COLORS if item[0] == key), ACCOUNT_COLORS[-1])
    return QColor(entry[3] if is_dark(widget) else entry[2])


def account_color_name(key):
    names = {
        'blau': KitTexts.tr('Blue'), 'gruen': KitTexts.tr('Green'), 'orange': KitTexts.tr('Orange'),
        'violett': KitTexts.tr('Violet'), 'rot': KitTexts.tr('Red'), 'tuerkis': KitTexts.tr('Turquoise'),
        'braun': KitTexts.tr('Brown'), 'grau': KitTexts.tr('Gray'),
    }
    return names.get(key, names['grau'])


def next_account_color(used):
    """Erste noch nicht benutzte Kontofarbe, sonst reihum."""
    used = list(used)
    for key in ACCOUNT_COLOR_KEYS:
        if key not in used:
            return key
    return ACCOUNT_COLOR_KEYS[len(used) % len(ACCOUNT_COLOR_KEYS)]


# Zustände, die StatusDot/StatusLine kennen, und ihre Farbrolle.
STATES = ('ready', 'warning', 'error', 'neutral', 'info', 'checking')

THEME_PROPERTY = 'kitTheme'   # 'light' | 'dark' an einem Vorfahren erzwingt den Modus
forced_theme = False          # True, sobald ``style.set_theme`` einen Modus erzwingt


def is_dark(widget=None):
    """Hell/dunkel für ein Widget: ausdrückliche Vorgabe, sonst Fensterpalette."""
    from PySide6.QtWidgets import QApplication
    node = widget if forced_theme else None
    while node is not None:
        value = node.property(THEME_PROPERTY)
        if value in ('light', 'dark'):
            return value == 'dark'
        node = node.parentWidget()
    from PySide6.QtWidgets import QWidget
    # QWidget.window statt widget.window(): Unterklassen überdecken "window"
    # teils mit einem Attribut (z. B. PhotoMap.window = Hauptfenster).
    window = QWidget.window(widget) if isinstance(widget, QWidget) else None
    # Ein Baustein ohne Fenster trägt durch sein Stylesheet eine eigene
    # Palette; maßgeblich ist dann die Anwendungspalette.
    if window is not None and not window.property('kit'):
        source = window.palette()
    else:
        source = QApplication.palette()
    return source.color(QPalette.ColorRole.Window).lightness() < 128


def palette(widget=None):
    return DARK if is_dark(widget) else LIGHT


def color(widget, role):
    return palette(widget).color(role)


def qpalette(dark):
    """Vollständige Qt-Palette aus den Tokens, z. B. für Galerie und Tests."""
    tokens = DARK if dark else LIGHT
    result = QPalette()
    group_roles = {
        QPalette.ColorRole.Window: tokens.background,
        QPalette.ColorRole.WindowText: tokens.text,
        QPalette.ColorRole.Base: tokens.card,
        QPalette.ColorRole.AlternateBase: tokens.background,
        QPalette.ColorRole.Text: tokens.text,
        QPalette.ColorRole.Button: tokens.card,
        QPalette.ColorRole.ButtonText: tokens.text,
        QPalette.ColorRole.Highlight: tokens.selection,
        QPalette.ColorRole.HighlightedText: tokens.selection_text,
        QPalette.ColorRole.ToolTipBase: tokens.card,
        QPalette.ColorRole.ToolTipText: tokens.text,
        QPalette.ColorRole.PlaceholderText: tokens.muted,
        QPalette.ColorRole.Link: tokens.selection_line,
        QPalette.ColorRole.LinkVisited: tokens.selection_line,
        QPalette.ColorRole.Mid: tokens.border,
        QPalette.ColorRole.Midlight: tokens.divider,
        QPalette.ColorRole.Dark: tokens.border,
    }
    for role, value in group_roles.items():
        result.setColor(role, QColor(value))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        result.setColor(QPalette.ColorGroup.Disabled, role, QColor(tokens.muted))
    return result
