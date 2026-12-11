"""Read-only Hot Folder task inspection. No code writes or launches a task."""
from dataclasses import dataclass,replace
import csv
import hashlib
import io
import json
import os
import re
from pathlib import Path
import uuid
import xml.etree.ElementTree as ET
from ..errors import ConfigurationError,UserCancelled
from ..tool_processes import run
from .tool_models import safe_path

NAMESPACE='http://www.abbyy.com/HotFolder/Engine/TaskImpl'
MAX_TASK=1024**2


def local_name(tag):return tag.rsplit('}',1)[-1]


def attribute(node,name):
    """Read only this element, never another format or batch's options."""
    values=[value for key,value in node.attrib.items() if local_name(key)==name] if node is not None else []
    return values[0] if len(values)==1 else None


def children(node,name):
    return [child for child in node if local_name(child.tag)==name] if node is not None else []


def child(node,name):
    values=children(node,name)
    return values[0] if len(values)==1 else None


@dataclass(frozen=True)
class TaskFile:
    file: Path
    name: str
    valid: bool=False
    problems: tuple=()
    incoming: str=''
    outgoing: str=''
    mrc: bool|None=None
    jpeg: int|None=None
    digest: str=''
    warnings: tuple=()
    fields: tuple=()
    languages: tuple=()
    @property
    def ready(self):return self.valid and not self.problems
    @property
    def state(self):
        from .abbyy_values import UNKNOWN
        return f"Passt nicht ({len(self.problems)})" if self.problems else "Unbekannt" if any(UNKNOWN in warning for warning in self.warnings) else "Bereit"
    @property
    def lossy(self):return self.mrc is True or self.jpeg is not None and self.jpeg<75
    @property
    def compression(self):
        if self.mrc is None or self.jpeg is None:return 'unbekannt'
        return 'MRC '+('an' if self.mrc else 'aus')+', JPEG '+str(self.jpeg)


def read_task(path):
    path=Path(path);fallback=TaskFile(path,path.stem)
    try:
        safe_path(path)
        if not path.is_file() or not 0<path.stat().st_size<=MAX_TASK:raise ValueError()
        data=path.read_bytes()
        if len(data)>MAX_TASK or not data.strip(b'\0'):raise ValueError()
        text=data.decode('utf-16') if data.startswith((b'\xff\xfe',b'\xfe\xff')) else data.decode('utf-8-sig')
        if '<!DOCTYPE' in text.upper() or '<!ENTITY' in text.upper():raise ValueError()
        root=ET.fromstring(text)
        if root.tag!='{'+NAMESPACE+'}hfTask' or not 0<len(root.get('name','').strip())<=256:raise ValueError()
        nodes=list(root.iter())
        if len(nodes)>20000:raise ValueError()
        stack=[(root,0)]
        while stack:
            node,depth=stack.pop()
            if depth>64:raise ValueError()
            stack.extend((child,depth+1) for child in node)
        engines=[node for node in nodes if local_name(node.tag)=='engineTask']
        images=[node for node in nodes if local_name(node.tag)=='addImages']
        if len(engines)!=1 or len(images)!=1:raise ValueError()
        engine=child(root,'engineTask');source=child(engine,'addImages')
        if engine is None or source is None:raise ValueError()
        saves=children(child(engine,'saveStepsCollection'),'step')
        if not saves:raise ValueError()
        save=saves[0] if len(saves)==1 else None
        pdf=child(child(save,'exportOptions'),'pdfOptions')
        picture=child(pdf,'pictureOptions')
        post=child(engine,'postProcessing')
        values={key:attribute(node,key) for node,keys in (
            (root,('name','startType')),(source,('folderType','folderPath','processSubfolders')),
            (engine,('fileSplitMode',)),(save,('exportFormat','exportOptionsModification','exportName','savePath')),
            (pdf,('exportMode','options')),(picture,('jpegQuality',)),(post,('postProcessAction',))) for key in keys}
        values['saveStepCount']=len(saves)
        from .abbyy_values import assess
        assessed,unknown=assess(values);problems=list(assessed);advisory=list(unknown)
        if len(saves)!=1:problems.append('Es ist nicht genau ein Speicherschritt vorhanden')
        languages=tuple(dict.fromkeys(token.strip() for node in nodes if local_name(node.tag)=='language' for token in (attribute(node,'languages') or '').split(',') if token.strip()))
        values['languages']=','.join(languages)
        digest=hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest()
        evaluated=set(values)
        for index,node in enumerate(nodes):
            for key,value in node.attrib.items():
                if local_name(key) not in evaluated or local_name(key)=='postProcessAction':values['raw:'+str(index)+':'+local_name(node.tag)+'.'+local_name(key)]=value
        incoming=values['folderPath'] or '';outgoing=values['savePath'] or ''
        if not incoming:problems.append('Eingabeordner fehlt oder ist mehrdeutig')
        if not outgoing:problems.append('Ausgabeordner fehlt oder ist mehrdeutig')
        flags=values['options'];mrc=None;jpeg=values['jpegQuality']
        if flags is not None:
            tokens=[flag.strip() for flag in flags.split(',')] if flags.strip() else []
            if all(re.fullmatch(r'PDFEOA_[A-Za-z0-9_]+',flag) for flag in tokens):mrc='PDFEOA_UseMRC' in tokens
        quality=int(jpeg) if jpeg is not None and jpeg.isdecimal() and 0<=int(jpeg)<=100 else None
        return TaskFile(path,root.get('name').strip(),True,tuple(problems),incoming,outgoing,
                        mrc,quality,digest,tuple(advisory),tuple(values.items()),languages)
    except (OSError,ValueError,ET.ParseError,UnicodeError,ConfigurationError):return replace(fallback,problems=('Aufgabendatei ist beschädigt oder hat einen unbekannten Aufbau',))


def task_directory():
    base=os.environ.get('LOCALAPPDATA')
    return Path(base)/'ABBYY/FineReader/14.00/HotFolder' if base else None


def tasks(directory=None):
    root=Path(directory) if directory is not None else task_directory()
    if root is None or not root.is_dir():return ()
    safe_path(root)
    files=sorted((p for p in root.iterdir() if p.suffix.casefold()=='.hft'),key=lambda p:p.name.casefold())
    if len(files)>256:raise ConfigurationError('Zu viele Hot-Folder-Aufgaben. Keine Übergabe.')
    result=tuple(read_task(path) for path in files)
    duplicate={task.name for task in result if sum(t.name==task.name for t in result)>1}
    return tuple(replace(task,valid=False,problems=task.problems+('Aufgabenname ist mehrdeutig',)) if task.name in duplicate else task for task in result)


def running(event,*,runner=run):
    if os.name!='nt':return False
    code,text=runner(['tasklist','/FI','IMAGENAME eq HotFolder.exe','/FO','CSV','/NH'],event,timeout=10)
    return not code and any(row and row[0].casefold()=='hotfolder.exe' for row in csv.reader(io.StringIO(text)))


def writable(folder,*,staging=False):
    path=safe_path(Path(folder))
    if not path.is_dir():raise ConfigurationError('Ordner fehlt')
    if getattr(path.stat(),'st_file_attributes',0)&(0x1000|0x40000|0x400000):raise ConfigurationError('Ordner ist nicht vollständig lokal verfügbar')
    if staging:
        path=safe_path(path/'.sds-staging');path.mkdir(exist_ok=True)
    # A private uniquely owned probe is the only temporary write during checks.
    probe=path/('.sds-probe-'+uuid.uuid4().hex)
    try:
        with probe.open('xb') as out:out.write(b'SDS');out.flush();os.fsync(out.fileno())
        if probe.read_bytes()!=b'SDS':raise ConfigurationError('Leseprüfung fehlgeschlagen')
    finally:probe.unlink(missing_ok=True)


def check_task(task,event,*,is_running=running):
    if event.is_set():raise UserCancelled()
    if not task.valid:return task
    from .abbyy_values import assess
    assessed,unknown=assess(dict(task.fields)) if task.fields else ((),())
    problems=list(dict.fromkeys((*task.problems,*assessed)))
    try:
        incoming=safe_path(Path(task.incoming));outgoing=safe_path(Path(task.outgoing))
        if outgoing.resolve()==incoming.resolve() or outgoing.resolve().is_relative_to(incoming.resolve()):problems.append('Ausgabe liegt im Eingang oder ist mit ihm identisch')
        for folder,label,stage in ((incoming,'Eingang',True),(outgoing,'Ausgabe',False)):
            try:writable(folder,staging=stage)
            except (OSError,ConfigurationError):problems.append(label+' ist nicht vollständig lokal les- und schreibbar')
    except (OSError,ValueError,ConfigurationError):problems.append('Ordner sind nicht eindeutig lokal und absolut')
    if not is_running(event):problems.append('HotFolder.exe läuft nicht')
    return replace(task,problems=tuple(dict.fromkeys(problems)))


def selected(config,event,*,directory=None,is_running=running):
    all_tasks=tasks(directory)
    task=next((t for t in all_tasks if t.name==config.abbyy_task_name and t.valid),None)
    warnings=tuple('Aufgabendatei '+t.file.name+' ist beschädigt. Hot Folder startet damit eventuell nicht. Bei beendetem Hot Folder sichern und entfernen.' for t in all_tasks if not t.valid)
    return (check_task(task,event,is_running=is_running) if task else None),all_tasks,warnings


@dataclass(frozen=True)
class TaskDetail:
    label: str
    value: str
    state: str='neutral'


def task_details(task,*,used=0,reserve=4500,replacing=False,summary_error=''):
    """Read-only task facts and per-row assessment, independent of widgets."""
    values=dict(task.fields) if task else {}
    present=lambda key:values.get(key) or 'Nicht ausgewiesen'
    valid=bool(task and task.valid)
    errors=task.problems if task else ('Keine Aufgabe gewählt',)
    names={'English':'Englisch','French':'Französisch','German':'Deutsch','GermanNewSpelling':'Deutsch','Spanish':'Spanisch','Italian':'Italienisch'}
    languages=', '.join(dict.fromkeys(names.get(name,name) for name in task.languages)) if task else ''
    pdf=all(values.get(key)==value for key,value in (('exportFormat','pdf'),('exportOptionsModification','PdfSearchable'),('exportMode','BPEM_ImageOnText')))
    rows=[TaskDetail('Aufgabe',task.name if task else 'Keine Aufgabe gewählt','neutral' if valid and not summary_error else 'error'),
        TaskDetail('Eingang',task.incoming if task and task.incoming else 'Fehlt','ready' if task and task.incoming and values.get('folderType')=='local' else 'error'),
        TaskDetail('Ausgabe',task.outgoing if task and task.outgoing else 'Fehlt','ready' if task and task.outgoing else 'error'),
        TaskDetail('Zeitplan','Jede Minute' if values.get('startType')=='everyMinute' else present('startType'),'neutral' if values.get('startType')=='everyMinute' else 'warning'),
        TaskDetail('Unterordner','werden nicht mitverarbeitet' if values.get('processSubfolders')=='false' else 'werden mitverarbeitet; App-Export ist flach' if values.get('processSubfolders')=='true' else 'Nicht ausgewiesen','neutral' if values.get('processSubfolders')=='false' else 'warning'),
        TaskDetail('Aufteilung','Ein Dokument je Datei' if values.get('fileSplitMode')=='documentOnFile' and values.get('saveStepCount')==1 else present('fileSplitMode'),'ready' if values.get('fileSplitMode')=='documentOnFile' and values.get('saveStepCount')==1 else 'error'),
        TaskDetail('Ausgabe','Durchsuchbares PDF, Bild über Text' if pdf else ', '.join(str(present(key)) for key in ('exportFormat','exportOptionsModification','exportMode')),'ready' if pdf else 'error'),
        TaskDetail('Ausgabename','wie Quelldatei' if values.get('exportName')=='[F]' else present('exportName'),'ready' if values.get('exportName')=='[F]' else 'error'),
        TaskDetail('Nachbearbeitung','keine' if values.get('postProcessAction')=='nothing' else present('postProcessAction'),'neutral'),
        TaskDetail('OCR-Sprachen',languages or 'Nicht ausgewiesen'),
        TaskDetail('Bildkompression',task.compression if task else 'Nicht bestätigt','warning' if task and (task.mrc is None or task.jpeg is None or replacing and task.lossy) else 'neutral'),
        TaskDetail('Kontingent',f'{used} von 5000 Seiten in 30 Tagen' if used is not None else 'Nicht bestätigt','warning' if used is None or used>=reserve else 'neutral')]
    from .abbyy_values import display,FIELDS
    translations={'Zeitplan':'startType','Unterordner':'processSubfolders','Aufteilung':'fileSplitMode','Ausgabename':'exportName'}
    for i,row in enumerate(rows):
        key=translations.get(row.label)
        if key:
            value,state,instruction=display(key,values.get(key));rows[i]=replace(row,value=value+('\n'+instruction if instruction else ''),state=state)
        elif row.label=='Ausgabe' and i>2:
            parts=[display(key,values.get(key)) for key in ('exportFormat','exportOptionsModification','exportMode')]
            state='error' if any(part[1]=='error' for part in parts) else 'warning' if any(part[1]=='warning' for part in parts) else 'ready'
            rows[i]=replace(row,value=', '.join(part[0] for part in parts)+('\n'+next((part[2] for part in parts if part[2]),'') if state!='ready' else ''),state=state)
    if summary_error:
        rows[0]=replace(rows[0],value=rows[0].value+' · '+summary_error.splitlines()[0],state='error')
    elif errors and not any(row.state=='error' for row in rows):rows[0]=replace(rows[0],value=rows[0].value+' · '+errors[0],state='error')
    return tuple(rows)


def task_metadata_signature(known=()):
    """Read only metadata, including newly created task files; no profile writes."""
    files={Path(task.file) for task in known if getattr(task,'file',None)}
    root=task_directory()
    try:
        if root and root.is_dir():
            for path in root.iterdir():
                if path.suffix.casefold()=='.hft':files.add(path)
                if len(files)>256:break
        return tuple(sorted((str(path),path.stat().st_mtime_ns if path.is_file() else None) for path in files))
    except OSError:return None
