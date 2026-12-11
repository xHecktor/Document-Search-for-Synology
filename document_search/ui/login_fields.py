"""Shared DSM credential fields; passwords and one-time codes stay transient."""
from PySide6.QtWidgets import QWidget,QVBoxLayout
from .kit import Form,Hint,TextField,CheckBox


class LoginFields(QWidget):
    def __init__(self,config,*,has_device=False):
        super().__init__()
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        self.identity=Hint(f'{config.username} · {config.dsm_url}');layout.addWidget(self.identity)
        self.form=Form();layout.addWidget(self.form)
        self.password=TextField();self.password.setEchoMode(TextField.EchoMode.Password)
        self.form.add_row('Passwort',self.password)
        self.otp=TextField();self.otp.setMaxLength(6)
        self.otp_row=self.form.add_row('Zwei-Faktor-Code',self.otp);self.otp_row.set_visible(False)
        self.trust=CheckBox('Diesem Gerät vertrauen');self.trust.setChecked(has_device)
        self.remember=CheckBox('Passwort speichern')
        self.form.add_row('',self.trust);self.form.add_row('',self.remember)
        layout.addWidget(Hint('Den Zwei-Faktor-Code fragt die App nur ab, wenn DSM ihn verlangt. Er wird nie gespeichert.'))

    def take_credentials(self):
        password=self.password.text();self.password.clear()
        return password,None

    def clear(self):
        self.password.clear();self.otp.clear();self.otp_row.set_visible(False)
