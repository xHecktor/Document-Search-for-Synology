"""Shared optional-tool catalog. Install only explicit, reviewed argument plans."""
from dataclasses import dataclass,field,replace
from datetime import datetime,timezone
from pathlib import Path
import csv
import io
import os
import re
import shutil
import zipfile

from PySide6.QtCore import QObject

from .errors import ConfigurationError,UserCancelled,SearchError
from .tool_messages import ToolError,note,refusal
from .tool_states import STATUS,has_action,has_source,source_only,state_key,step_key
from .tool_processes import run
from .tool_registry import installed_programs
from .tool_usage import using,updating

class ExternalToolTexts(QObject):
    pass


NAMES={'libreoffice':'LibreOffice','tesseract':'Tesseract','ocrmypdf':'OCRmyPDF'}
NAMES.update(paddleocr='PaddleOCR',ghostscript='Ghostscript',abbyy='ABBYY FineReader')
# What each program is for; call in the GUI thread.
PURPOSES={'libreoffice':lambda:ExternalToolTexts.tr("Office preview"),'tesseract':lambda:ExternalToolTexts.tr("Text recognition"),
    'ocrmypdf':lambda:ExternalToolTexts.tr("PDF preparation and text layer"),'paddleocr':lambda:ExternalToolTexts.tr("Local CPU text recognition"),
    'ghostscript':lambda:ExternalToolTexts.tr("Only needed for output as PDF/A."),
    'abbyy':lambda:ExternalToolTexts.tr("Chosen Hot Folder task or opening manually")}
OFFICE_ID='TheDocumentFoundation.LibreOffice'


@dataclass(frozen=True)
class ToolInfo:
    identifier:str
    installed:bool|None=None
    version:str=''
    path:str=''
    available:str=''
    source:str=''
    status:str=field(default_factory=lambda:STATUS['unchecked']())
    action:str=''
    checked_at:str=''
    message:str=''
    validated:bool=False
    functional:bool=False
    package_version:str=''
    settings:tuple=()
    languages:tuple=()
    checks:tuple=()
    ready_languages:tuple=()
    function_checked_at:str=''
    task_digest:str=''
    scope:str=''
    # Stable keys for program logic (document_search.tool_states); the
    # fields above hold the display texts.
    state:str=''
    step:str=''
    source_key:str=''


@dataclass(frozen=True)
class ToolPlan:
    info:ToolInfo
    command:tuple
    config:object
    explanation:str=''
    payload:object=None


def stamp():return datetime.now(timezone.utc).isoformat()


def version(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d+(?:\.\d+){1,4}',value):
        raise ToolError('version_unreadable')
    parts=tuple(map(int,value.split('.')))
    return parts+(0,)*(5-len(parts))


def latest_winget(package,event,*,runner=run):
    """Read available versions from the same exact WinGet source used for setup."""
    if not re.fullmatch(r'[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+',package):
        raise ToolError('package_unknown')
    if event.is_set():raise UserCancelled()
    # No GitHub API dependency or private token. WinGet resolves the exact
    # package from its own named source before an installation is offered.
    command=('winget','show','--id',package,'--exact','--source','winget',
             '--versions','--accept-source-agreements','--disable-interactivity')
    try:
        code,output=runner(command,event,timeout=20)
        if code or not isinstance(output,str):
            raise ToolError('winget_unreachable')
        choices=[line.strip() for line in output.splitlines()
                 if re.fullmatch(r'\s*\d+(?:\.\d+){1,4}\s*',line)]
        if not choices:
            raise ToolError('winget_no_version')
        return max(choices,key=version)
    except UserCancelled:raise
    except (SearchError,OSError,ValueError,TypeError):
        raise ToolError('winget_query_failed',package) from None


def office_managed(path,actual,rows):
    active=Path(path).resolve()
    for item in rows:
        publisher=re.sub('[^a-z]','',item.get('Publisher','').casefold())
        location=item.get('InstallLocation','')
        if (not location or publisher not in {'thedocumentfoundation','thedocumentfoundationev'}
                or 'libreoffice' not in item.get('DisplayName','').casefold()):continue
        try:
            if version(item.get('DisplayVersion',''))!=version(actual):continue
            if active.parent in {(Path(location)/'program').resolve(),Path(location).resolve()}:return True
        except (OSError,ConfigurationError):continue
    return False


class OfficeProvider:
    identifier='libreoffice'
    windows_only=True
    def __init__(self,config,*,runner=run,latest=latest_winget,registry=installed_programs,finder=None,which=shutil.which,platform=None):
        from .preview.office import find_office
        self.config=config
        self.runner,self.latest,self.registry=runner,latest,registry
        self.finder=finder or find_office
        self.which=which
        self.platform=platform or os.name

    def probe(self,event,*,updates=True):
        if self.platform!='nt':
            return ToolInfo(self.identifier,**source_only('local_program'),**state_key('update_unknown'),
                message=note('windows_setup_only'),checked_at=stamp())
        info=ToolInfo(self.identifier,path=self.config.office_executable,**state_key('update_unknown'),checked_at=stamp())
        try:
            path=self.finder(self.config.office_executable)
            registered=self.registry()
            if path is None:
                if any('libreoffice' in row.get('DisplayName','').casefold() for row in registered):
                    return ToolInfo(self.identifier,True,**source_only('registered'),**state_key('path_not_found'),
                        checked_at=stamp(),message=note('office_registered'))
                return ToolInfo(self.identifier,False,**source_only('winget'),**state_key('not_installed'),
                    **step_key('install' if self.which('winget') else ''),checked_at=stamp(),
                    message='' if self.which('winget') else note('office_no_winget'))
            with using(self.identifier):
                code,text=self.runner([str(path),'--headless','--version'],event,timeout=10)
            match=re.search(r'LibreOffice\s+(\d+(?:\.\d+){1,4})(?:\s|$)',text)
            if code or not match:
                return ToolInfo(self.identifier,True,path=str(path),**state_key('broken'),checked_at=stamp(),
                    message=note('office_version_unreadable'))
            actual=match[1]
            managed=office_managed(path,actual,registered)
            from .installation_scope import tool_scope
            info=ToolInfo(self.identifier,True,actual,str(path),scope=tool_scope(str(path),registered),**source_only('registered' if managed else 'manual'),
                **state_key('update_unknown'),checked_at=stamp(),validated=True)
            if not managed or not self.which('winget'):
                return replace(info,message=note('office_unmanaged'))
            code,text=self.runner(['winget','list','--id',OFFICE_ID,'--exact','--source','winget','--disable-interactivity'],event,timeout=15)
            listed=list(re.finditer(re.escape(OFFICE_ID)+r'\s+(\d+(?:\.\d+){1,4})(?:\s|$)',text))
            if code or len(listed)!=1 or version(listed[0][1])!=version(actual):
                return replace(info,message=note('office_unlisted'))
            info=replace(info,**source_only('winget_bound'))
            if not updates:return info
            available=self.latest(OFFICE_ID,event)
            return replace(info,available=available,**state_key('update_available' if version(available)>version(actual) else 'current'),
                **step_key('upgrade' if version(available)>version(actual) else ''))
        except UserCancelled:raise
        except (SearchError,OSError):
            return replace(info,**state_key('update_unknown'),message=note('office_uncheckable'))

    def prepare(self,event):
        info=self.probe(event)
        if info.installed is False:
            if not self.which('winget'):raise ToolError('winget_unavailable')
            info=replace(info,available=self.latest(OFFICE_ID,event))
            operation='install'
        elif has_action(info,'upgrade'):operation='upgrade'
        elif info.message:raise refusal(info.message)
        else:raise ToolError('office_no_update')
        command=('winget',operation,'--id',OFFICE_ID,'--exact','--source','winget','--version',info.available,
            '--interactive','--accept-source-agreements','--accept-package-agreements','--disable-interactivity',
            '--custom','REBOOT=ReallySuppress MSIRESTARTMANAGERCONTROL=DisableShutdown')
        from .installation_scope import application_scope,scope_arguments
        scope=info.scope if info.installed else application_scope()
        command=command+scope_arguments(scope)
        info=replace(info,scope=scope)
        return ToolPlan(info,command,self.config)

    def execute(self,plan,event,progress=lambda text:None):
        with updating(self.identifier):
            progress(note('office_checking_processes'))
            code,text=self.runner(['tasklist','/FI','IMAGENAME eq soffice.bin','/FO','CSV','/NH'],event,timeout=10)
            if code or any(row and row[0].casefold()=='soffice.bin' for row in csv.reader(io.StringIO(text))):
                raise ToolError('office_open')
            if event.is_set():raise UserCancelled()
            # Recheck the exact binary identity before passing control to WinGet.
            current=self.probe(event,updates=False)
            if plan.info.installed:
                if (current.path!=plan.info.path or current.version!=plan.info.version
                        or not has_source(current,'winget_bound') or current.message):
                    raise ToolError('installation_changed')
            elif current.installed is not False:
                raise ToolError('installation_state_changed')
            progress(note('winget_installing'))
            code,_=self.runner(plan.command,event,timeout=None,foreign_setup=True)
            progress(note('checking_result'))
            fresh_event=__import__('threading').Event()
            info=self.probe(fresh_event,updates=False)
            if code in (1223,1602,-2147023673):
                return replace(info,**state_key('cancelled'),functional=False,message=note('office_setup_cancelled'))
            if code not in (0,3010):
                return replace(info,**state_key('setup_unfinished'),functional=False,message=note('winget_unfinished',code))
            if not info.installed or not info.validated or not has_source(info,'winget_bound') or info.message or version(info.version)<version(plan.info.available):
                return replace(info,**state_key('setup_unconfirmed'),functional=False,
                    message=note('windows_restart' if code==3010 else 'check_setup_version'))
            if event.is_set():
                return replace(info,**state_key('installed_present'),message=note('setup_not_stopped'))
            progress(note('office_checking_preview'))
            try:
                self.self_test(info.path,fresh_event)
            except (SearchError,OSError,ValueError):
                return replace(info,**state_key('preview_check_failed'),message=note('office_preview_open'),functional=False)
            return replace(info,**state_key('present'),available=info.version,message=note('office_checked'),validated=True,functional=True)

    @staticmethod
    def self_test(executable,event):
        from .preview.office import convert_pdf
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w') as package:
            package.writestr('mimetype','application/vnd.oasis.opendocument.text',compress_type=zipfile.ZIP_STORED)
            package.writestr('content.xml','<?xml version="1.0" encoding="UTF-8"?><office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2"><office:body><office:text><text:p>Synthetische Vorschauprüfung</text:p></office:text></office:body></office:document-content>')
            package.writestr('META-INF/manifest.xml','<?xml version="1.0"?><manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2"><manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/><manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>')
        pdf=convert_pdf(stream.getvalue(),'.odt',Path(executable),event)
        from pypdf import PdfReader
        try:
            document=PdfReader(io.BytesIO(pdf),strict=True)
            if not document.pages or 'synthetische' not in (document.pages[0].extract_text() or '').casefold():
                raise ValueError()
        except Exception:
            raise ToolError('office_preview_failed') from None


class ToolCatalog:
    def __init__(self,config,*,factories=None):
        from .ocr.tools import TesseractProvider,OcrProvider
        from .ocr.paddle_runtime import PaddleProvider
        from .ocr.abbyy import AbbyyProvider
        from .ghostscript_tool import GhostscriptProvider
        self.config=config
        self.factories={'libreoffice':OfficeProvider,'tesseract':TesseractProvider,'ocrmypdf':OcrProvider,
            'paddleocr':PaddleProvider,'ghostscript':GhostscriptProvider,'abbyy':AbbyyProvider} if factories is None else factories

    def provider(self,identifier,config=None):
        factory=self.factories.get(identifier)
        if factory is None:raise ToolError('ocr_setup_component')
        return factory(config or self.config())

    def quick_info(self,identifier):
        factory=self.factories.get(identifier)
        if factory is None:
            return ToolInfo(identifier,**state_key('via_ocr_setup'),**step_key('set_up'),message=note('ocr_setup_shows'))
        if os.name!='nt' and getattr(factory,'windows_only',False):
            return ToolInfo(identifier,**state_key('update_unknown'),message=note('windows_setup_only'))
        return None

    def info(self,identifier,event):
        quick=self.quick_info(identifier)
        return quick if quick is not None else self.provider(identifier).probe(event)
