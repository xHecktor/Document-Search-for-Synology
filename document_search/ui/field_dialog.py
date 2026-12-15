"""Small labelled editors with inline validation and explicit actions."""
from .kit import NumberField, TextField
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QDialog
from .theme import apply_theme
from .kit import Section, Form, Button, ButtonRow, Banner, Choice
from .dialog_kit import dialog_layout


NO_TEXT = ''  # the error banner starts empty


class FieldDialogTexts(QObject):
    pass


class FieldDialog(QDialog):
    def __init__(self,parent,title,label,editor,validator=None):
        super().__init__(parent)
        self.setWindowTitle(title);self.editor=editor;self.validator=validator
        layout=dialog_layout(self);section=Section(title);layout.addWidget(section);form=Form();section.add(form);form.add_row(label,editor)
        self.error_banner=Banner(kind='error',text=NO_TEXT);self.error=self.error_banner.text;layout.addWidget(self.error_banner);self.error_banner.hide()
        save=Button(FieldDialogTexts.tr('Save'),primary=True);self.save_button=save;cancel=Button(FieldDialogTexts.tr('Cancel'))
        save.clicked.connect(self.accept);cancel.clicked.connect(self.reject)
        layout.addStretch(1);layout.addWidget(ButtonRow([cancel,save]))
        apply_theme(self);self.resize(self.fontMetrics().horizontalAdvance('M')*38,self.sizeHint().height())
        editor.setFocus()
        if isinstance(editor,TextField):editor.selectAll();editor.returnPressed.connect(self.accept)
    def accept(self):
        value=self.value()
        error=self.validator(value) if self.validator else ''
        self.error.setText(error or '')
        self.error_banner.setVisible(bool(error))
        if not error:super().accept()
    def value(self):
        if isinstance(self.editor,TextField):return self.editor.text().strip()
        if isinstance(self.editor,NumberField):return self.editor.value()
        return self.editor.currentText()
    @staticmethod
    def getText(parent,title,label,*,text='',validator=None):
        field=TextField(text);field.setMaxLength(160)
        dialog=FieldDialog(parent,title,label,field,validator or (lambda value:'' if value else FieldDialogTexts.tr('Please enter a name.')))
        ok=dialog.exec()==QDialog.DialogCode.Accepted
        return dialog.value(),ok
    @staticmethod
    def getInt(parent,title,label,value=0,minimum=0,maximum=100):
        field=NumberField();field.setRange(minimum,maximum);field.setValue(value)
        dialog=FieldDialog(parent,title,label,field)
        ok=dialog.exec()==QDialog.DialogCode.Accepted
        return dialog.value(),ok
    @staticmethod
    def getItem(parent,title,label,items,current=0,editable=False):
        field=Choice();field.addItems(items);field.setCurrentIndex(current);field.setEditable(editable)
        dialog=FieldDialog(parent,title,label,field)
        ok=dialog.exec()==QDialog.DialogCode.Accepted
        return dialog.value(),ok
