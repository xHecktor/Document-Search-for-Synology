"""Synchronous notices and questions using the shared dialog components."""
from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QMessageBox as NativeMessageBox
from .kit import Section, Hint, Button, ButtonRow, tokens

StandardButton = NativeMessageBox.StandardButton


class MessageDialogTexts(QObject):
    pass


CAPTIONS = {
    StandardButton.Ok: lambda: MessageDialogTexts.tr("OK"), StandardButton.Yes: lambda: MessageDialogTexts.tr("Yes"),
    StandardButton.No: lambda: MessageDialogTexts.tr("No"), StandardButton.Cancel: lambda: MessageDialogTexts.tr("Cancel"),
    StandardButton.Close: lambda: MessageDialogTexts.tr("Close"), StandardButton.Save: lambda: MessageDialogTexts.tr("Save"),
    StandardButton.Discard: lambda: MessageDialogTexts.tr("Discard"), StandardButton.Retry: lambda: MessageDialogTexts.tr("Try again"),
    StandardButton.Abort: lambda: MessageDialogTexts.tr("Cancel"), StandardButton.Ignore: lambda: MessageDialogTexts.tr("Ignore"),
    StandardButton.Apply: lambda: MessageDialogTexts.tr("Apply"), StandardButton.YesToAll: lambda: MessageDialogTexts.tr("Yes to all"),
    StandardButton.NoToAll: lambda: MessageDialogTexts.tr("No to all"), StandardButton.Reset: lambda: MessageDialogTexts.tr("Reset"),
    StandardButton.RestoreDefaults: lambda: MessageDialogTexts.tr("Restore defaults"), StandardButton.Help: lambda: MessageDialogTexts.tr("Help"),
    StandardButton.Open: lambda: MessageDialogTexts.tr("Open"), StandardButton.SaveAll: lambda: MessageDialogTexts.tr("Save all"),
}


class MessageDialog(QDialog):
    def __init__(self, parent, title, text, buttons, default=StandardButton.NoButton,*,checkbox_text="",checkbox_default=False,checkbox_visible=True,captions=None):
        super().__init__(parent)
        self.setWindowTitle(title); self.setModal(True)
        choices=[key for key in CAPTIONS if buttons & key] or [StandardButton.Ok]
        self.chosen=next((key for key in (StandardButton.Cancel,StandardButton.No,StandardButton.Close) if key in choices),StandardButton.Ok)
        if default not in choices: default=choices[0]
        layout=QVBoxLayout(self); layout.setContentsMargins(*([tokens.SPACE_XL]*4)); layout.setSpacing(tokens.SPACE_L)
        layout.setProperty('marginMode','kit');layout.setProperty('spacingMode','inherited')
        section=Section(title); self.message=Hint(text); self.message.setTextFormat(Qt.TextFormat.PlainText)
        section.add(self.message); layout.addWidget(section)
        from .kit import CheckBox
        self.checkbox=CheckBox(checkbox_text);self.checkbox.setChecked(checkbox_default);self.checkbox.setVisible(bool(checkbox_text) and checkbox_visible);section.add(self.checkbox)
        self.buttons={}
        for key in choices:
            button=Button((captions or {}).get(key) or CAPTIONS[key](),primary=key==default); self.buttons[key]=button
            button.setDefault(key==default); button.clicked.connect(lambda checked=False,key=key:self.choose(key))
        layout.addWidget(ButtonRow(list(self.buttons.values())))
        self.resize(640,max(190,self.sizeHint().height()))

    def checkbox_checked(self):return self.checkbox.isChecked()

    def choose(self, key):
        self.chosen=key; self.accept()


class MessageBox:
    """The existing static message API; return values remain Qt StandardButton."""
    StandardButton=StandardButton
    Yes=StandardButton.Yes; No=StandardButton.No; Ok=StandardButton.Ok; Cancel=StandardButton.Cancel

    @staticmethod
    def question(parent,title,text,buttons=StandardButton.Yes|StandardButton.No,defaultButton=StandardButton.NoButton):
        dialog=MessageDialog(parent,title,text,buttons,defaultButton)
        dialog.exec(); result=dialog.chosen; dialog.deleteLater(); return result

    @staticmethod
    def information(parent,title,text,buttons=StandardButton.Ok,defaultButton=StandardButton.NoButton):
        return MessageBox.question(parent,title,text,buttons,defaultButton)

    warning=information
    critical=information

    @staticmethod
    def about_dialog(parent, title, text, *, captions=None):
        dialog=MessageDialog(parent,title,text,StandardButton.Ok,captions=captions)
        dialog.message.setTextFormat(Qt.TextFormat.RichText);dialog.message.setOpenExternalLinks(True)
        return dialog

    @staticmethod
    def about(parent,title,text):
        dialog=MessageBox.about_dialog(parent,title,text)
        dialog.exec();dialog.deleteLater()
