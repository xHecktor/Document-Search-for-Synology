"""Reusable non-editable multi-selection for global, job and model settings."""
from .kit import Button
from .kit import ListWidget

from .theme import set_margins,relative_font

from PySide6.QtCore import QObject,Qt,QTimer,Signal
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import QWidget, QVBoxLayout, QListWidgetItem, QLabel, QSizePolicy
from ..ocr.languages import languages


class OcrLanguagesTexts(QObject):
    pass


def abbyy_languages():
    return OcrLanguagesTexts.tr("The Hot Folder task sets the languages")


class OcrLanguages(QWidget):
    textChanged=Signal(str)
    proof_requested=Signal(str)
    manage_requested=Signal(str)

    def __init__(self,value='deu+eng',parent=None,*,engine='auto',states=None):
        super().__init__(parent)
        self._codes=list(dict.fromkeys(filter(None,value.split('+'))))
        self.engine=engine;self.plain=False
        self.states=states or {}
        layout=QVBoxLayout(self);set_margins(layout, 'flat')
        self.button=Button();self.button.setCheckable(True)
        self.button.setAccessibleName(OcrLanguagesTexts.tr("Choose OCR languages"))
        self.button.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.button.setMinimumWidth(0)
        layout.addWidget(self.button)
        self.list=ListWidget();self.list.setAccessibleName(OcrLanguagesTexts.tr("OCR language selection"))
        self.list.setMinimumWidth(self.fontMetrics().horizontalAdvance(OcrLanguagesTexts.tr("Installed, present"))+self.fontMetrics().height()*3)
        self.list.setMaximumHeight(self.fontMetrics().lineSpacing()*9)
        layout.addWidget(self.list);self.list.hide()
        self.hint=QLabel()
        self.hint.setWordWrap(True);layout.addWidget(self.hint);self.hint.hide()
        self.manage=Button(OcrLanguagesTexts.tr("Manage languages …"))
        self.manage.clicked.connect(lambda:self.manage_requested.emit('paddleocr' if self.engine=='paddleocr' else 'tesseract'))
        layout.addWidget(self.manage)
        self.button.toggled.connect(self.expand)
        self.list.itemChanged.connect(self.selected)
        self.refresh()

    def set_plain(self,enabled=True):
        self.plain=enabled
        if not hasattr(self,'plain_summary'):
            from PySide6.QtWidgets import QHBoxLayout
            self.plain_host=QWidget();row=QHBoxLayout(self.plain_host);row.setContentsMargins(0,0,0,0);self.plain_summary=QLabel();self.plain_summary.setWordWrap(True);row.addWidget(self.plain_summary,1);row.addWidget(self.manage);self.layout().addWidget(self.plain_host)
        self.plain_host.setVisible(enabled);self.apply_plain()
    def apply_plain(self):
        if not self.plain:return
        self.button.hide();self.list.hide();self.hint.hide();self.plain_summary.setText(abbyy_languages() if self.engine=='abbyy' else self.button.text());self.manage.setVisible(self.engine!='abbyy')

    def expand(self,checked):
        if self.engine=='abbyy':return
        self.list.setVisible(checked);self.hint.setVisible(checked)

    def text(self):return '+'.join(self._codes)

    def setText(self,value):
        self._codes=list(dict.fromkeys(filter(None,value.split('+'))))
        self.refresh();self.textChanged.emit(self.text())

    def set_engine(self,engine,states=None):
        self.engine=engine
        if states is not None:self.states=states
        self.refresh()

    def refresh(self):
        if self.engine=='abbyy':
            self.button.hide();self.list.hide();self.manage.hide()
            self.hint.setText(abbyy_languages());self.hint.show();self.apply_plain();return
        entries=languages(self.engine,self.states,self.text())
        signature=(self.engine,self.text(),tuple(entries))
        self.button.show();self.manage.show();self.list.setVisible(self.button.isChecked())
        self.hint.setText(OcrLanguagesTexts.tr("Only installed languages. Saved languages that are missing or not supported stay available for deselection. The selection installs no models."))
        self.hint.setVisible(self.button.isChecked())
        if signature==getattr(self,'_entries_signature',None):self.apply_plain();return
        if getattr(self,'_item_changing',False):
            # Qt is still inside the clicked item's setData(); rebuilding now would
            # destroy that item. Rebuild once the signal has returned.
            QTimer.singleShot(0,self,self.refresh);return
        self._entries_signature=signature
        self.list.blockSignals(True)
        # QListWidget.clear() destroys native items. Keep their Python wrappers
        # alive until that C++ destruction returns: Shiboken must not lose the
        # last parent-owned reference halfway through Object::destroy().
        old_items=[self.list.item(index) for index in range(self.list.count())]
        self.list.clear()
        del old_items
        names={row.code:row.name for row in entries}
        groups=(('PaddleOCR','paddleocr'),('Tesseract','tesseract')) if self.engine=='auto' else (('',self.engine),)
        for title,key in groups:
            if title:
                header=QListWidgetItem(title)
                header.setFlags(Qt.ItemFlag.NoItemFlags);relative_font(header,bold=True)
                self.list.addItem(header)
            # In automatic mode a language appears under each applicable engine;
            # its selected state is one shared, preserved configuration value.
            rows=languages(key,self.states,self.text())
            visible=[row for row in rows if row.installed or row.code in self._codes]
            if not visible:
                empty=QListWidgetItem(OcrLanguagesTexts.tr("No installed languages detected"))
                empty.setFlags(Qt.ItemFlag.NoItemFlags);self.list.addItem(empty)
            for language in visible:
                from .theme import language_state,color
                state,caption=language_state(language)
                item=QListWidgetItem(language.name if language.ready else OcrLanguagesTexts.tr("%1 · %2").replace('%2',caption).replace('%1',language.name))
                if not language.ready:item.setForeground(QBrush(color(self,state)))
                item.setData(Qt.ItemDataRole.UserRole,language.code)
                item.setToolTip(OcrLanguagesTexts.tr("%1 (%2): %3").replace('%3',language.status).replace('%2',language.code).replace('%1',language.name))
                item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if language.code in self._codes else Qt.CheckState.Unchecked)
                self.list.addItem(item)
        self.list.blockSignals(False)
        text=', '.join(names.get(code,code) for code in self._codes) or OcrLanguagesTexts.tr("Choose languages")
        self.button.setText(text);self.button.setToolTip(text);self.apply_plain()

    def selected(self,item):
        code=item.data(Qt.ItemDataRole.UserRole)
        if not code:return
        chosen=item.checkState()==Qt.CheckState.Checked
        if item.checkState()==Qt.CheckState.Checked:
            if code not in self._codes:self._codes.append(code)
        elif code in self._codes:self._codes.remove(code)
        self._item_changing=True
        try:self.refresh();self.textChanged.emit(self.text())
        finally:self._item_changing=False
        if chosen:self.proof_requested.emit(code)
