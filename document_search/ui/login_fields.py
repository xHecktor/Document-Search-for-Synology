"""Shared DSM credential fields; passwords and one-time codes stay transient."""
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QWidget,QVBoxLayout
from .kit import Form,Hint,TextField,CheckBox


class LoginFieldsTexts(QObject):
    pass


class LoginFields(QWidget):
    def __init__(self,config,*,has_device=False):
        super().__init__()
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        #: %1 is the user name, %2 the NAS address.
        self.identity=Hint(LoginFieldsTexts.tr("%1 · %2").replace('%2',config.dsm_url).replace('%1',config.username));layout.addWidget(self.identity)
        self.form=Form();layout.addWidget(self.form)
        self.password=TextField();self.password.setEchoMode(TextField.EchoMode.Password)
        self.form.add_row(LoginFieldsTexts.tr("Password"),self.password)
        self.otp=TextField();self.otp.setMaxLength(6)
        self.otp_row=self.form.add_row(LoginFieldsTexts.tr("Two-factor code"),self.otp);self.otp_row.set_visible(False)
        self.trust=CheckBox(LoginFieldsTexts.tr("Trust this device"));self.trust.setChecked(has_device)
        self.remember=CheckBox(LoginFieldsTexts.tr("Remember password"))
        self.form.add_row('',self.trust);self.form.add_row('',self.remember)
        layout.addWidget(Hint(LoginFieldsTexts.tr("The app asks for the two-factor code only when DSM requires it. It is never saved.")))

    def take_credentials(self):
        password=self.password.text();self.password.clear()
        return password,None

    def clear(self):
        self.password.clear();self.otp.clear();self.otp_row.set_visible(False)
