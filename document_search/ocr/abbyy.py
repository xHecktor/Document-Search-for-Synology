"""Separate manual/Hot Folder/automation capabilities, never inferred from edition."""
from dataclasses import dataclass
from pathlib import Path
import os
import re
from ..external_tools import ToolInfo,stamp
from ..tool_states import action,check_label,check_value,source,status
from ..tool_registry import installed_programs
from ..errors import UserCancelled,ConfigurationError

from PySide6.QtCore import QObject


class AbbyyTexts(QObject):
    pass



@dataclass(frozen=True)
class AbbyyCapabilities:
    version: str=''
    fine_reader: str=''
    hot_folder: str=''
    registered: bool=False
    # States, not display text.
    configuration: str='unproven'
    manual_start: str='unchecked'
    hot_folder_start: str='unchecked'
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
        configuration='unproven'
        return AbbyyCapabilities(version,str(fine) if fine else '',str(hot) if hot else '',bool(records),configuration)

    def probe(self,event,*,updates=True):
        caps=self.capabilities(event)
        from .abbyy_tasks import selected
        from .abbyy_usage import Usage
        try:
            task,all_tasks,warnings=selected(self.config,event)
            messages=list(task.problems if task is not None else (AbbyyTexts.tr("No Hot Folder task selected"),))
            messages.extend(warnings)
            if task is not None:messages.extend(task.warnings)
            usage=Usage().total()
            message='\n'.join(messages)
            unconfirmed=AbbyyTexts.tr("Not confirmed")
            checks=((AbbyyTexts.tr("Hot Folder task"),task.name if task else AbbyyTexts.tr("None selected")),
                    (AbbyyTexts.tr("Input"),task.incoming if task else unconfirmed),(AbbyyTexts.tr("Output"),task.outgoing if task else unconfirmed),
                    (check_label('abbyy_compression'),task.compression if task else unconfirmed),
                    #: %1 counts pages used by the app in the last 30 days.
                    (check_label('abbyy_usage'),AbbyyTexts.tr("%1 of 5000 pages").replace('%1',str(usage))))
            ready=bool(task and task.ready)
        except UserCancelled:raise
        except (OSError,ValueError,ConfigurationError):
            task=None;ready=False;checks=();message=AbbyyTexts.tr("Hot Folder tasks and usage cannot be checked completely.")
        checks=((check_label('fine_reader_path'),caps.fine_reader or AbbyyTexts.tr("Not detected")),
                (check_label('hot_folder_path'),caps.hot_folder or AbbyyTexts.tr("Not detected")))+checks
        return ToolInfo('abbyy',bool(caps.registered or caps.fine_reader or caps.hot_folder),caps.version,caps.fine_reader,
            **source('abbyy_installed' if caps.registered else 'custom' if caps.fine_reader else ''),
            **(dict(status=task.state,state=task.state_key) if task else status('error')),
            **action('open_abbyy' if caps.fine_reader else ''),checked_at=stamp(),validated=ready,functional=False,
            message=message,checks=checks,task_digest=task.digest if task else '')


JOB_STATES=('waiting','submitted','processing','completed','failed','cancel_requested')
JOB_LABELS=dict(zip(JOB_STATES,(lambda:AbbyyTexts.tr("Waiting"),lambda:AbbyyTexts.tr("Handed over for processing"),lambda:AbbyyTexts.tr("In progress"),
    lambda:AbbyyTexts.tr("Completed"),lambda:AbbyyTexts.tr("Failed"),lambda:AbbyyTexts.tr("Cancellation requested"))))


def compression_facts(checks):
    """MRC flag and JPEG quality from the probe's checks, or (None, None) where unknown."""
    from types import SimpleNamespace
    from .abbyy_tasks import TaskFile
    text=check_value(SimpleNamespace(checks=checks),'abbyy_compression')
    # Proofs saved by earlier releases hold the German text.
    match=re.fullmatch(r'MRC (an|aus), JPEG (100|[1-9]?\d)',text)
    if match:return match[1]=='an',int(match[2])
    for mrc in (True,False):
        for quality in range(101):
            if TaskFile(Path(),'',mrc=mrc,jpeg=quality).compression==text:return mrc,quality
    return None,None


def used_pages(checks):
    from types import SimpleNamespace
    text=check_value(SimpleNamespace(checks=checks),'abbyy_usage')
    first=text.split()[0] if text.split() else ''
    return int(first) if first.isdigit() else 0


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
