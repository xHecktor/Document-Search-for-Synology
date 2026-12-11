"""Detected Ghostscript and signed, official Artifex release installation."""
from dataclasses import replace
import re

from .external_tools import ToolInfo,ToolPlan,stamp,version
from .errors import SearchError, UserCancelled, ConfigurationError
from .tool_processes import run
from .tool_usage import using

DOWNLOAD_URL = 'https://ghostscript.com/releases/gsdnld.html'


class GhostscriptProvider:
    identifier = 'ghostscript'

    def __init__(self,config,*,runner=run,finder=None,latest=None,downloader=None,verifier=None):
        from .ocr.discovery import find_tool
        from .ghostscript_release import latest_release,download,verify_signature
        self.latest=latest or latest_release;self.downloader=downloader or download;self.verifier=verifier or verify_signature
        self.config = config
        self.runner = runner
        self.finder = finder or find_tool

    def probe(self, event, *, updates=True):
        if event.is_set():
            raise UserCancelled()
        info = ToolInfo(self.identifier, source='Offizieller Herstellerdownload',
                        action='Installieren', checked_at=stamp(),
                        checks=(('Aufgabe', 'Wird nur für die Ausgabe als PDF/A benötigt.'),
                                ('Einrichtung', 'Offizielles Artifex-Release, geprüfte Herausgebersignatur')))
        configured = self.config.ghostscript_executable
        path = self.finder('gswin64c', configured) or (None if configured else self.finder('gs'))
        if not path:
            return replace(info, installed=False, path=configured, status='Fehlt',
                           message='Ghostscript fehlt. Installieren lädt das offizielle Artifex-Release und prüft die Signatur.')
        info = replace(info, installed=True, path=str(path),source='Manuell oder benutzerdefiniert')
        try:
            with using(self.identifier):
                code, output = self.runner((str(path), '--version'), event, timeout=10)
            match = re.fullmatch(r'\s*(\d+\.\d+(?:\.\d+)?)\s*', output)
            if code or match is None:
                raise ConfigurationError('Die Ghostscript-Version ist nicht lesbar.')
            info=replace(info,version=match[1],validated=True)
            try:available=self.latest(event)['version'] if updates else ''
            except (SearchError,OSError):return replace(info,status='Update nicht prüfbar',action='',message='Offizielle Release-Quelle momentan nicht erreichbar.')
            update=bool(available and version(available)>version(match[1]))
            return replace(info,version=match[1],available=available,validated=True,status='Update verfügbar' if update else 'Vorhanden',action='Aktualisieren' if update else '',message='Eigenständiges Programm; AGPL-Lizenz von Artifex.')
        except UserCancelled:
            raise
        except (SearchError, OSError, ValueError):
            return replace(info, status='Fehler', message='Ghostscript kann am gewählten Pfad nicht erfolgreich ausgeführt werden.')

    def self_test(self, executable, event):
        from .ocr.tools import ghostscript
        with using(self.identifier):
            result = ghostscript(event, runner=self.runner, finder=lambda name: executable)
        if not result.startswith('Funktionsgeprüft'):
            raise ConfigurationError(result)

    def stage(self,name,operation):
        from . import diagnostics
        diagnostics.event('ghostscript_install',kind='Programme',state=name,reason='gestartet')
        try:value=operation()
        except UserCancelled:raise
        except (SearchError,OSError,ValueError) as error:
            from .network_trust import network_details
            details=network_details(error)
            if isinstance(error,SearchError):details['reason']=str(error)[:300]
            for key in ('cause','http_status','reason','code','winerror'):
                if hasattr(error,key):details[key]=getattr(error,key)
            diagnostics.event('ghostscript_install',kind='Programme',state=name,**details)
            labels={'release':'Release','download':'Download','signature':'Signatur','setup':'Setup','probe':'Funktionsprüfung'}
            text=details['reason']
            failure=ConfigurationError('Ghostscript – '+labels[name]+': '+text+' Protokoll öffnen.')
            failure.diagnostic_area='Ghostscript';failure.diagnostic_state=labels[name];failure.diagnostic_reason=text
            for key,value in details.items():setattr(failure,key,value)
            raise failure from None
        diagnostics.event('ghostscript_install',kind='Programme',state=name,reason='fehlgeschlagen' if name=='setup' and value[0] not in (0,3010) else 'bestätigt',code=value[0] if name=='setup' else 0,target_version=getattr(value,'version',''))
        return value

    def prepare(self,event):
        release=self.stage('release',lambda:self.latest(event));info=self.probe(event,updates=False)
        if info.installed and version(release['version'])<=version(info.version):raise ConfigurationError('Keine neuere Ghostscript-Version verfügbar.')
        return ToolPlan(replace(info,available=release['version']),(),self.config,
            'Ghostscript '+release['version']+' wird als eigenständiges Programm aus den offiziellen Artifex-Releases installiert. Lizenz: GNU AGPL. Die Herausgebersignatur Artifex Software wird vor dem Start geprüft. Das Windows-Setup läuft mit /S.',release)
    def execute(self,plan,event,progress=lambda text:None):
        import hashlib
        from .ocr.private_temp import private_directory
        from .tool_usage import updating
        with updating(self.identifier),private_directory(prefix='sds-ghostscript-') as folder:
            from pathlib import Path
            progress('Herunterladen: 0 MB von '+f"{plan.payload['size']/1000000:.1f}"+' MB')
            installer=Path(folder)/'ghostscript-w64.exe';self.stage('download',lambda:self.downloader(plan.payload,installer,event,progress))
            progress('Signatur prüfen')
            checked=self.stage('signature',lambda:self.verifier(installer,event,self.runner))
            if event.is_set():raise UserCancelled()
            if hashlib.sha256(installer.read_bytes()).hexdigest()!=checked:raise ConfigurationError('Ghostscript-Installationsdatei wurde nach der Signaturprüfung geändert.')
            progress('Installieren (Administratorrechte) · Windows fragt nach Administratorrechten')
            code,_=self.stage('setup',lambda:self.runner((str(installer),'/S'),event,timeout=600,foreign_setup=True))
            if code not in (0,3010):raise ConfigurationError('Ghostscript-Setup nicht erfolgreich abgeschlossen.')
            if event.is_set():raise UserCancelled()
            progress('Funktionsprüfung')
            info=self.stage('probe',lambda:self.probe(event,updates=False))
            if not info.validated or version(info.version)!=version(plan.info.available):raise ConfigurationError('Die installierte Ghostscript-Version ist nicht bestätigt.')
            self.stage('probe',lambda:self.self_test(info.path,event))
            return replace(info,functional=True,status='Bereit',settings=(('ghostscript_executable',info.path),))
