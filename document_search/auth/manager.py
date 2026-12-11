"""Server-authoritative sessions and single-flight, opt-in authentication."""

import threading
import time
import uuid
import secrets
from ..errors import AuthenticationError, SessionExpired, UserCancelled


class SessionManager:
    def __init__(self, service, *, clock=time.time):
        self.service, self.clock = service, clock
        self.lock = threading.RLock()
        self.state = "Sitzung wird geprüft"
        self.last_activity = None
        self.last_verified_at = None
        self.expires_at = None
        self.signed_out = False
        self.auto_blocked = False
        self.login_failed = False
        self.failed_sid = None
        self.traffic_count = 0
        self.last_auth_result = None
        self.process_id = secrets.token_hex(16)
        self.auth_generation = 0
        self.trial_active = False
        self.observed_dsm_version = None
        # A preference is not evidence. No keep-alive without a controlled trial.
        self.keepalive_evidence = None
        self.last_user_activity=self.clock();self.last_keepalive_at=None;self.keepalive_blocked=None;self.keepalive_policy_path=None

    def activity(self, *, verified=True, session=None):
        if self.signed_out:
            return
        if session is not None:
            current = self.service.vault().session()
            if current is None or current.sid != session.sid:
                return
        if session is not None:self.expires_at=session.expires_at
        self.last_activity = self.clock()
        self.state = "Verbunden"
        if not verified:self.last_verified_at=None
        if verified:
            self.last_verified_at=self.last_activity
            self.auto_blocked = False

    def login(self, password, otp, cancelled, *, trust=False, remember=False):
        vault = self.service.vault()
        with self.lock, vault.store.lock("auth/" + vault.prefix, timeout_ms=30000):
            if cancelled.is_set():
                raise UserCancelled()
            device = vault.device()
            client = self.service.client()
            options = {}
            if trust and not device:
                options = dict(
                    register_device=True, device_name="SDS-Windows-" + uuid.uuid4().hex
                )
            elif device and trust:
                options = dict(device_name=device["name"], device_id=device["id"])
            try:
                session = client.login(
                    self.service.config.username,
                    password,
                    otp,
                    **options,
                )
            except AuthenticationError as error:
                if error.code != 403 or otp is not None:
                    self.login_failed = True
                    self.auto_blocked = True
                if options.get("device_id") and error.code in (403, 404, 406):
                    vault.forget_device()
                    self.state = "Sitzung abgelaufen"
                    if error.code==403:raise AuthenticationError(403) from None
                    raise SessionExpired() from None
                self.state = "Kennwort abgelehnt" if error.code == 400 else "Sitzung abgelaufen"
                raise
            if cancelled.is_set():
                client.logout()
                raise UserCancelled()
            if options.get("register_device"):
                if client.device_token:
                    vault.save_device(options["device_name"], client.device_token)

            if remember:
                vault.remember_password(password)
            else:
                vault.remember_password(None)
            vault.save_session(session)
            self.auth_generation += 1
            self.last_auth_result = {
                "timestamp": self.clock(),
                "device_requested": trust,
                "device_registered": bool(
                    options.get("register_device") and client.device_token
                ),
                "device_used": bool(options.get("device_id")),
                "password_retained": bool(remember),
            }
            self.signed_out = self.auto_blocked = self.login_failed = False
            self.failed_sid = None
            self.expires_at=session.expires_at
            self.activity()
            return True

    def recover(self, expected, cancelled):
        vault = self.service.vault()
        with self.lock, vault.store.lock("auth/" + vault.prefix, timeout_ms=30000):
            if cancelled.is_set():
                raise UserCancelled()
            current = vault.session()
            if current and (expected is None or current.sid != expected.sid):
                return current
            if expected:
                vault.invalidate_session(expected)
            self.expired_despite_keepalive()
            self.state = "Sitzung abgelaufen"
            marker = expected.sid if expected else "missing"
            if self.signed_out or self.auto_blocked or self.login_failed or self.failed_sid == marker:
                raise SessionExpired()
            self.failed_sid = marker
            device, password = vault.device(), vault.password()
            if not device or not password:
                raise SessionExpired()
            self.auto_blocked = True
            self.state = "Wiederanmeldung läuft"
            self.auth_generation += 1
            client = self.service.client()
            try:
                session = client.login(
                    self.service.config.username,
                    password,
                    device_name=device["name"],
                    device_id=device["id"],
                )
            except AuthenticationError as error:
                self.login_failed = True
                self.auto_blocked = True
                if error.code in (403, 404, 406):
                    vault.forget_device()
                self.state = "Sitzung abgelaufen"
                raise SessionExpired() from None
            except Exception:
                self.state = "DSM nicht erreichbar"
                raise
            finally:
                password = None
            if cancelled.is_set():
                client.logout()
                raise UserCancelled()
            vault.save_session(session)
            self.activity(verified=False)
            return session

    def logout(self):
        with self.lock:
            self.signed_out = self.auto_blocked = True
            self.state = "Abgemeldet"
            self.keepalive_evidence = None
            self.service.vault().remember_password(None)

    def note_request(self):
        with self.lock:
            self.traffic_count += 1

    def configure_keepalive(self,path):
        from pathlib import Path
        import json
        self.keepalive_policy_path=Path(path)
        try:
            if self.keepalive_policy_path.stat().st_size<16384:self.keepalive_blocked=json.loads(self.keepalive_policy_path.read_text(encoding='utf-8')).get('blocked')
        except (OSError,ValueError,TypeError):pass
    def save_keepalive(self):
        if self.keepalive_policy_path:
            from ..search.related_terms import atomic_json
            try:atomic_json(self.keepalive_policy_path,{'blocked':self.keepalive_blocked})
            except OSError:
                from .. import diagnostics
                diagnostics.failure('keepalive_policy',OSError())
    def retry_keepalive(self):
        self.keepalive_blocked=None;self.last_keepalive_at=None;self.save_keepalive()
    def observe_version(self,version):
        self.observed_dsm_version=version
        if self.keepalive_blocked and self.keepalive_blocked.get('version') not in (None,'unbekannt') and version not in (None,'unbekannt') and self.keepalive_blocked.get('version')!=version:self.retry_keepalive()
    def expired_despite_keepalive(self):
        timeout=self.service.config.dsm_idle_minutes
        interval=min(300,timeout*60/3) if isinstance(timeout,(int,float)) and timeout>0 else 300
        if not self.signed_out and self.last_keepalive_at is not None and self.clock()-self.last_keepalive_at<=interval*2+60 and self.clock()-self.last_user_activity<1800:
            self.keepalive_blocked={'version':self.observed_dsm_version,'timestamp':self.clock()};self.save_keepalive()
    def keepalive_interval(self,evidence=None,*,enabled=True):
        if not enabled or self.trial_active or self.signed_out or self.state!='Verbunden' or self.keepalive_blocked or self.clock()-self.last_user_activity>=1800:return None
        timeout=self.service.config.dsm_idle_minutes
        return min(300,timeout*60/3) if isinstance(timeout,(int,float)) and timeout>0 else 300
    def keepalive_status(self):
        if self.keepalive_blocked:
            from datetime import datetime
            stamp=datetime.fromtimestamp(self.keepalive_blocked['timestamp']).strftime('%d.%m.%Y %H:%M')
            return 'Abgeschaltet: DSM hat die Sitzung trotz Anfragen beendet ('+stamp+'). Neuer Versuch nach dem nächsten DSM-Update.'
        interval=self.keepalive_interval(enabled=True)
        return 'Wirkt · Anfrage alle '+str(round((interval or 300)/60,1)).replace('.0','')+' Minuten, solange die App in den letzten 30 Minuten benutzt wurde'

    def successful_response(self, sid=None):
        if sid is None and self.state != "DSM nicht erreichbar":
            return
        current = self.service.vault().session()
        if current and (sid is None or current.sid == sid):
            self.activity(verified=sid is not None, session=current)
