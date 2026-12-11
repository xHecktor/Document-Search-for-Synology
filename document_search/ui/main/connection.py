"""Connection presentation and authentication, independent of MainWindow."""
from dataclasses import dataclass
from datetime import datetime
import time
from urllib.parse import urlsplit
from PySide6.QtCore import QObject,Signal,QTimer,QEvent
from PySide6.QtWidgets import QDialog,QWidget
from ...errors import SearchError
from ..dialogs import LoginDialog
from ..theme import role,set_property
from ..kit import StatusButton
from .runtime import Runtime


@dataclass(frozen=True)
class ConnectionPresentation:
    text: str
    state: str
    connected: bool


def connection_presentation(text,*,demo=False):
    if demo:text='Demo · keine NAS-Verbindung'
    state=('connected' if text.startswith('Verbunden') else 'demo' if demo
           else 'checking' if any(word in text for word in ('geprüft','prüft','läuft'))
           else 'error' if any(word in text for word in ('abgelaufen','erreichbar')) else 'signed_out')
    return ConnectionPresentation(text,state,text.startswith('Verbunden'))


@dataclass(frozen=True)
class ConnectionControls:
    button: StatusButton
    information: tuple
    dialog_parent: QWidget


class ConnectionController(QObject):
    otp_requested=Signal(object)
    state_changed=Signal(str,str)
    request_started=Signal(str,object)
    status_changed=Signal(str)
    presentation_changed=Signal()
    reauthentication_changed=Signal(bool)

    def __init__(self,runtime: Runtime,controls: ConnectionControls):
        super().__init__(controls.dialog_parent)
        self.runtime=runtime;self.controls=controls;self.reauth_pending=False
        self.last_connection_check=None;self.keepalive_last=0
        self._recovery_manager = None
        self._recovery_started = None
        self._recovery_delays = ()
        self._presentation=None;self._keep_enabled=runtime.config.keep_connection
        from PySide6.QtWidgets import QApplication
        application=QApplication.instance()
        if application:
            from ..window_input import WindowInput
            self.input = WindowInput(self, self.eventFilter)
        import hashlib
        manager=runtime.service.sessions() if hasattr(runtime.service,'sessions') else None
        if manager is not None and runtime.settings_store:
            scope=hashlib.sha256((runtime.config.dsm_url+'\0'+runtime.config.username).encode()).hexdigest()[:20]
            manager.configure_keepalive(runtime.settings_store.path.with_name('keepalive-'+scope+'.json'))
        self.otp_requested.connect(self.prompt_otp)
        self.network_home = None
        self.presentation=connection_presentation('Anmeldung erforderlich',demo=runtime.demo)

    def eventFilter(self,watched,event):
        if event.type() in (QEvent.Type.MouseButtonPress,QEvent.Type.KeyPress,QEvent.Type.Wheel,QEvent.Type.TouchBegin):
            if not hasattr(self.runtime.service,'sessions'):return False
            manager=self.runtime.service.sessions();manager.last_user_activity=getattr(manager,'clock',time.time)()
        return False

    def set_connection_status(self,text):
        view=connection_presentation(text,demo=self.runtime.demo)
        changed = self.presentation != view
        self.presentation = view
        self.render()
        if changed:
            self.state_changed.emit(view.state, view.text)

    def set_network_location(self, home):
        self.network_home = home
        self.render()

    def render(self):
        view = self.presentation
        measured = view.connected and self.network_home is not None
        text = ('Heimnetz verbunden' if self.network_home else 'Extern verbunden') if measured else view.text
        if measured:
            tooltip = text if self.network_home else 'Grenzen für unterwegs aktiv'
        elif view.connected and not self.runtime.demo:
            tooltip = 'Netzlage unbekannt, Grenzen für unterwegs aktiv'
        else:
            tooltip = text
        button = self.controls.button
        dark = button.palette().window().color().lightness() < 128
        presentation = (text, tooltip, dark)
        if self._presentation == presentation:
            return
        self._presentation = presentation
        button.setProperty('connected', view.connected)
        button.setToolTip(tooltip)
        button.setAccessibleName(text)
        state = {'connected': 'ready', 'error': 'error', 'checking': 'checking'}.get(view.state, 'neutral')
        button.set_status(state, text)
        set_property(button, 'connectionState', view.state)
        role(button, 'connection')
        button.ensurePolished()
        button.setMinimumWidth(button.sizeHint().width())
        button.updateGeometry()
        self.presentation_changed.emit()

    def poll_session(self,*,jobs_active=False,prefetch_pending=False,loading=False,closing=False,session_check_pending=False):
        manager=self.runtime.service.sessions()
        now = time.monotonic()
        if manager is not self._recovery_manager:
            self._recovery_manager = manager
            self._recovery_started = None
        if manager.state == 'DSM nicht erreichbar':
            if self._recovery_started is None:
                self._recovery_started = now
                self._recovery_delays = (3, 10, 30)
            if (self._recovery_delays and not session_check_pending and not closing
                    and now - self._recovery_started >= self._recovery_delays[0]):
                self._recovery_delays = self._recovery_delays[1:]
                service = self.runtime.service
                self.request_started.emit('session_check', service.check_session)
                return
        elif manager.state != 'Sitzung wird geprüft':
            self._recovery_started = None
        if self.runtime.config.keep_connection and not self._keep_enabled:manager.retry_keepalive()
        self._keep_enabled=self.runtime.config.keep_connection
        interval=manager.keepalive_interval(enabled=self.runtime.config.keep_connection)
        if (interval and not jobs_active and not prefetch_pending and not loading and not closing
                and time.monotonic()-self.keepalive_last>=interval
                and time.time()-(manager.last_activity or time.time())>=interval):
            self.keepalive_last=time.monotonic();manager.last_keepalive_at=time.time()
            service=self.runtime.service
            self.request_started.emit('session_check',lambda event:service.check_session(event))
        if not jobs_active and not prefetch_pending and not loading and not closing:
            now = time.time()
            for peer in self.runtime.keepalive_peers():
                session = peer.sessions()
                interval = session.keepalive_interval(enabled=peer.config.keep_connection)
                if interval and now - (session.last_activity or now) >= interval and (
                        session.last_keepalive_at is None or now - session.last_keepalive_at >= interval):
                    session.last_keepalive_at = now
                    self.request_started.emit('account_keepalive', peer.check_session)
        if manager.state in {'Verbunden','Sitzung wird geprüft','Sitzung abgelaufen','Wiederanmeldung läuft','DSM nicht erreichbar'}:
            self.set_connection_status(manager.state)

    def refresh_connection_information(self):
        parts=urlsplit(self.runtime.config.dsm_url)
        server=parts.hostname or 'Noch nicht konfiguriert'
        if parts.port:server+=f':{parts.port}'
        information=self.controls.information
        information[0].setText(self.controls.button.text());information[1].setText('NAS: '+server)
        checked=datetime.fromtimestamp(self.last_connection_check).strftime('%d.%m.%Y %H:%M:%S') if self.last_connection_check is not None else 'Noch nicht geprüft'
        information[2].setText('Letzte erfolgreiche Prüfung: '+checked)

    def login(self):
        try:self.runtime.config.require_connection()
        except SearchError as error:
            self.status_changed.emit(str(error));return
        has_device=bool(self.runtime.service.vault().device())
        dialog=LoginDialog(self.runtime.config,self.controls.dialog_parent,has_device=has_device)
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            dialog.take_credentials();self.reauth_pending=False;self.reauthentication_changed.emit(False);return
        password,otp=dialog.take_credentials();service=self.runtime.service
        self.reauth_pending=False;self.reauthentication_changed.emit(False)
        trust,remember=dialog.trust.isChecked(),dialog.remember.isChecked()
        self.set_connection_status('Wiederanmeldung läuft')
        self.request_started.emit('login',lambda event,p=password:self.login_automatically(service,p,event,trust,remember))
        password,otp=None,None

    def confirm_success(self):
        if not self.runtime.demo:
            self.last_connection_check = time.time()
        self.set_connection_status('Verbunden')

    def record_check(self):
        self.last_connection_check = time.time()

    def session_expired(self,kind,*,blocked=False):
        self.runtime.service.sessions().expired_despite_keepalive()
        self.set_connection_status('Sitzung abgelaufen')
        login_failed = getattr(self.runtime.service.sessions(), 'login_failed', False)
        if kind in {'fetch','login'} and not self.reauth_pending and not blocked and not login_failed:
            self.reauth_pending=True
            self.reauthentication_changed.emit(True)
            QTimer.singleShot(0,self.login)
        controls = getattr(self.controls.dialog_parent, 'account_controls', None)
        (controls.button if controls is not None else self.controls.button).setFocus()

    def reconnect(self):
        self.set_connection_status('Verbindung wird geprüft')
        service=self.runtime.service
        self.request_started.emit('session_check',lambda event:service.check_session(event))


    def login_automatically(self,service,password,event,trust,remember,*,otp_requested=None):
        import threading
        from types import SimpleNamespace
        from ...errors import AuthenticationError,UserCancelled
        try:
            return service.login(password, None, event, trust=trust, remember=remember)
        except AuthenticationError as error:
            if error.code != 403:
                raise
            challenge = SimpleNamespace(done=threading.Event(), code=None, error=str(error))
        (otp_requested or self.otp_requested.emit)(challenge)
        while not challenge.done.wait(.1):
            if event.is_set():
                raise UserCancelled()
        if not challenge.code or event.is_set():
            raise UserCancelled()
        return service.login(password, challenge.code, event, trust=trust, remember=remember)

    def prompt_otp(self,challenge):
        from ..field_dialog import FieldDialog
        from ..kit import TextField
        editor=TextField();editor.setMaxLength(6);editor.setEchoMode(TextField.EchoMode.Password)
        dialog=FieldDialog(self.controls.dialog_parent,'Zwei-Faktor-Anmeldung',challenge.error,editor,
            lambda value:'' if len(value)==6 and value.isascii() and value.isdigit() else 'Bitte den sechsstelligen Code eingeben.')
        dialog.save_button.setText('Anmelden')
        try:
            if dialog.exec()==QDialog.DialogCode.Accepted:challenge.code=dialog.value()
        finally:
            editor.clear();challenge.done.set();dialog.deleteLater()
