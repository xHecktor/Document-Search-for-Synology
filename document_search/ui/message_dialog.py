"""Synchronous notices and questions using the shared dialog components."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QMessageBox as NativeMessageBox
from .kit import Section, Hint, Button, ButtonRow, tokens

StandardButton = NativeMessageBox.StandardButton
CAPTIONS = {
    StandardButton.Ok: 'OK', StandardButton.Yes: 'Ja', StandardButton.No: 'Nein',
    StandardButton.Cancel: 'Abbrechen', StandardButton.Close: 'Schließen',
    StandardButton.Save: 'Speichern', StandardButton.Discard: 'Verwerfen',
    StandardButton.Retry: 'Erneut versuchen', StandardButton.Abort: 'Abbrechen',
    StandardButton.Ignore: 'Ignorieren', StandardButton.Apply: 'Anwenden',
    StandardButton.YesToAll: 'Ja, für alle', StandardButton.NoToAll: 'Nein, für alle',
    StandardButton.Reset: 'Zurücksetzen', StandardButton.RestoreDefaults: 'Standard wiederherstellen',
    StandardButton.Help: 'Hilfe', StandardButton.Open: 'Öffnen', StandardButton.SaveAll: 'Alle speichern',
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
            button=Button((captions or {}).get(key,CAPTIONS[key]),primary=key==default); self.buttons[key]=button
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
