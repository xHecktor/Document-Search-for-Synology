"""Stil eines Bausteins: ein Stylesheet je Widget, neu berechnet bei Themenwechsel.

Nur der Baukasten ruft ``setStyleSheet`` auf. Das eigene Stylesheet eines
Widgets hat in Qt Vorrang vor dem geerbten Fenster-Stylesheet; Bausteine
sehen deshalb auch in noch nicht umgestellten Fenstern gleich aus.
"""

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QWidget

from . import tokens


class _Refresher(QObject):
    EVENTS = (QEvent.Type.Show, QEvent.Type.PaletteChange, QEvent.Type.ParentChange)

    def eventFilter(self, watched, event):
        if event.type() in self.EVENTS:
            refresh(watched, theme_only=True)
        return False


# Beobachter je Baustein nur, solange irgendwo ein Teilbaum hell/dunkel
# erzwingt (``set_theme``: Galerie, Tests). In der App folgt das Thema der
# Systempalette; ein Wechsel kommt einmal über ``paletteChanged`` und frischt
# alle Bausteine auf. Vorher lief jedes Ereignis jedes Bausteins durch Python
# (Prüfung 0.40.0: 10 bis 20 Prozent der Aufbauzeit der Einstellungen).
_forced_theme = False
_palette_hooked = False


def _refresh_all():
    from PySide6.QtWidgets import QApplication
    for widget in QApplication.allWidgets():
        if widget.property('kit'):
            refresh(widget, theme_only=True)


def refresh_tree(root):
    """Bausteine eines Fensters nach eigenem Palettenwechsel auffrischen
    (``theme.apply_theme``); nur wo sich hell/dunkel geändert hat."""
    for widget in [root, *root.findChildren(QWidget)]:
        if widget.property('kit'):
            refresh(widget, theme_only=True)


def _hook_palette():
    global _palette_hooked
    if _palette_hooked:
        return
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        return
    # Erst nach der Verteilung der neuen Palette an die Fenster auffrischen.
    from PySide6.QtCore import QTimer
    app.paletteChanged.connect(lambda *_: QTimer.singleShot(0, _refresh_all))
    _palette_hooked = True


def protect_layouts(widget):
    """Eigene Layouts vor ``theme.apply_layouts``/``adopt_button_rows`` schützen.

    ``theme.py`` setzt sonst jeden Abstand auf 8 px, legt Ränder an und fügt
    Begründungszeilen in Knopfgruppen ein.
    """
    from PySide6.QtWidgets import QLayout
    layouts = widget.findChildren(QLayout)
    if widget.layout() is not None:
        layouts.append(widget.layout())
    for layout in layouts:
        if layout.property('kitLayout'):
            continue
        layout.setProperty('kitLayout', True)
        layout.setProperty('spacingMode', 'inherited')
        layout.setProperty('marginMode', 'kit')
        layout._button_reason = True
        widget.__dict__.setdefault('_kit_layouts', []).append(layout)


def styled(widget, kind):
    """Baustein registrieren: Eigenschaft ``kit`` setzen und Stil anwenden."""
    widget.setProperty('kit', kind)
    protect_layouts(widget)
    _hook_palette()
    if _forced_theme and not hasattr(widget, '_kit_refresher'):
        _watch(widget)
    refresh(widget)
    return widget


def refresh(widget, theme_only=False):
    """Stil neu anwenden. ``theme_only``: nur wenn sich hell/dunkel seit dem
    letzten Anwenden geändert hat (Anzeigen, Umhängen, Palettenwechsel). Ohne
    diese Prüfung rechnete jedes Umhängen beim Aufbau Stylesheets und Symbole
    neu; Einstellungen brauchten dadurch spürbar länger zum Öffnen (Sichtung
    0.39.9). Bausteine rufen ``kit_refresh`` bei eigenen Zustandswechseln
    selbst auf."""
    if getattr(widget, '_kit_refreshing', False):
        return
    dark = tokens.is_dark(widget)
    if theme_only and getattr(widget, '_kit_dark', None) is dark:
        return
    widget._kit_refreshing = True
    try:
        widget._kit_dark = dark
        sheet_for = getattr(widget, 'kit_style', None)
        if sheet_for is not None:
            sheet = sheet_for(tokens.DARK if dark else tokens.LIGHT)
            if sheet is not None and widget.styleSheet() != sheet:
                widget.setStyleSheet(sheet)
        hook = getattr(widget, 'kit_refresh', None)
        if hook is not None:
            hook()
        widget.update()
    finally:
        widget._kit_refreshing = False


def _watch(widget):
    widget._kit_refresher = _Refresher(widget)
    widget.installEventFilter(widget._kit_refresher)


def set_theme(root, mode):
    """Hell/dunkel für einen Teilbaum erzwingen (``'light'``, ``'dark'`` oder ``None``).

    Ab dem ersten Aufruf mit ``mode`` beobachten alle Bausteine Anzeigen und
    Umhängen wieder einzeln, damit später in den Teilbaum gehängte Bausteine
    das erzwungene Thema übernehmen.
    """
    global _forced_theme
    root.setProperty(tokens.THEME_PROPERTY, mode)
    if mode and not _forced_theme:
        _forced_theme = True
        tokens.forced_theme = True
        from PySide6.QtWidgets import QApplication
        for widget in QApplication.allWidgets():
            if widget.property('kit') and not hasattr(widget, '_kit_refresher'):
                _watch(widget)
    for widget in [root, *root.findChildren(QWidget)]:
        if widget.property('kit'):
            refresh(widget)


def font(widget, size=tokens.FONT_BODY, *, bold=False):
    value = QFont(widget.font())
    value.setPixelSize(size)
    value.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    widget.setFont(value)
    return value


def control_sheet(selector, p, *, primary=False, extra='', attention=False):
    """Gemeinsame Regeln für Knöpfe: Höhe 28, Radius 4, Fokusrahmen.
    Nebenknöpfe mit ``setCheckable(True)`` zeigen den eingerasteten Zustand in
    der Auswahlfarbe mit Akzentrand (Prüfung 0.40.0: „Ähnliche Begriffe“).

    ``attention`` (nur mit ``primary``): Hauptknopf in der Hinweisfarbe, in
    hell und dunkel gleich (``tokens.ATTENTION``).
    """
    if attention:
        return _attention_sheet(selector, p, extra)
    fill, text, edge = (p.accent, p.on_accent, p.accent) if primary else (p.card, p.text, p.border)
    weight = f'font-weight:{tokens.WEIGHT_BOLD};' if primary else ''
    return (
        f'{selector}{{min-height:{tokens.HEIGHT_CONTROL - 2}px;max-height:{tokens.HEIGHT_CONTROL - 2}px;'
        f'padding:0 {tokens.SPACE_L}px;border:1px solid {edge};border-radius:{tokens.RADIUS}px;'
        f'background:{fill};color:{text};font-size:{tokens.FONT_BODY}px;{weight}{extra}}}'
        f'{selector}:hover{{border-color:{p.accent_line};}}'
        f'{selector}:focus{{border:1px solid {p.accent_line};outline:none;}}'
        f'{selector}:pressed{{background:{p.selection if not primary else p.accent_line};}}'
        + ('' if primary else
           f'{selector}:checked{{background:{p.selection};color:{p.selection_text};border-color:{p.accent_line};}}'
           f'{selector}:checked:hover{{border-color:{p.accent};}}')
        + f'{selector}:disabled{{background:{p.background};color:{p.muted};border-color:{p.border};font-weight:normal;}}'
    )


def _attention_sheet(selector, p, extra):
    return (
        f'{selector}{{min-height:{tokens.HEIGHT_CONTROL - 2}px;max-height:{tokens.HEIGHT_CONTROL - 2}px;'
        f'padding:0 {tokens.SPACE_L}px;border:1px solid {tokens.ATTENTION};border-radius:{tokens.RADIUS}px;'
        f'background:{tokens.ATTENTION};color:{p.on_accent};font-size:{tokens.FONT_BODY}px;'
        f'font-weight:{tokens.WEIGHT_BOLD};{extra}}}'
        f'{selector}:hover{{border-color:{tokens.ATTENTION_HOVER};}}'
        f'{selector}:focus{{border:1px solid {p.accent_line};outline:none;}}'
        f'{selector}:pressed{{background:{tokens.ATTENTION_PRESSED};border-color:{tokens.ATTENTION_PRESSED};}}'
        f'{selector}:disabled{{background:{p.background};color:{p.muted};border-color:{p.border};font-weight:normal;}}'
    )


_LAYOUT_SETTINGS = None


def set_layout_settings(settings):
    """Ablage für Spaltenbreiten und Trennergrößen aller Bausteine ohne eigenes
    ``settings=`` (App: ``layout.ini`` neben den Einstellungen). Ohne Aufruf
    gilt wie bisher ``QSettings('SynologyDocumentSearch', 'Layout')``; unter
    Windows liegt das in der Registrierung und überdauert Neuinstallation und
    Zurücksetzen (Sichtung 0.39.8)."""
    global _LAYOUT_SETTINGS
    _LAYOUT_SETTINGS = settings


def layout_settings():
    if _LAYOUT_SETTINGS is not None:
        return _LAYOUT_SETTINGS
    from PySide6.QtCore import QSettings
    return QSettings('SynologyDocumentSearch', 'Layout')


def web_css(widget=None):
    """Baukasten-Werte als CSS-Variablen für eingebettete Webinhalte (Karte).

    ``:root{--kit-<rolle>:…}`` für alle Farbrollen der aktuellen Palette (hell
    oder dunkel), dazu Abstände, Höhen, Radius und Schriftgrößen. Die Webseite
    setzt den Text bei jedem Themenwechsel neu ein; Farben nie in CSS festschreiben.
    """
    p = tokens.palette(widget)
    values = {'--kit-' + role.replace('_', '-'): getattr(p, role) for role in p.roles()}
    for name in ('SPACE_XS', 'SPACE_S', 'SPACE_M', 'SPACE_L', 'SPACE_XL', 'HEIGHT_CONTROL', 'HEIGHT_CHIP',
                 'RADIUS', 'FONT_SMALL', 'FONT_BODY'):
        values['--kit-' + name.lower().replace('_', '-')] = f'{getattr(tokens, name)}px'
    values['--kit-weight-bold'] = str(tokens.WEIGHT_BOLD)
    values['--kit-dark'] = '1' if tokens.is_dark(widget) else '0'
    return ':root{' + ';'.join(f'{key}:{value}' for key, value in values.items()) + '}'
