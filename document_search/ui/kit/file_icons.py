"""File type icons: a sheet with a folded corner and a mark of the type, media as picture cards.

``file_kind(extension)`` maps an extension to a kind, ``file_pixmap(kind,
widget, size)`` draws it. Drawn in a grid of 32 so that the marks stay
recognisable at 16 px. Colours per kind for light and dark; paper and line
come from the tokens.
"""

from PySide6.QtCore import QObject, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

from . import tokens


class KitTexts(QObject):
    pass

KINDS = {
    'pdf': ('PDF', ('pdf',)),
    'word': ('Document', ('doc', 'docx', 'docm', 'dot', 'dotx', 'odt', 'rtf', 'pages', 'wpd')),
    'sheet': ('Spreadsheet', ('xls', 'xlsx', 'xlsm', 'xlsb', 'ods', 'csv', 'tsv', 'numbers')),
    'slides': ('Presentation', ('ppt', 'pptx', 'pptm', 'pps', 'ppsx', 'odp', 'key')),
    'text': ('Text', ('txt', 'md', 'log', 'ini', 'cfg', 'conf', 'nfo')),
    'image': ('Image', ('jpg', 'jpeg', 'png', 'gif', 'bmp', 'tif', 'tiff', 'webp', 'heic', 'heif',
                       'svg', 'raw', 'cr2', 'cr3', 'nef', 'arw', 'dng', 'orf', 'rw2', 'psd', 'ico')),
    'video': ('Video', ('mp4', 'm4v', 'mkv', 'avi', 'mov', 'wmv', 'mpg', 'mpeg', 'ts', 'm2ts', 'webm', '3gp', 'flv')),
    'audio': ('Audio', ('mp3', 'flac', 'wav', 'ogg', 'oga', 'opus', 'm4a', 'aac', 'wma', 'aiff', 'mid', 'midi')),
    'archive': ('Archive', ('zip', '7z', 'rar', 'tar', 'gz', 'tgz', 'bz2', 'xz', 'iso', 'cab')),
    'code': ('Source code', ('py', 'js', 'ts', 'java', 'c', 'h', 'cpp', 'cs', 'go', 'rs', 'php', 'rb', 'sh',
                           'ps1', 'bat', 'cmd', 'json', 'xml', 'yaml', 'yml', 'sql', 'css', 'toml')),
    'web': ('Web page', ('htm', 'html', 'xhtml', 'mht', 'mhtml', 'url', 'webloc')),
    'mail': ('Email', ('eml', 'msg', 'mbox', 'vcf', 'ics')),
    'book': ('E-book', ('epub', 'mobi', 'azw', 'azw3', 'djvu', 'cbz', 'cbr')),
    'program': ('Program', ('exe', 'msi', 'dll', 'apk', 'dmg', 'pkg', 'deb', 'appx', 'msix')),
    'file': ('File', ()),
    'folder': ('Folder', ()),
}
_BY_EXTENSION = {ext: kind for kind, (_, extensions) in KINDS.items() for ext in extensions}

# Colour of the mark per kind: (light, dark)
HUES = {
    'pdf': ('#c62828', '#ff8a80'), 'word': ('#1e5bb8', '#8ab4ff'), 'sheet': ('#1d7a3e', '#7fd6a0'),
    'slides': ('#c9541a', '#ffab7a'), 'text': ('#52657b', '#b1bfd0'), 'image': ('#1d7fa8', '#7fcff0'),
    'video': ('#6a3fb5', '#c3a4ff'), 'audio': ('#a8327a', '#ff9fd6'), 'archive': ('#8a5a1f', '#e0b27a'),
    'code': ('#0f7f78', '#7fe0d6'), 'web': ('#1f6fb2', '#8ec5ff'), 'mail': ('#3f5f8a', '#a9c3e8'),
    'book': ('#8d2f3a', '#ff9aa6'), 'program': ('#45505c', '#c3ccd6'), 'file': ('#52657b', '#b1bfd0'),
    'folder': ('#c99a17', '#f2c94c'),
}


def file_kind(extension, *, is_dir=False):
    if is_dir:
        return 'folder'
    return _BY_EXTENSION.get(str(extension or '').strip().lstrip('.').casefold(), 'file')


def kind_label(kind):
    labels = {
        'pdf': KitTexts.tr('PDF'), 'word': KitTexts.tr('Document'), 'sheet': KitTexts.tr('Spreadsheet'),
        'slides': KitTexts.tr('Presentation'), 'text': KitTexts.tr('Text'), 'image': KitTexts.tr('Image'),
        'video': KitTexts.tr('Video'), 'audio': KitTexts.tr('Audio'), 'archive': KitTexts.tr('Archive'),
        'code': KitTexts.tr('Source code'), 'web': KitTexts.tr('Web page'), 'mail': KitTexts.tr('Email'),
        'book': KitTexts.tr('E-book'), 'program': KitTexts.tr('Program'), 'file': KitTexts.tr('File'),
        'folder': KitTexts.tr('Folder'),
    }
    return labels[kind]


def _hue(kind, dark):
    return QColor(HUES[kind][1 if dark else 0])


def _page(painter, p, hue):
    """Sheet 7..25 × 3..29 with a folded corner; returns the inner area."""
    outline = QPainterPath()
    outline.moveTo(7, 3)
    outline.lineTo(19, 3)
    outline.lineTo(25, 9)
    outline.lineTo(25, 29)
    outline.lineTo(7, 29)
    outline.closeSubpath()
    painter.setPen(QPen(p.color('file_line'), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(p.color('file_paper'))
    painter.drawPath(outline)
    ear = QPainterPath()
    ear.moveTo(19, 3)
    ear.lineTo(19, 9)
    ear.lineTo(25, 9)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(ear)


def _lines(painter, colour, rows, *, left=10.5, right=21.5, width=2.0):
    painter.setPen(QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for y, end in rows:
        painter.drawLine(QPointF(left, y), QPointF(end if end else right, y))


def _band(painter, hue, y=19, height=7):
    """Coloured band across the sheet (mark of the type, visible at 16 px too)."""
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(hue)
    painter.drawRoundedRect(QRectF(4, y, 18, height), 1.5, 1.5)


def _draw(painter, kind, dark, size=32):
    p = tokens.DARK if dark else tokens.LIGHT
    hue = _hue(kind, dark)
    paper = p.color('file_paper')
    if kind == 'folder':
        path = QPainterPath()
        path.moveTo(3, 8)
        path.lineTo(12, 8)
        path.lineTo(15, 11)
        path.lineTo(29, 11)
        path.lineTo(29, 26)
        path.lineTo(3, 26)
        path.closeSubpath()
        painter.setPen(QPen(hue.darker(130), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(hue)
        painter.drawPath(path)
        painter.setBrush(hue.lighter(118))
        painter.drawRoundedRect(QRectF(3, 13.5, 26, 12.5), 1.5, 1.5)
        return
    if kind in ('image', 'video'):
        frame = QRectF(3, 6, 26, 20)
        painter.setPen(QPen(hue.darker(140) if not dark else hue, 1.5))
        if kind == 'image':
            sky = QColor('#cfe9f7') if not dark else QColor('#1f4b66')
            painter.setBrush(sky)
            painter.drawRoundedRect(frame, 2.5, 2.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#f2b705'))
            painter.drawEllipse(QPointF(22, 12), 2.8, 2.8)
            painter.setBrush(QColor('#2f8f5b') if not dark else QColor('#5cc48a'))
            painter.drawPolygon(QPolygonF([QPointF(4, 25), QPointF(12, 14), QPointF(19, 25)]))
            painter.setBrush(QColor('#1f6f47') if not dark else QColor('#3f9c69'))
            painter.drawPolygon(QPolygonF([QPointF(13, 25), QPointF(20, 17), QPointF(28, 25)]))
            painter.setPen(QPen(hue.darker(140) if not dark else hue, 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(frame, 2.5, 2.5)
        else:
            painter.setBrush(hue)
            painter.drawRoundedRect(frame, 2.5, 2.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(paper)
            for x in (5.5, 10.5, 15.5, 20.5, 25.5):
                painter.drawRect(QRectF(x - 1.2, 7.8, 2.4, 2))
                painter.drawRect(QRectF(x - 1.2, 22.2, 2.4, 2))
            painter.setBrush(QColor('#ffffff'))
            painter.drawPolygon(QPolygonF([QPointF(13, 12), QPointF(20.5, 16), QPointF(13, 20)]))
        return
    _page(painter, p, hue)
    ink = p.color('file_line')
    if kind == 'pdf':
        _lines(painter, ink, ((9, 17), (13, 0)))
        _band(painter, hue)
        if size < 24:
            return  # Letters are readable from 24 px on; below that the red band does the work.
        painter.setPen(QPen(QColor('#ffffff'), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        # "P" as a line, so that it stays sharp without a font.
        painter.drawLine(QPointF(7.5, 24.7), QPointF(7.5, 20.3))
        painter.drawArc(QRectF(6, 20.3, 3, 2.4), 90 * 16, -180 * 16)
        painter.drawLine(QPointF(12.5, 20.3), QPointF(12.5, 24.7))
        painter.drawArc(QRectF(10, 20.3, 5, 4.4), 90 * 16, -180 * 16)
        painter.drawLine(QPointF(17.5, 20.3), QPointF(17.5, 24.7))
        painter.drawLine(QPointF(17.5, 20.3), QPointF(20.3, 20.3))
        painter.drawLine(QPointF(17.5, 22.5), QPointF(19.8, 22.5))
    elif kind == 'word':
        _lines(painter, hue, ((9, 17),), width=2.8)
        _lines(painter, hue, ((14, 0), (18, 0), (22, 0), (26, 17)), width=2.0)
    elif kind == 'sheet':
        painter.setPen(QPen(hue, 1.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(10, 12, 12, 13))
        for y in (16.3, 20.6):
            painter.drawLine(QPointF(10, y), QPointF(22, y))
        painter.drawLine(QPointF(14.5, 12), QPointF(14.5, 25))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(hue)
        painter.drawRect(QRectF(10, 12, 12, 4.3))
    elif kind == 'slides':
        painter.setPen(QPen(hue, 1.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(9.5, 12, 13, 9.5), 1, 1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(hue)
        painter.drawRect(QRectF(12, 16.5, 2.2, 3.5))
        painter.drawRect(QRectF(15.4, 14.5, 2.2, 5.5))
        painter.drawRect(QRectF(18.8, 15.5, 2.2, 4.5))
        _lines(painter, ink, ((25, 18),))
    elif kind == 'text':
        _lines(painter, ink, ((10, 17), (14, 0), (18, 0), (22, 0), (26, 18)), width=1.6)
    elif kind == 'audio':
        painter.setPen(QPen(hue, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(13.5, 23), QPointF(13.5, 13))
        painter.drawLine(QPointF(13.5, 13), QPointF(20.5, 11))
        painter.drawLine(QPointF(20.5, 11), QPointF(20.5, 21))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(hue)
        painter.drawEllipse(QPointF(11.8, 23.2), 2.4, 1.9)
        painter.drawEllipse(QPointF(18.8, 21.2), 2.4, 1.9)
    elif kind == 'archive':
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(hue)
        for i, y in enumerate((4.5, 7, 9.5, 12, 14.5)):
            painter.drawRect(QRectF(13 if i % 2 else 15, y, 2, 2))
        painter.drawRoundedRect(QRectF(12.5, 17, 5, 7), 1, 1)
        painter.setBrush(paper)
        painter.drawRect(QRectF(13.8, 20, 2.4, 2.2))
    elif kind == 'code':
        painter.setPen(QPen(hue, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPolyline(QPolygonF([QPointF(13, 14), QPointF(10, 18), QPointF(13, 22)]))
        painter.drawPolyline(QPolygonF([QPointF(19, 14), QPointF(22, 18), QPointF(19, 22)]))
        painter.drawLine(QPointF(17.3, 13), QPointF(14.7, 23))
    elif kind == 'web':
        painter.setPen(QPen(hue, 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(16, 18.5), 6, 6)
        painter.drawEllipse(QPointF(16, 18.5), 2.6, 6)
        painter.drawLine(QPointF(10, 18.5), QPointF(22, 18.5))
    elif kind == 'mail':
        painter.setPen(QPen(hue, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(9.5, 13, 13, 10))
        painter.drawPolyline(QPolygonF([QPointF(9.5, 13), QPointF(16, 18.5), QPointF(22.5, 13)]))
    elif kind == 'book':
        painter.setPen(QPen(hue, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(QPolygonF([QPointF(16, 15), QPointF(11, 13), QPointF(10, 13), QPointF(10, 23.5), QPointF(16, 25), QPointF(22, 23.5), QPointF(22, 13), QPointF(21, 13), QPointF(16, 15)]))
        painter.drawLine(QPointF(16, 15), QPointF(16, 25))
    elif kind == 'program':
        painter.setPen(QPen(hue, 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(9.5, 13, 13, 11), 1.2, 1.2)
        painter.drawLine(QPointF(9.5, 16), QPointF(22.5, 16))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(hue)
        painter.drawEllipse(QPointF(11.5, 14.5), .7, .7)
        painter.drawEllipse(QPointF(13.5, 14.5), .7, .7)
    else:
        _lines(painter, ink, ((14, 0), (18, 18)), width=1.4)


def file_pixmap(kind, widget=None, *, size=20, ratio=2.0, dark=None):
    if kind not in KINDS:
        raise KeyError(f'Unknown file kind: {kind}')
    dark = tokens.is_dark(widget) if dark is None else dark
    image = QPixmap(round(size * ratio), round(size * ratio))
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 32, size / 32)
    _draw(painter, kind, dark, size)
    painter.end()
    return image


def file_icon(kind, widget=None, *, size=20):
    result = QIcon()
    result.addPixmap(file_pixmap(kind, widget, size=size))
    return result
