"""Liniensymbole 16 px, gezeichnet statt Textzeichen (Punkte, Dreiecke, Pfeile).

Jedes Symbol ist eine Folge von Linien in einem 16×16-Raster. Die Farbe kommt
aus den Tokens; ``icon()`` liefert Normal- und Deaktiviert-Zustand.
"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from . import tokens


def _path(*commands):
    path = QPainterPath()
    for command in commands:
        kind, *values = command
        if kind == 'M':
            path.moveTo(*values)
        elif kind == 'L':
            path.lineTo(*values)
        elif kind == 'R':
            path.addRoundedRect(QRectF(*values[:4]), values[4], values[4])
        elif kind == 'E':
            path.addEllipse(QPointF(values[0], values[1]), values[2], values[2])
        elif kind == 'A':  # Bogen: Rechteck x,y,w,h, Start, Länge (Grad)
            path.arcMoveTo(QRectF(*values[:4]), values[4])
            path.arcTo(QRectF(*values[:4]), values[4], values[5])
    return path


def _chevron(direction):
    points = {
        'right': ((6, 3.5), (10.5, 8), (6, 12.5)),
        'left': ((10, 3.5), (5.5, 8), (10, 12.5)),
        'down': ((3.5, 6), (8, 10.5), (12.5, 6)),
        'up': ((3.5, 10), (8, 5.5), (12.5, 10)),
    }[direction]
    return _path(('M', *points[0]), ('L', *points[1]), ('L', *points[2]))


SHAPES = {
    'chevron-right': lambda: _chevron('right'),
    'chevron-left': lambda: _chevron('left'),
    'chevron-down': lambda: _chevron('down'),
    'chevron-up': lambda: _chevron('up'),
    'close': lambda: _path(('M', 4, 4), ('L', 12, 12), ('M', 12, 4), ('L', 4, 12)),
    'plus': lambda: _path(('M', 8, 3), ('L', 8, 13), ('M', 3, 8), ('L', 13, 8)),
    'minus': lambda: _path(('M', 3, 8), ('L', 13, 8)),
    'check': lambda: _path(('M', 3, 8.5), ('L', 6.5, 12), ('L', 13, 4.5)),
    'search': lambda: _path(('E', 7, 7, 4.25), ('M', 10.2, 10.2), ('L', 13.5, 13.5)),
    'zoom-in': lambda: _path(('E', 7, 7, 4.25), ('M', 10.2, 10.2), ('L', 13.5, 13.5),
                             ('M', 7, 5), ('L', 7, 9), ('M', 5, 7), ('L', 9, 7)),
    'zoom-out': lambda: _path(('E', 7, 7, 4.25), ('M', 10.2, 10.2), ('L', 13.5, 13.5),
                              ('M', 5, 7), ('L', 9, 7)),
    'fit-width': lambda: _path(('R', 2.5, 3.5, 11, 9, 1), ('M', 4.5, 8), ('L', 11.5, 8),
                               ('M', 6, 6.5), ('L', 4.5, 8), ('L', 6, 9.5),
                               ('M', 10, 6.5), ('L', 11.5, 8), ('L', 10, 9.5)),
    'fit-page': lambda: _path(('R', 4, 2, 8, 12, 1), ('M', 6, 5), ('L', 10, 5),
                              ('M', 6, 8), ('L', 10, 8), ('M', 6, 11), ('L', 8.5, 11)),
    'rotate': lambda: _path(('A', 3, 3, 10, 10, 90, 270), ('M', 8, 1.5), ('L', 8, 3), ('L', 10, 4.5)),
    'refresh': lambda: _path(('A', 3, 3, 10, 10, 60, 280), ('M', 12.5, 2.5), ('L', 12.5, 5.5), ('L', 9.5, 5.5)),
    'folder': lambda: _path(('M', 2, 4.5), ('L', 6, 4.5), ('L', 7.5, 6), ('L', 14, 6),
                            ('L', 14, 12.5), ('L', 2, 12.5), ('L', 2, 4.5)),
    'file': lambda: _path(('M', 4, 2), ('L', 9.5, 2), ('L', 12.5, 5), ('L', 12.5, 14),
                          ('L', 4, 14), ('L', 4, 2), ('M', 9.5, 2), ('L', 9.5, 5), ('L', 12.5, 5)),
    'copy': lambda: _path(('R', 5.5, 5.5, 8, 8.5, 1), ('M', 3.5, 10.5), ('L', 2.5, 10.5),
                          ('L', 2.5, 2.5), ('L', 10.5, 2.5), ('L', 10.5, 3.5)),
    'download': lambda: _path(('M', 8, 2.5), ('L', 8, 10), ('M', 4.5, 6.5), ('L', 8, 10),
                              ('L', 11.5, 6.5), ('M', 3, 13), ('L', 13, 13)),
    'open-external': lambda: _path(('M', 9, 2.5), ('L', 13.5, 2.5), ('L', 13.5, 7),
                                   ('M', 13.5, 2.5), ('L', 7.5, 8.5),
                                   ('M', 11, 9.5), ('L', 11, 13.5), ('L', 2.5, 13.5),
                                   ('L', 2.5, 5), ('L', 6.5, 5)),
    'settings': lambda: _path(('E', 8, 8, 2.25), ('M', 8, 1.5), ('L', 8, 4), ('M', 8, 12), ('L', 8, 14.5),
                              ('M', 1.5, 8), ('L', 4, 8), ('M', 12, 8), ('L', 14.5, 8),
                              ('M', 3.4, 3.4), ('L', 5.2, 5.2), ('M', 10.8, 10.8), ('L', 12.6, 12.6),
                              ('M', 12.6, 3.4), ('L', 10.8, 5.2), ('M', 5.2, 10.8), ('L', 3.4, 12.6)),
    'more': lambda: _path(('E', 3.5, 8, .6), ('E', 8, 8, .6), ('E', 12.5, 8, .6)),
    'info': lambda: _path(('E', 8, 8, 6), ('M', 8, 7), ('L', 8, 11.5), ('M', 8, 4.6), ('L', 8, 4.9)),
    'warning': lambda: _path(('M', 8, 2), ('L', 14.5, 13.5), ('L', 1.5, 13.5), ('L', 8, 2),
                             ('M', 8, 6.5), ('L', 8, 9.5), ('M', 8, 11.4), ('L', 8, 11.7)),
    'error': lambda: _path(('E', 8, 8, 6), ('M', 5.5, 5.5), ('L', 10.5, 10.5), ('M', 10.5, 5.5), ('L', 5.5, 10.5)),
    'ready': lambda: _path(('E', 8, 8, 6), ('M', 5, 8.2), ('L', 7.2, 10.4), ('L', 11, 5.8)),
    'page-first': lambda: _path(('M', 4, 3.5), ('L', 4, 12.5), ('M', 11, 3.5), ('L', 6.5, 8), ('L', 11, 12.5)),
    'page-last': lambda: _path(('M', 12, 3.5), ('L', 12, 12.5), ('M', 5, 3.5), ('L', 9.5, 8), ('L', 5, 12.5)),
    'text-view': lambda: _path(('M', 3, 4), ('L', 13, 4), ('M', 3, 7), ('L', 13, 7),
                               ('M', 3, 10), ('L', 13, 10), ('M', 3, 13), ('L', 9, 13)),
    'image-view': lambda: _path(('R', 2, 3, 12, 10, 1), ('M', 3.5, 11.5), ('L', 7, 8), ('L', 9.5, 10.5),
                                ('L', 11, 9), ('L', 12.5, 10.5), ('E', 10.5, 6, 1)),
    'columns': lambda: _path(('R', 2, 3, 12, 10, 1), ('M', 6, 3), ('L', 6, 13), ('M', 10, 3), ('L', 10, 13)),
    'tiles': lambda: _path(('R', 2.5, 2.5, 4.5, 4.5, .8), ('R', 9, 2.5, 4.5, 4.5, .8),
                           ('R', 2.5, 9, 4.5, 4.5, .8), ('R', 9, 9, 4.5, 4.5, .8)),
    'list': lambda: _path(('M', 5.5, 4), ('L', 13.5, 4), ('M', 5.5, 8), ('L', 13.5, 8), ('M', 5.5, 12),
                          ('L', 13.5, 12), ('E', 2.8, 4, .5), ('E', 2.8, 8, .5), ('E', 2.8, 12, .5)),
    'map': lambda: _path(('M', 2, 4), ('L', 6, 2.5), ('L', 10, 4), ('L', 14, 2.5), ('L', 14, 12),
                         ('L', 10, 13.5), ('L', 6, 12), ('L', 2, 13.5), ('L', 2, 4),
                         ('M', 6, 2.5), ('L', 6, 12), ('M', 10, 4), ('L', 10, 13.5)),
    'detach': lambda: _path(('R', 2.5, 5.5, 8, 8, 1), ('M', 7.5, 2.5), ('L', 13.5, 2.5), ('L', 13.5, 8.5),
                            ('M', 13.5, 2.5), ('L', 8, 8)),
    'fit': lambda: _path(('M', 2.5, 6), ('L', 2.5, 2.5), ('L', 6, 2.5), ('M', 10, 2.5), ('L', 13.5, 2.5),
                         ('L', 13.5, 6), ('M', 13.5, 10), ('L', 13.5, 13.5), ('L', 10, 13.5), ('M', 6, 13.5),
                         ('L', 2.5, 13.5), ('L', 2.5, 10)),
    'filter': lambda: _path(('M', 2, 3), ('L', 14, 3), ('L', 9.5, 8.5), ('L', 9.5, 13), ('L', 6.5, 11.5),
                            ('L', 6.5, 8.5), ('L', 2, 3)),
    'history': lambda: _path(('A', 2, 2, 12, 12, 200, -320), ('M', 8, 4.5), ('L', 8, 8), ('L', 10.5, 9.5),
                             ('M', 1.8, 4.5), ('L', 2.4, 7.4), ('L', 5, 6.4)),
    'page-single': lambda: _path(('R', 4.5, 2.5, 7, 11, 1), ('M', 6.5, 5.5), ('L', 9.5, 5.5), ('M', 6.5, 8), ('L', 9.5, 8)),
    'page-continuous': lambda: _path(('R', 4.5, 1.5, 7, 6, 1), ('R', 4.5, 9, 7, 6, 1), ('M', 13.5, 3), ('L', 13.5, 13)),
    'page-double': lambda: _path(('R', 1.5, 3.5, 6, 9, 1), ('R', 8.5, 3.5, 6, 9, 1)),
    'page-cover': lambda: _path(('R', 9, 3.5, 5.5, 9, 1), ('M', 1.5, 3.5), ('L', 7, 3.5), ('M', 1.5, 12.5), ('L', 7, 12.5)),
    'actual-size': lambda: _path(('R', 2.5, 2.5, 11, 11, 1), ('M', 5.5, 6), ('L', 6.5, 5.5), ('L', 6.5, 10.5), ('M', 9.5, 6), ('L', 10.5, 5.5), ('L', 10.5, 10.5)),
    'hand': lambda: _path(('M', 5, 9), ('L', 5, 4.5), ('A', 5, 3.5, 2, 2, 180, -180), ('L', 7, 8),
                          ('M', 7, 8), ('L', 7, 3.5), ('A', 7, 2.5, 2, 2, 180, -180), ('L', 9, 8),
                          ('M', 9, 8), ('L', 9, 4.5), ('A', 9, 3.5, 2, 2, 180, -180), ('L', 11, 9),
                          ('M', 11, 9), ('L', 11, 6.5), ('A', 11, 5.5, 2, 2, 180, -180), ('L', 13, 10),
                          ('A', 5, 6, 8, 8, 0, -90), ('L', 8, 14), ('L', 7.2, 13.8), ('L', 4.6, 12.1),
                          ('L', 3, 9.5), ('L', 3.4, 8.6), ('L', 4.3, 8.5), ('L', 5, 9)),
    'text-cursor': lambda: _path(('M', 5.5, 2.5), ('L', 7, 2.5), ('L', 8, 3.5), ('L', 9, 2.5), ('L', 10.5, 2.5),
                                 ('M', 8, 3.5), ('L', 8, 12.5),
                                 ('M', 5.5, 13.5), ('L', 7, 13.5), ('L', 8, 12.5), ('L', 9, 13.5), ('L', 10.5, 13.5),
                                 ('M', 6.5, 8), ('L', 9.5, 8)),
    'undo': lambda: _path(('M', 3, 6.5), ('L', 10, 6.5), ('A', 6.5, 6.5, 7, 7, 90, -180), ('L', 6, 13.5),
                          ('M', 5.5, 4), ('L', 3, 6.5), ('L', 5.5, 9)),
    'redo': lambda: _path(('M', 13, 6.5), ('L', 6, 6.5), ('A', 2.5, 6.5, 7, 7, 90, 180), ('L', 10, 13.5),
                          ('M', 10.5, 4), ('L', 13, 6.5), ('L', 10.5, 9)),
    'calendar': lambda: _path(('R', 2.5, 3.5, 11, 10, 1), ('M', 2.5, 6.5), ('L', 13.5, 6.5),
                              ('M', 5.5, 2), ('L', 5.5, 4.5), ('M', 10.5, 2), ('L', 10.5, 4.5)),
    'delete': lambda: _path(('M', 2.5, 4.5), ('L', 13.5, 4.5), ('M', 6, 4.5), ('L', 6, 2.5), ('L', 10, 2.5),
                            ('L', 10, 4.5), ('M', 4, 4.5), ('L', 4.8, 13.5), ('L', 11.2, 13.5), ('L', 12, 4.5),
                            ('M', 6.8, 7), ('L', 6.8, 11), ('M', 9.2, 7), ('L', 9.2, 11)),
    'edit': lambda: _path(('M', 3, 13), ('L', 3.5, 10.5), ('L', 10.5, 3.5), ('L', 12.5, 5.5),
                          ('L', 5.5, 12.5), ('L', 3, 13), ('M', 9, 5), ('L', 11, 7)),
    'grip': lambda: _path(('E', 6, 4, .6), ('E', 10, 4, .6), ('E', 6, 8, .6), ('E', 10, 8, .6),
                          ('E', 6, 12, .6), ('E', 10, 12, .6)),
    'star': lambda: _path(('M', 8, 1.8), ('L', 9.9, 5.9), ('L', 14.3, 6.3), ('L', 11, 9.3), ('L', 12, 13.7),
                          ('L', 8, 11.4), ('L', 4, 13.7), ('L', 5, 9.3), ('L', 1.7, 6.3),
                          ('L', 6.1, 5.9), ('L', 8, 1.8)),
}
NAMES = tuple(sorted(SHAPES))


def pixmap(name, color, *, size=tokens.ICON_SIZE, ratio=2.0):
    if name not in SHAPES:
        raise KeyError(f'Unbekanntes Symbol: {name}')
    image = QPixmap(round(size * ratio), round(size * ratio))
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 16, size / 16)
    pen = QPen(QColor(color), tokens.ICON_STROKE, Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(SHAPES[name]())
    painter.end()
    return image


_ICONS = {}
_ICON_LIMIT = 512


def icon(name, widget=None, *, role='text', size=tokens.ICON_SIZE, on_accent=False):
    """Symbol in den Farben der Palette; je Name, Größe und Farben einmal gezeichnet (Teil Z).

    Rückgabe ist eine eigene ``QIcon``-Kopie (implizit geteilt): Wer sie verändert, ändert den
    Zwischenspeicher nicht."""
    p = tokens.palette(widget)
    normal = p.on_accent if on_accent else getattr(p, role)
    active = p.on_accent if on_accent else p.accent_line
    key = (name, size, QColor(normal).rgba(), QColor(p.muted).rgba(), QColor(active).rgba())
    cached = _ICONS.get(key)
    if cached is None:
        if name not in SHAPES:
            raise KeyError(f'Unbekanntes Symbol: {name}')
        cached = QIcon()
        cached.addPixmap(pixmap(name, normal, size=size), QIcon.Mode.Normal)
        cached.addPixmap(pixmap(name, p.muted, size=size), QIcon.Mode.Disabled)
        cached.addPixmap(pixmap(name, active, size=size), QIcon.Mode.Active)
        if len(_ICONS) >= _ICON_LIMIT:
            _ICONS.clear()
        _ICONS[key] = cached
    return QIcon(cached)


def account_dot(key, widget=None, *, size=tokens.DOT_SIZE + 4, ratio=2.0):
    """Runder Punkt in Kontofarbe als ``QIcon`` (Menüeinträge, Tabellenzellen)."""
    image = QPixmap(round(size * ratio), round(size * ratio))
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(tokens.account_color(widget, key))
    inset = max(1, (size - tokens.DOT_SIZE - 2) // 2)
    painter.drawEllipse(inset, inset, size - 2 * inset, size - 2 * inset)
    painter.end()
    return QIcon(image)
