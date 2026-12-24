"""Read-only text presentation, including line numbers and display formatting."""
from .kit import TextArea
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from PySide6.QtCore import Qt,QRect,QSize
from PySide6.QtGui import QPainter,QFontMetrics
from PySide6.QtWidgets import QWidget
from .theme import fixed_font,color,SPACE


def display_text(text,name):
    try:
        suffix=Path(name).suffix.casefold()
        if suffix=='.json':return json.dumps(json.loads(text),ensure_ascii=False,indent=2)
        if suffix=='.xml':
            root=ET.fromstring(text);ET.indent(root,space='  ')
            return ET.tostring(root,encoding='unicode')
    except (ValueError,ET.ParseError,RecursionError):pass
    return text


class LineNumbers(QWidget):
    def __init__(self,editor):super().__init__(editor);self.editor=editor
    def sizeHint(self):return QSize(self.editor.number_width(),0)
    def paintEvent(self,event):self.editor.paint_numbers(event)


class TextPreview(TextArea):
    def __init__(self,parent=None):
        super().__init__(parent=parent,read_only=True);self.setFont(fixed_font(self))
        self.numbers=LineNumbers(self)
        self.blockCountChanged.connect(self.update_number_width)
        self.updateRequest.connect(self.update_numbers)
        self.update_number_width()
    def set_page_mode(self,enabled):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QPalette,QColor
        from .kit import tokens
        self.page_mode=enabled;self.numbers.setVisible(not enabled)
        palette=self.palette();colors=tokens.palette(self)
        palette.setColor(QPalette.ColorRole.Base,QColor(tokens.LIGHT.card if enabled else colors.card))
        palette.setColor(QPalette.ColorRole.Text,QColor(tokens.LIGHT.text if enabled else colors.text))
        self.setPalette(palette);self.setFont(QApplication.font() if enabled else fixed_font(self))
        self.document().setDocumentMargin(32 if enabled else 4);self.update_number_width()
    def number_width(self):
        return QFontMetrics(self.document().defaultFont()).horizontalAdvance('9'*len(str(max(1,self.blockCount()))))+SPACE*2
    def update_number_width(self,*args):
        width=16 if getattr(self,'page_mode',False) else self.number_width();self.setViewportMargins(width,16 if getattr(self,'page_mode',False) else 0,16 if getattr(self,'page_mode',False) else 0,16 if getattr(self,'page_mode',False) else 0)
        area=self.contentsRect();self.numbers.setGeometry(QRect(area.left(),area.top(),width,area.height()))
    def update_numbers(self,rect,dy):
        if dy:self.numbers.scroll(0,dy)
        else:self.numbers.update(0,rect.y(),self.numbers.width(),rect.height())
        if rect.contains(self.viewport().rect()):self.update_number_width()
    def resizeEvent(self,event):
        super().resizeEvent(event);area=self.contentsRect()
        self.numbers.setGeometry(QRect(area.left(),area.top(),self.number_width(),area.height()))
    def paint_numbers(self,event):
        with QPainter(self.numbers) as painter:
            painter.setFont(self.document().defaultFont())
            painter.fillRect(event.rect(),color(self,'background'));painter.setPen(color(self,'muted'))
            block=self.firstVisibleBlock();number=block.blockNumber()
            top=round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
            while block.isValid() and top<=event.rect().bottom():
                height=round(self.blockBoundingRect(block).height())
                if block.isVisible() and top+height>=event.rect().top():
                    painter.drawText(0,top,self.numbers.width()-SPACE,QFontMetrics(self.document().defaultFont()).height(),Qt.AlignmentFlag.AlignRight,str(number+1))
                top+=height;block=block.next();number+=1
    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type() in (event.Type.FontChange,event.Type.PaletteChange,event.Type.StyleChange) and getattr(self,'_point_size',None) is not None:
            self.set_font_size(self._point_size)
    def set_font_size(self,value):
        self._point_size=value
        font=self.document().defaultFont();font.setPointSize(value)
        self.document().setDefaultFont(font);self.update_number_width()
        self.numbers.update();self.updateGeometry()
    def set_wrap(self,enabled):
        self.setLineWrapMode(TextArea.LineWrapMode.WidgetWidth if enabled else TextArea.LineWrapMode.NoWrap)
