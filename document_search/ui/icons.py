"""Small glyph icons with descriptive QAction text and native accessible buttons."""

from .theme import color as theme_color

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QIcon, QPainter, QPalette


_SECTION_ICONS = {}


def section_icon(name):
    """Pfeil der Abschnittsköpfe aus dem Baukasten (einmal je Name gezeichnet)."""
    if name not in _SECTION_ICONS:
        from .kit import icons
        _SECTION_ICONS[name] = icons.icon(name)
    return _SECTION_ICONS[name]


def glyph_icon(text, widget):
    image = QPixmap(32, 32)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as painter:
        painter.setPen(widget.palette().color(QPalette.ColorRole.WindowText))
        from .theme import glyph_font
        font = glyph_font(widget,image.height())
        painter.setFont(font)
        painter.drawText(image.rect(), Qt.AlignmentFlag.AlignCenter, text)
    return QIcon(image)


def color_dot(color):
    from PySide6.QtGui import QColor
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(3, 3, 10, 10)
    return QIcon(pixmap)


def result_icon_spec(hit, path, *, merged=False):
    """Cache key and testable meaning, separate from rasterization."""
    from ..drive.paths import Availability
    from ..storage_status import storage_status
    extension = hit.extension.casefold() or hit.name.rsplit('.', 1)[-1].casefold()
    from .kit.file_icons import file_kind
    kind = file_kind(extension,is_dir=hit.is_dir)
    status = storage_status(path,hit) if hit.readable else None
    online = bool(path and path.availability==Availability.ONLINE)
    return kind, status.icon if status else '', online



def result_icon(spec, widget, *, icon_side=None):
    """Preserve file type and overlay exactly one proven storage status."""
    from PySide6.QtCore import QPointF, QRectF, QSize
    from PySide6.QtGui import QColor, QPen, QPolygonF
    from PySide6.QtWidgets import QStyle
    kind, status, online = spec
    from .kit.file_icons import file_pixmap
    side = max(16, icon_side or widget.fontMetrics().height())
    badge_side = 16
    gap = max(1, side // 8)
    width = side + badge_side + gap if status else side
    dpr = widget.devicePixelRatioF()
    image = QPixmap(QSize(round(width*dpr), round(side*dpr)))
    image.setDevicePixelRatio(dpr)
    image.fill(Qt.GlobalColor.transparent)
    file_layer = file_pixmap(kind, widget, size=side)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.drawPixmap(0, 0, file_layer)
        if status:
            draw_badge(painter, QRectF(side + gap, (side - badge_side) // 2, badge_side, badge_side), status)
    return QIcon(image)


def thumbnail_badge(hit, path):
    from ..storage_status import storage_status
    status = storage_status(path,hit) if hit.readable else None
    return status.icon if status else ''


def draw_badge(painter, rect, kind):
    from .storage_icons import draw_status_badge
    draw_status_badge(painter, rect, kind)


SYMBOL_LEGEND = ('Speicherstatus: Nur online; Lokal verfügbar; Dauerhaft lokal; '
    'Über Netzwerk erreichbar; In unserer Zwischenspeicher. '
    'Ohne geprüften Speicherzustand kein Statussymbol. '
    'Vollgrün zeigt auch verifizierten lokalen Inhalt ohne Pin-Behauptung. '
    'Herkunft und Kennzeichnungen stehen separat; das Dateitypsymbol bleibt erhalten.')
