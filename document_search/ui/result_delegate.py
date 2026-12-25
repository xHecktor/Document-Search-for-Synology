"""Native storage badges, file types and safely marked NAS excerpts."""

from PySide6.QtCore import QSize, Qt, QRectF
from PySide6.QtGui import QPalette, QColor, QFontMetrics, QFont, QIcon, QTextLayout, QTextOption, QTextCharFormat
from PySide6.QtWidgets import QStyle, QStyleOptionViewItem
from .results_model import DECORATION_ROLE, DISPLAY_ROLE, FILE_KIND_ROLE, LABEL_COLORS_ROLE, ResultsModel, ResultsProxy
from .result_paint_metrics import measure
from .theme import selection_bar
from .kit.table import KitDelegate, CELL_PADDING
from .kit import tokens
from ..search.highlights import snippet_parts


def snippet_lines(text, font, width, max_lines=2):
    """Return the actual painted text parts, wrapping with their bold metrics."""
    metrics=QFontMetrics(font)
    chars=cut_to_first_match(marked_chars(text),metrics,width)
    if not chars:return ()
    bold=QFont(font);bold.setWeight(QFont.Weight.DemiBold)
    ranges=wrapped_ranges(chars,font,width,max_lines)
    lines=[]
    for number,(start,end) in enumerate(ranges):
        values=chars[start:end]
        while values and values[-1][0]==' ':values.pop()
        if number==len(ranges)-1 and end<len(chars):
            def measured():return sum(QFontMetrics(bold if marked else font).horizontalAdvance(part) for part,marked in grouped(values))
            while values and measured()+metrics.horizontalAdvance('…')>width:values.pop()
            while values and values[-1][0]==' ':values.pop()
            values.append(('…',False))
        lines.append(tuple(grouped(values)))
    return tuple(lines)


def marked_chars(text):
    """``[(character, marked), …]`` with single spaces and "…" for a leading "..."."""
    import re
    chars=[]
    for value,marked in snippet_parts(text):
        for char in re.sub(r'\s+',' ',value):
            if char==' ' and (not chars or chars[-1][0]==' '):continue
            chars.append((char,marked))
    while chars and chars[-1][0]==' ':chars.pop()
    if ''.join(char for char,_ in chars[:3])=='...':chars=[('…',False),*chars[3:]]
    return chars


def cut_to_first_match(chars, metrics, width):
    """Keep a distant first match in the two-line excerpt. This explicitly cuts
    the beginning, so mark that cut rather than implying the source starts here."""
    first=next((i for i,(_,marked) in enumerate(chars) if marked),0)
    if not first or metrics.horizontalAdvance(''.join(c for c,_ in chars[:first]))<=width:return chars
    low,high=0,first
    while low<high:
        middle=(low+high)//2
        if metrics.horizontalAdvance(''.join(c for c,_ in chars[middle:first]))>width/2:low=middle+1
        else:high=middle
    cut=low
    while cut<first and chars[cut][0]!=' ':cut+=1
    while cut<first and chars[cut][0]==' ':cut+=1
    return [('…',False),(' ',False),*chars[cut:]]


def wrapped_ranges(chars, font, width, max_lines):
    """``[(start, end), …]`` in ``chars`` per line; Qt counts in UTF-16 units."""
    from bisect import bisect_left
    utf16=[0]
    for char,_ in chars:utf16.append(utf16[-1]+(2 if ord(char)>0xffff else 1))
    layout=QTextLayout(''.join(char for char,_ in chars),font);option=QTextOption();option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere);layout.setTextOption(option)
    formats=[];start=0
    for part,marked in grouped(chars):
        end=start+len(part)
        if marked:
            item=QTextLayout.FormatRange();item.start=utf16[start];item.length=utf16[end]-utf16[start];item.format=QTextCharFormat();item.format.setFontWeight(QFont.Weight.DemiBold);formats.append(item)
        start=end
    layout.setFormats(formats)
    ranges = []
    layout.beginLayout()
    try:
        for _ in range(max_lines):
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(max(1, width))
            ranges.append((bisect_left(utf16, line.textStart()),
                           bisect_left(utf16, line.textStart() + line.textLength())))
    finally:
        layout.endLayout()
    return ranges


def grouped(chars):
    """Neighbouring characters with the same mark as one part."""
    parts=[]
    for char,marked in chars:
        if parts and parts[-1][1]==marked:parts[-1]=(parts[-1][0]+char,marked)
        else:parts.append((char,marked))
    return parts


from .exceptions import SafePainting


class SafeResultDelegate(SafePainting, KitDelegate):
    def initStyleOption(self, option, index):
        model = index.model()
        if not isinstance(model, ResultsProxy) or not model.is_hit_row(index.row()):
            return super().initStyleOption(option, index)
        column = index.column()
        value = model.paint_role_data(index, DISPLAY_ROLE)
        option.text = value if isinstance(value, str) else self.displayText(value, option.locale)
        option.displayAlignment = self.view.kit_alignment(column)
        option.state &= ~QStyle.StateFlag.State_HasFocus
        icon = model.paint_role_data(index, DECORATION_ROLE) if column in (0, ResultsModel.ACCOUNT_COLUMN) else None
        option.icon = icon if icon is not None else QIcon()

    @measure('delegate_ms')
    def paint(self, painter, option, index):
        return super().paint(painter, option, index)

    @measure('kit_ms')
    def paint_cell(self, painter, option, index):
        return super().paint_cell(painter, option, index)


class SnippetDelegateContent(KitDelegate):
    def __init__(self, expanded, parent=None, *, max_lines=2):
        super().__init__(parent)
        self.expanded = expanded
        self.max_lines = max_lines
        self._file_icons = {}
        self._snippet_cache = {}
        self._snippet_frame = None
        self._background_only = False

    def eventFilter(self, watched, event):
        from PySide6.QtCore import QEvent

        if event.type() == QEvent.Type.Paint:
            self._snippet_frame = None
        return super().eventFilter(watched, event)

    def snippet_frame(self, font):
        frame = self._snippet_frame
        if frame is None or font != frame[0]:
            font = QFont(font)
            palette = tokens.palette(self.view)
            name_font = QFont(font)
            name_font.setBold(self.expanded or font.bold())
            marked_font = QFont(font)
            marked_font.setWeight(QFont.Weight.DemiBold)
            frame = self._snippet_frame = (font, name_font, marked_font, QFontMetrics(font),
                QFontMetrics(name_font), QFontMetrics(marked_font), self.view.palette().cacheKey(),
                self.view.devicePixelRatioF(), palette.color('mark'), palette.color('mark_text'))
        return frame

    def initStyleOption(self, option, index):
        # The result filename delegate supplies its own text. The Kit delegate
        # only needs the result's storage badge here for the underlying cell.
        if self._background_only and isinstance(index.model(), ResultsProxy):
            badge = index.data(Qt.ItemDataRole.DecorationRole)
            option.icon = badge if badge is not None else QIcon()
        else:
            super().initStyleOption(option, index)
        if self._background_only:
            self._file_style = QStyleOptionViewItem(option)
            option.text = ''

    @measure('kit_ms')
    def paint_base(self,painter,option,index):
        self._background_only=True
        try:super().paint(painter,option,index)
        finally:self._background_only=False

    def content_width(self,index):
        width=super().content_width(index)
        return width+tokens.ICON_SIZE+tokens.SPACE_S if index.data(Qt.ItemDataRole.UserRole) is not None else width

    def paint(self,painter,option,index):
        hit=index.data(Qt.ItemDataRole.UserRole)
        if hit is None:
            self.paint_group(painter, option, index)
            selection_bar(painter, option, index)
            return
        self.paint_base(painter,option,index)  # Kit keeps the supplied 16-px storage asset unchanged.
        opt = self._file_style
        text_rect=option.rect.adjusted(CELL_PADDING+(tokens.ICON_SIZE+tokens.SPACE_S if not opt.icon.isNull() else 0),0,-CELL_PADDING,0)
        from .icons import result_icon, result_icon_spec
        font, name_font, marked_font, metrics, name_metrics, mark_metrics, palette_key, dpr, mark, mark_text = self.snippet_frame(opt.font)
        kind = index.data(FILE_KIND_ROLE) or result_icon_spec(hit, None)[0]
        key = (kind, palette_key, dpr)
        if key not in self._file_icons:
            self._file_icons[key] = result_icon((kind, '', False), self.view, icon_side=tokens.ICON_SIZE)
        self._file_icons[key].paint(painter,text_rect.left(),option.rect.center().y()-tokens.ICON_SIZE//2,tokens.ICON_SIZE,tokens.ICON_SIZE)
        text_rect.setLeft(text_rect.left()+tokens.ICON_SIZE+tokens.SPACE_S)
        colors=index.data(LABEL_COLORS_ROLE) or ()
        selected=bool(option.state & QStyle.StateFlag.State_Selected)
        foreground=opt.palette.color(QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text)
        name = self.elided(name_metrics, name_font, hit.name, Qt.TextElideMode.ElideRight,
                           max(1, text_rect.width() - 12 * len(colors) - 6))
        baseline=text_rect.top()+8+metrics.ascent() if self.expanded else text_rect.center().y()+(name_metrics.ascent()-name_metrics.descent())//2+1
        painter.save()
        try:
            painter.setClipRect(option.rect);painter.setFont(name_font);painter.setPen(foreground);painter.drawText(text_rect.left(),baseline,name)
            x=text_rect.left()+name_metrics.horizontalAdvance(name)+6
            for color in colors:
                painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(color));painter.drawEllipse(x,baseline-8,8,8);x+=12
            if self.expanded:
                snippet = hit.snippets[0] if hit.snippets else ''
                cache_key = (snippet, font.key(), text_rect.width())
                if cache_key not in self._snippet_cache:
                    if len(self._snippet_cache) >= 512:
                        self._snippet_cache.pop(next(iter(self._snippet_cache)))
                    self._snippet_cache[cache_key] = snippet_lines(snippet, font, max(1, text_rect.width()), self.max_lines)
                for line in self._snippet_cache[cache_key]:
                    baseline+=metrics.lineSpacing();x=text_rect.left()
                    for part,marked in line:
                        part_metrics = mark_metrics if marked else metrics
                        width = part_metrics.horizontalAdvance(part)
                        if marked:
                            painter.fillRect(QRectF(x, baseline - part_metrics.ascent(), width, part_metrics.height()), mark)
                        painter.setFont(marked_font if marked else font)
                        painter.setPen(mark_text if marked else foreground)
                        painter.drawText(x, baseline, part)
                        x += width
        finally:
            painter.restore()
        selection_bar(painter, option, index)

    @measure('kit_ms')
    def paint_group(self, painter, option, index):
        return super().paint(painter, option, index)

    def sizeHint(self,option,index):
        return QSize(150,max(46,QFontMetrics(option.font).lineSpacing()*(self.max_lines+1)+12)) if self.expanded else super().sizeHint(option,index)


class SnippetDelegate(SafePainting, SnippetDelegateContent):
    @measure('delegate_ms')
    def paint(self, painter, option, index):
        return super().paint(painter, option, index)


def configure_result_delegates(table, snippets=False):
    default = SafeResultDelegate(table)
    filename = SnippetDelegate(snippets, table, max_lines=2)
    table.setItemDelegate(default)
    table.setItemDelegateForColumn(0, filename)
    table.viewport()._uses_result_delegates = True
