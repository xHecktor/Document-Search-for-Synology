"""Detected Ghostscript and signed, official Artifex release installation."""
from dataclasses import replace
import re

from .external_tools import ToolInfo,ToolPlan,stamp,version
from .errors import SearchError, UserCancelled, ConfigurationError
from .tool_messages import ToolError, note
from .tool_states import source_only, state_key, step_key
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
        info = ToolInfo(self.identifier, **source_only('vendor_download'),
                        **step_key('install'), checked_at=stamp(),
                        checks=(('purpose', note('ghostscript_purpose')),
                                ('setup', note('ghostscript_setup'))))
        configured = self.config.ghostscript_executable
        path = self.finder('gswin64c', configured) or (None if configured else self.finder('gs'))
        if not path:
            return replace(info, installed=False, path=configured, **state_key('missing'),
                           message=note('ghostscript_missing'))
        info = replace(info, installed=True, path=str(path), **source_only('manual'))
        try:
            with using(self.identifier):
                code, output = self.runner((str(path), '--version'), event, timeout=10)
            match = re.fullmatch(r'\s*(\d+\.\d+(?:\.\d+)?)\s*', output)
            if code or match is None:
                raise ToolError('ghostscript_version_unreadable')
            info=replace(info,version=match[1],validated=True)
            try:available=self.latest(event)['version'] if updates else ''
            except (SearchError,OSError):return replace(info,**state_key('update_unknown'),**step_key(),message=note('release_unreachable'))
            update=bool(available and version(available)>version(match[1]))
            return replace(info,version=match[1],available=available,validated=True,**state_key('update_available' if update else 'present'),**step_key('upgrade' if update else ''),message=note('ghostscript_license'))
        except UserCancelled:
            raise
        except (SearchError, OSError, ValueError):
            return replace(info, **state_key('error'), message=note('ghostscript_broken'))

    def self_test(self, executable, event):
        from .ocr.tools import ghostscript_check
        with using(self.identifier):
            ready, result = ghostscript_check(event, runner=self.runner, finder=lambda name: executable)
        if not ready:
            raise ConfigurationError(result)

    def stage(self,name,operation):
        from . import diagnostics
        diagnostics.event('ghostscript_install',kind='Programme',state=name,reason='gestartet')
        try:value=operation()
        except UserCancelled:raise
        except (SearchError,OSError,ValueError) as error:
            from .network_trust import network_details
            details=network_details(error)
            if isinstance(error,SearchError):details['reason']=(getattr(error,'note','') or str(error))[:300]
            for key in ('cause','http_status','reason','code','winerror'):
                if hasattr(error,key):details[key]=getattr(error,key)
            diagnostics.event('ghostscript_install',kind='Programme',state=name,**details)
            text=details['reason']
            failure=ToolError('ghostscript_stage_failed',note('stage_'+name),text)
            # The diagnostics keep keys and the reason as recorded.
            failure.diagnostic_area='Ghostscript';failure.diagnostic_state=name;failure.diagnostic_reason=text
            for key,value in details.items():setattr(failure,key,value)
            raise failure from None
        diagnostics.event('ghostscript_install',kind='Programme',state=name,reason='fehlgeschlagen' if name=='setup' and value[0] not in (0,3010) else 'bestätigt',code=value[0] if name=='setup' else 0,target_version=getattr(value,'version',''))
        return value

    def prepare(self,event):
        release=self.stage('release',lambda:self.latest(event));info=self.probe(event,updates=False)
        if info.installed and version(release['version'])<=version(info.version):raise ToolError('ghostscript_not_newer')
        return ToolPlan(replace(info,available=release['version']),(),self.config,
            note('ghostscript_plan',release['version']),release)
    def execute(self,plan,event,progress=lambda text:None):
        import hashlib
        from .ocr.private_temp import private_directory
        from .tool_usage import updating
        with updating(self.identifier),private_directory(prefix='sds-ghostscript-') as folder:
            from pathlib import Path
            progress(note('download_progress','0',f"{plan.payload['size']/1000000:.1f}"))
            installer=Path(folder)/'ghostscript-w64.exe';self.stage('download',lambda:self.downloader(plan.payload,installer,event,progress))
            progress(note('checking_signature'))
            checked=self.stage('signature',lambda:self.verifier(installer,event,self.runner))
            if event.is_set():raise UserCancelled()
            if hashlib.sha256(installer.read_bytes()).hexdigest()!=checked:raise ToolError('installer_changed')
            progress(note('installing_admin'))
            code,_=self.stage('setup',lambda:self.runner((str(installer),'/S'),event,timeout=600,foreign_setup=True))
            if code not in (0,3010):raise ToolError('ghostscript_setup_failed')
            if event.is_set():raise UserCancelled()
            progress(note('function_check'))
            info=self.stage('probe',lambda:self.probe(event,updates=False))
            if not info.validated or version(info.version)!=version(plan.info.available):raise ToolError('ghostscript_unconfirmed')
            self.stage('probe',lambda:self.self_test(info.path,event))
            return replace(info,functional=True,**state_key('ready'),settings=(('ghostscript_executable',info.path),))
