"""Confirmed removal plans, independent from catalog probing and UI creation.

No registry uninstall string is ever executed. System software uses an exactly
verified WinGet identity, foreign software uses Windows Settings. Only a receipt
created after our own new installation authorizes removal of a uv environment.
"""
from dataclasses import dataclass,replace
import json
import hashlib
import os
from pathlib import Path
import re
import shutil
import threading

from .errors import ConfigurationError,UserCancelled
from .external_tools import OFFICE_ID,ToolInfo,stamp
from .tool_states import has_source
from .ocr.tools import TESS_ID
from .ocr.tool_models import safe_path
from .tool_usage import updating


@dataclass(frozen=True)
class RemovalPlan:
    info: ToolInfo
    method: str
    command: tuple=()
    target: str=''
    explanation: str=''


def receipt_path():
    local=os.environ.get('LOCALAPPDATA') if os.name=='nt' else os.environ.get('XDG_DATA_HOME',str(Path.home()/'.local/share'))
    if not local:raise ConfigurationError('Anwendungsordner nicht verfügbar.')
    return Path(local)/'SynologyDocumentSearch/components.json'


def remember_install(info,previous):
    if info.identifier!='ocrmypdf' or previous.installed is not False or not info.functional:return
    path=safe_path(receipt_path());path.parent.mkdir(parents=True,exist_ok=True)
    from .ocr.paddle_runtime import write_json
    write_json(path,{'schema':1,'ocrmypdf':{'path':str(Path(info.path).resolve()),'version':info.version}})


def owned_uv(info):
    try:
        path=safe_path(receipt_path())
        if path.stat().st_size>4096 or not info.path:return False
        data=json.loads(path.read_text(encoding='utf-8'))
        return data.get('schema')==1 and data.get('ocrmypdf',{}).get('path')==str(Path(info.path).resolve())
    except (OSError,ValueError,ConfigurationError):return False


def file_digest(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda:source.read(1024*1024),b''):digest.update(block)
    return digest.hexdigest()


def owned_paddle(provider,*,require_inventory=True):
    root=provider.active_root()
    if root is None:raise ConfigurationError('Keine verwaltete PaddleOCR-Laufzeit erkannt.')
    root=safe_path(root);base=safe_path(provider.base)
    if root.parent.resolve()!=base.resolve() or not re.fullmatch('runtime-[a-f0-9]{32}',root.name):
        raise ConfigurationError('Fremde PaddleOCR-Laufzeiten werden nicht entfernt.')
    from .ocr.paddle_runtime import json_read,SCHEMA,PINS,specs_from
    receipt=json_read(root/'installed.json')
    if receipt.get('schema')!=SCHEMA or receipt.get('packages')!=PINS:
        raise ConfigurationError('Der Eigentumsbeleg der Laufzeit ist nicht bestätigt.')
    specs_from(receipt['models'])
    # No traversal through junctions and no unexpected top-level document folders.
    if any(p.name not in {'runtime','models','installed.json','building.json','owned-files.json'} for p in root.iterdir()):
        raise ConfigurationError('Zusätzliche fremde Dateien in der Laufzeit. Manuelle Prüfung erforderlich.')
    for parent,dirs,files in os.walk(root,followlinks=False):
        for name in dirs+files:safe_path(Path(parent)/name)
    if require_inventory:
        inventory=safe_path(root/'owned-files.json')
        if not inventory.is_file() or inventory.stat().st_size>8*1024*1024:
            raise ConfigurationError('Diese ältere Laufzeit hat keinen vollständigen eigenen Dateibeleg. Keine automatische Entfernung.')
        data=json.loads(inventory.read_text(encoding='utf-8'))
        actual={p.relative_to(root).as_posix():p for p in root.rglob('*') if p.is_file() and p not in {inventory,root/'installed.json'}}
        if data.get('schema')!=1 or not isinstance(data.get('files'),dict) or not set(actual)<=set(data['files']):
            raise ConfigurationError('Zusätzliche fremde Dateien in der Laufzeit. Keine Entfernung.')
        if any(file_digest(path)!=data['files'][name] for name,path in actual.items()):
            raise ConfigurationError('Geänderte Dateien in der Laufzeit. Keine automatische Entfernung.')
    return root


def prepare_removal(provider,event):
    if event.is_set():raise UserCancelled()
    info=provider.probe(event,updates=False)
    if not info.installed:raise ConfigurationError('Keine installierte Komponente bestätigt.')
    key=info.identifier
    if key in {'libreoffice','tesseract'} and has_source(info,'winget_bound') and info.validated:
        package=OFFICE_ID if key=='libreoffice' else TESS_ID
        command=('winget','uninstall','--id',package,'--exact','--source','winget','--interactive','--disable-interactivity')
        from .installation_scope import scope_arguments
        command+=scope_arguments(info.scope)
        return RemovalPlan(info,'winget',command,explanation='Systemweit verwendbares Programm über die eindeutig zugeordnete Windows-Paketverwaltung entfernen. Andere Anwendungen können es ebenfalls benötigen. Einstellungen und separate Sprachmodelle bleiben erhalten. Administratorrechte können erforderlich sein; Abbruch im Windows-Setup beendet die Deinstallation.')
    if key=='ocrmypdf' and owned_uv(info) and has_source(info,'uv','uv_pinned'):
        uv=provider.uv_path(event)
        if uv:return RemovalPlan(info,'uv',(str(uv),'--no-config','tool','uninstall','ocrmypdf'),explanation='Nur die durch diese App neu eingerichtete isolierte OCRmyPDF-Toolumgebung entfernen. App-Python, fremde Umgebungen, Tesseract und separate Sprachmodelle bleiben erhalten. Keine pauschale Entfernung gemeinsam genutzter Pakete.')
    if key=='paddleocr':
        try:
            root=owned_paddle(provider)
            return RemovalPlan(info,'paddle',target=str(root),explanation='Diese eigene isolierte PaddleOCR-Laufzeit einschließlich ihrer eigenen Pakete und Modelle entfernen. Fremde Python-Umgebungen und Modelle bleiben erhalten. Die automatische Auswahl kann anschließend Tesseract verwenden.')
        except (ConfigurationError,OSError,ValueError,KeyError,TypeError):pass
    return RemovalPlan(info,'windows',explanation='Keine sichere eigene Entfernung bestätigt. Windows-Programmverwaltung öffnen und die Herstellerinstallation dort selbst verwalten.')


def execute_removal(provider,plan,event,progress=lambda text:None):
    if plan.method=='windows':raise ConfigurationError('Windows-Programmverwaltung über die ausdrückliche Oberflächenaktion öffnen.')
    tools=('tesseract','ocrmypdf') if plan.info.identifier in {'tesseract','ocrmypdf'} else (plan.info.identifier,)
    with updating(*tools):
        current=prepare_removal(provider,event)
        if (current.method,current.command,current.target,current.info.path,current.info.version)!=(plan.method,plan.command,plan.target,plan.info.path,plan.info.version):
            raise ConfigurationError('Die Installation hat sich geändert. Deinstallation erneut prüfen und bestätigen.')
        if event.is_set():raise UserCancelled()
        progress('Deinstalliere bestätigte Komponente')
        if plan.method=='paddle':
            root=owned_paddle(provider)
            shutil.rmtree(root)
            # Pointer may only designate this exact generation; never delete another.
            from .ocr.paddle_runtime import json_read
            pointer=safe_path(provider.base/'active.json')
            if pointer.exists() and json_read(pointer).get('generation')==root.name:pointer.unlink()
            gone=not root.exists();code=0
            old=provider.config
            try:
                provider.config=replace(old,paddle_runtime='')
                remaining=provider.probe(threading.Event(),updates=False)
            finally:provider.config=old
        else:
            runner=getattr(provider,'call',None) or provider.runner
            code,_=runner(plan.command,event,timeout=None,foreign_setup=True)
            progress('Prüfe tatsächlichen Installationsstatus')
            # A removed configured path must not masquerade as a remaining install.
            key={'libreoffice':'office_executable','tesseract':'tesseract_executable','ocrmypdf':'ocr_executable'}[plan.info.identifier]
            old=provider.config
            try:
                provider.config=replace(old,**{key:''})
                after=provider.probe(threading.Event(),updates=False)
            finally:provider.config=old
            gone=after.installed is False and not Path(plan.info.path).exists()
        if event.is_set() or code not in (0,3010) or not gone:
            return replace(remaining if plan.method=='paddle' else plan.info,
                installed=remaining.installed if plan.method=='paddle' else False if gone else True,
                settings=(('paddle_runtime',''),) if plan.method=='paddle' and gone else (),
                functional=False,status='Deinstallation abgebrochen' if event.is_set() else 'Deinstallation nicht bestätigt',
                message='Tatsächlichen Windows-Installationsstatus prüfen. Einstellungen und Dokumente bleiben erhalten.',checked_at=stamp())
        if plan.method=='paddle' and remaining is not None and remaining.installed:
            return replace(remaining,functional=False,status='Ausgewählte Laufzeit entfernt, weitere erkannt',
                settings=(('paddle_runtime',''),),message='Die ausgewählte eigene Generation wurde entfernt. Eine andere aktive Generation bleibt erhalten; OCR-Auswahl auf Automatisch zurücksetzen.')
        return ToolInfo(plan.info.identifier,False,status='Deinstalliert',checked_at=stamp(),
            message='Entfernung nachgeprüft. Einstellungen und separate Sprachmodelle bleiben erhalten.')
