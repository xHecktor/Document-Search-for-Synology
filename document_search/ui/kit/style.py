"""Style of a component: one stylesheet per widget, recalculated when the theme changes.

Only the kit calls ``setStyleSheet``. In Qt the own stylesheet of a widget
wins over the inherited one of the window; components therefore look the
same in windows that do not use the kit yet.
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


# One observer per component only while some subtree forces light/dark
# (``set_theme``: gallery, tests). In the app the theme follows the system
# palette; a change arrives once through ``paletteChanged`` and refreshes all
# components. With permanent observers every event of every component went
# through Python (10 to 20 percent of the time to build the settings).
_forced_theme = False
_palette_hooked = False


def _refresh_all():
    from PySide6.QtWidgets import QApplication
    for widget in QApplication.allWidgets():
        if widget.property('kit'):
            refresh(widget, theme_only=True)


def refresh_tree(root):
    """Refresh the components of a window after it changed its own palette
    (``theme.apply_theme``); only where light/dark changed."""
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
    # Refresh only after the new palette has reached the windows.
    from PySide6.QtCore import QTimer
    app.paletteChanged.connect(lambda *_: QTimer.singleShot(0, _refresh_all))
    _palette_hooked = True


def protect_layouts(widget):
    """Protect own layouts from ``theme.apply_layouts``/``adopt_button_rows``.

    Otherwise ``theme.py`` sets every spacing to 8 px, adds margins and inserts
    rows with reasons into button groups.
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
    """Register a component: set the property ``kit`` and apply the style."""
    widget.setProperty('kit', kind)
    protect_layouts(widget)
    _hook_palette()
    if _forced_theme and not hasattr(widget, '_kit_refresher'):
        _watch(widget)
    refresh(widget)
    return widget


def refresh(widget, theme_only=False):
    """Apply the style again. ``theme_only``: only if light/dark changed since
    the last time (showing, reparenting, palette change). Without this check
    every reparenting while building a window calculated stylesheets and icons
    again, and the settings took noticeably longer to open. Components call
    ``kit_refresh`` themselves when their own state changes."""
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
    """Force light/dark for a subtree (``'light'``, ``'dark'`` or ``None``).

    From the first call with ``mode`` on, every component watches showing and
    reparenting itself again, so that components added to the subtree later take
    over the forced theme.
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
    """Common rules for buttons: height 28, radius 4, focus frame.
    Secondary buttons with ``setCheckable(True)`` show the checked state in the
    selection colour with an accent border.

    ``attention`` (only with ``primary``): primary button in the attention
    colour, the same in light and dark mode (``tokens.ATTENTION``).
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
    """Store for column widths and splitter sizes of all components without
    their own ``settings=`` (app: ``layout.ini`` next to the settings). Without
    this call it is ``QSettings('SynologyDocumentSearch', 'Layout')``; on Windows
    that lies in the registry and survives a new installation and a reset."""
    global _LAYOUT_SETTINGS
    _LAYOUT_SETTINGS = settings


def layout_settings():
    if _LAYOUT_SETTINGS is not None:
        return _LAYOUT_SETTINGS
    from PySide6.QtCore import QSettings
    return QSettings('SynologyDocumentSearch', 'Layout')


def web_css(widget=None):
    """Kit values as CSS variables for embedded web content (map).

    ``:root{--kit-<role>:…}`` for every colour role of the current palette
    (light or dark), plus spacing, heights, radius and font sizes. The page
    inserts the text again on every theme change; never write colours into CSS.
    """
    p = tokens.palette(widget)
    values = {'--kit-' + role.replace('_', '-'): getattr(p, role) for role in p.roles()}
    for name in ('SPACE_XS', 'SPACE_S', 'SPACE_M', 'SPACE_L', 'SPACE_XL', 'HEIGHT_CONTROL', 'HEIGHT_CHIP',
                 'RADIUS', 'FONT_SMALL', 'FONT_BODY'):
        values['--kit-' + name.lower().replace('_', '-')] = f'{getattr(tokens, name)}px'
    values['--kit-weight-bold'] = str(tokens.WEIGHT_BOLD)
    values['--kit-dark'] = '1' if tokens.is_dark(widget) else '0'
    return ':root{' + ';'.join(f'{key}:{value}' for key, value in values.items()) + '}'
