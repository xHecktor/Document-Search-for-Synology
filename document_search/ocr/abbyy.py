"""Separate manual/Hot Folder/automation capabilities, never inferred from edition."""
from dataclasses import dataclass
from pathlib import Path
import os
import re
from ..external_tools import ToolInfo,stamp
from ..tool_registry import installed_programs
from ..errors import UserCancelled,ConfigurationError


@dataclass(frozen=True)
class AbbyyCapabilities:
    version: str=''
    fine_reader: str=''
    hot_folder: str=''
    registered: bool=False
    configuration: str='Nicht nachgewiesen'
    manual_start: str='Nicht geprüft'
    hot_folder_start: str='Nicht geprüft'
    automatic_hot_folder: bool=False
    direct_automation: bool=False


def icon_path(value):
    value=value.strip()
    match=re.fullmatch(r'"([^"\r\n]+\.exe)"(?:,\s*-?\d+)?',value,re.I) or re.fullmatch(r'([^"\r\n]+\.exe)(?:,\s*-?\d+)?',value,re.I)
    return Path(os.path.expandvars(match[1])) if match else None


class AbbyyProvider:
    windows_only=True
    identifier='abbyy'
    def __init__(self,config,*,registry=installed_programs):self.config=config;self.registry=registry

    def capabilities(self,event):
        if event.is_set():raise UserCancelled()
        records=[r for r in self.registry() if 'abbyy' in (r.get('Publisher','')+' '+r.get('DisplayName','')).casefold() and 'finereader' in r.get('DisplayName','').casefold()]
        selected=Path(self.config.abbyy_executable) if self.config.abbyy_executable else None
        roots=[];candidates=[]
        if selected:roots.append(selected.parent);candidates.append(selected)
        for record in records:
            if record.get('InstallLocation'):roots.append(Path(os.path.expandvars(record['InstallLocation'])))
            icon=icon_path(record.get('DisplayIcon',''))
            if icon and icon.is_file():roots.append(icon.parent);candidates.append(icon)
        if not selected:
            candidates=[p for root in roots for p in (root/'FineReader.exe',root/'FineReaderPDF.exe')]+candidates
        fine=next((p for p in candidates if p.is_file() and p.suffix.casefold()=='.exe' and (selected is not None or p.name.casefold() in {'finereader.exe','finereaderpdf.exe'})),None)
        hot_selected=getattr(self.config,'abbyy_hotfolder_executable','')
        hot_candidates=[Path(hot_selected)] if hot_selected else [sub/name for root in dict.fromkeys(roots) for sub in (root,root/'HotFolder',root/'Hot Folder') for name in ('HotFolder.exe','HotFolderApp.exe','ABBYY Hot Folder.exe','FineReaderHotFolder.exe')]
        hot=next((p for p in hot_candidates if p.is_file() and p.suffix.casefold()=='.exe'),None)
        version=next((r.get('DisplayVersion','') for r in records if r.get('DisplayVersion')),'')
        # Legacy folder preferences are parsed by Config only. The selected task
        # is the sole source of productive folders, inspected separately below.
        configuration='Nicht nachgewiesen'
        return AbbyyCapabilities(version,str(fine) if fine else '',str(hot) if hot else '',bool(records),configuration)

    def probe(self,event,*,updates=True):
        caps=self.capabilities(event)
        from .abbyy_tasks import selected
        from .abbyy_usage import Usage
        try:
            task,all_tasks,warnings=selected(self.config,event)
            messages=list(task.problems if task is not None else ('Keine Hot-Folder-Aufgabe gewählt',))
            messages.extend(warnings)
            if task is not None:messages.extend(task.warnings)
            usage=Usage().total()
            message='\n'.join(messages)
            checks=(('Hot-Folder-Aufgabe',task.name if task else 'Keine gewählt'),
                    ('Eingang',task.incoming if task else 'Nicht bestätigt'),('Ausgabe',task.outgoing if task else 'Nicht bestätigt'),
                    ('Bildkompression',task.compression if task else 'Nicht bestätigt'),
                    ('App-Verbrauch 30 Tage',f'{usage} von 5000 Seiten'))
            ready=bool(task and task.ready)
        except UserCancelled:raise
        except (OSError,ValueError,ConfigurationError):
            task=None;ready=False;checks=();message='Hot-Folder-Aufgaben und Verbrauch sind nicht vollständig prüfbar.'
        checks=(('FineReader-Programmpfad',caps.fine_reader or 'Nicht erkannt'),
                ('Hot-Folder-Programmpfad',caps.hot_folder or 'Nicht erkannt'))+checks
        return ToolInfo('abbyy',bool(caps.registered or caps.fine_reader or caps.hot_folder),caps.version,caps.fine_reader,
            source='Vorhandene ABBYY-Installation' if caps.registered else 'Benutzerdefiniert' if caps.fine_reader else '',
            status=task.state if task else 'Fehler',
            action='In ABBYY öffnen' if caps.fine_reader else '',checked_at=stamp(),validated=ready,functional=False,
            message=message,checks=checks,task_digest=task.digest if task else '')


JOB_STATES=('waiting','submitted','processing','completed','failed','cancel_requested')
JOB_LABELS=dict(zip(JOB_STATES,('Wartend','Zur Verarbeitung übergeben','In Bearbeitung','Abgeschlossen','Fehlgeschlagen','Abbruch angefordert')))


@dataclass(frozen=True)
class PreparedAbbyyJob:
    """Future central-manager payload, with no submit/launch/copy implementation.

    An external acknowledgment is required to resolve cancel_requested after
    submission. Local cancellation must never claim the ABBYY job has stopped.
    """
    state: str='waiting'
    externally_submitted: bool=False

    def cancel(self):
        from dataclasses import replace
        return replace(self,state='cancel_requested')
