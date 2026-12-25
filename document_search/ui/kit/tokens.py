"""Design tokens of the kit: colours, spacing, heights, radius, fonts.

The only source of values that decide how things look. The colours match
``ui/theme.py``; ``tests/test_ui_kit.py`` checks that both places agree as
long as ``theme.py`` still exists.
"""

from dataclasses import dataclass, fields

from PySide6.QtCore import QObject


class KitTexts(QObject):
    pass

from PySide6.QtGui import QColor, QPalette

# Spacing (logical pixels). The kit provides no other values.
SPACE_XS = 4
SPACE_S = 6
SPACE_M = 8
SPACE_L = 12
SPACE_XL = 16
SPACES = (SPACE_XS, SPACE_S, SPACE_M, SPACE_L, SPACE_XL)

# Heights
HEIGHT_CONTROL = 28      # Button, input field, drop-down list, icon button
HEIGHT_ROW = 32          # Table row and table header
HEIGHT_PANE_HEADER = 40  # Header of a pane (result list, preview, sidebar)
HEIGHTS = (HEIGHT_CONTROL, HEIGHT_ROW, HEIGHT_PANE_HEADER)

RADIUS = 4
CHIP_RADIUS = 10         # Pill; follows from HEIGHT_CHIP / 2
HEIGHT_CHIP = 20

# Font sizes (logical pixels)
FONT_SMALL = 12          # Hints, counters, chips
FONT_BODY = 13           # Normal text
FONT_TITLE = 18          # Page title
FONT_SIZES = (FONT_SMALL, FONT_BODY, FONT_TITLE)
WEIGHT_BOLD = 600

# Fixed measures of single components
ICON_SIZE = 16           # Line icons
ICON_STROKE = 1.5
DOT_SIZE = 8             # State dot
STEP_BADGE = 24          # Number in a circle
SPLITTER_HANDLE = 6
SELECTION_BAR = 3        # Selection bar on the left in tables and navigation
LABEL_COLUMN = 200       # Label column in FormRow
STEP_LIST_WIDTH = 200    # List of steps in assistants (StepList)
COLUMN_CONTENT_MAX = 240  # Content width of a column that is not the fill column
NUMBER_FIELD = 90        # Number fields
PROGRESS_BAR = 6         # Progress bar
INSERTION_LINE = 3       # Insertion line while dragging
MENU_INFO_WIDTH = 320    # Minimum width of information rows in menus (menu_row)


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
    accent: str            # Primary button, active section
    accent_line: str       # Focus frame, highlight
    on_accent: str         # Text on accent
    chip: str
    chip_border: str
    chip_text: str
    banner_info: str
    banner_warning: str
    banner_error: str
    banner_ready: str
    example: str
    mark: str              # Match in a text (background)
    mark_text: str
    danger: str            # Text of destructive buttons (delete, remove)
    pdf_canvas: str        # Area behind PDF pages
    find_match: str        # Match on a PDF page (#AARRGGBB, translucent)
    find_active: str       # current match
    find_selection: str    # Text selection on a PDF page
    file_line: str         # File icon: line
    file_paper: str        # File icon: paper
    pdf_line: str          # PDF icon: line
    label_fallback: str    # Synology label without a valid colour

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

# Emphasised primary button: the light attention colour in light and dark mode,
# text on_accent (white). Contrast of white: area 5.6:1, pressed 8.0:1.
ATTENTION = LIGHT.warning
ATTENTION_HOVER = '#b07d00'      # Border while hovering
ATTENTION_PRESSED = '#6b4b00'    # Area while pressed

# Account colours: the key is saved, not the colour value, so that the colour
# stays readable in light and dark mode. The order is the default for new
# accounts. Contrast to the card area at least 3:1 each.
ACCOUNT_COLORS = (
    ('blue', 'Blue', '#1f6fb2', '#7fb8ee'),
    ('green', 'Green', '#2b7a3d', '#86d69a'),
    ('orange', 'Orange', '#b85c00', '#ffb366'),
    ('violet', 'Violet', '#7445a8', '#c4a2f0'),
    ('red', 'Red', '#b3261e', '#ff9e94'),
    ('turquoise', 'Turquoise', '#00747a', '#6fd6d6'),
    ('brown', 'Brown', '#7a5230', '#d6b08a'),
    ('gray', 'Gray', '#5c6670', '#b8c2cc'),
)
ACCOUNT_COLOR_KEYS = tuple(key for key, *_ in ACCOUNT_COLORS)


def account_color(widget, key):
    """Colour of an account for light/dark; an unknown key gives ``gray``."""
    entry = next((item for item in ACCOUNT_COLORS if item[0] == key), ACCOUNT_COLORS[-1])
    return QColor(entry[3] if is_dark(widget) else entry[2])


def account_color_name(key):
    names = {
        'blue': KitTexts.tr('Blue'), 'green': KitTexts.tr('Green'), 'orange': KitTexts.tr('Orange'),
        'violet': KitTexts.tr('Violet'), 'red': KitTexts.tr('Red'), 'turquoise': KitTexts.tr('Turquoise'),
        'brown': KitTexts.tr('Brown'), 'gray': KitTexts.tr('Gray'),
    }
    return names.get(key, names['gray'])


def next_account_color(used):
    """First account colour not in use yet, otherwise in turn."""
    used = list(used)
    for key in ACCOUNT_COLOR_KEYS:
        if key not in used:
            return key
    return ACCOUNT_COLOR_KEYS[len(used) % len(ACCOUNT_COLOR_KEYS)]


# States known to StatusDot/StatusLine and their colour role.
STATES = ('ready', 'warning', 'error', 'neutral', 'info', 'checking')

THEME_PROPERTY = 'kitTheme'   # 'light' | 'dark' on an ancestor forces the mode
forced_theme = False          # True as soon as ``style.set_theme`` forces a mode


def is_dark(widget=None):
    """Light/dark for a widget: an explicit setting, otherwise the window palette."""
    from PySide6.QtWidgets import QApplication
    node = widget if forced_theme else None
    while node is not None:
        value = node.property(THEME_PROPERTY)
        if value in ('light', 'dark'):
            return value == 'dark'
        node = node.parentWidget()
    from PySide6.QtWidgets import QWidget
    # QWidget.window instead of widget.window(): some subclasses hide "window"
    # behind an attribute (e.g. PhotoMap.window = main window).
    window = QWidget.window(widget) if isinstance(widget, QWidget) else None
    # A component without a window has a palette of its own because of its
    # stylesheet; then the palette of the application counts.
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
    """Complete Qt palette from the tokens, e.g. for the gallery and tests."""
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
