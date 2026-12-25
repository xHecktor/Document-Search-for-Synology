"""One shared Hot Folder handoff, then per-file collection in the OCR worker."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import time
import uuid
from ..errors import ConfigurationError,UserCancelled
from ..pdf_audit.cache import signature
from .engine import copy_bounded
from .tool_models import safe_path
from .abbyy_tasks import selected
from .abbyy_usage import Usage

from PySide6.QtCore import QObject


class AbbyyBatchTexts(QObject):
    pass



def decode_log(data):
    if data.startswith((b'\xff\xfe',b'\xfe\xff')):return data.decode('utf-16')
    try:return data.decode('utf-8-sig')
    except UnicodeError:return data.decode('cp1252')


LOG_ERROR=re.compile(r'^\s*(?:\d{1,2}\.\d{1,2}\.\d{4},\s*\d{1,2}:\d{2}:\d{2}\s+)?((?:Fehler|Error)\b(?!\s*/).*)$')
LOG_PAGES=re.compile(r'^\s*Verarbeitete Seiten:\s*(\d+)\.?\s*$',re.M)


def log_errors(text):
    """Return causes without the optional measured date/time prefix."""
    return tuple(match[1] for line in text.splitlines() if (match:=LOG_ERROR.match(line)))


def log_pages(text):
    counts=LOG_PAGES.findall(text)
    return int(counts[-1]) if counts and 0<=int(counts[-1])<=5000 else None


def logs(root):
    return {path:(path.stat().st_mtime_ns,path.stat().st_size) for path in root.glob('Hot Folder Log*.txt') if path.is_file() and not path.is_symlink()}


@dataclass
class Pending:
    job: dict
    name: str
    incoming: Path
    output: Path
    staged: Path
    signature: tuple=()
    stable: tuple=()
    done: bool=False


class Batch:
    def __init__(self,config,event,progress,*,selector=selected,usage=None,clock=time.monotonic,wait=None,expected_digest=''):
        self.config,self.event,self.progress=config,event,progress
        self.expected_digest=expected_digest
        self.selector,self.usage,self.clock=selector,usage or Usage(),clock
        self.wait=wait or (lambda seconds:time.sleep(seconds))
    def run(self,jobs):
        if not jobs:return {}
        task,all_tasks,warnings=self.selector(self.config,self.event)
        if task is None or not task.ready:raise ConfigurationError(AbbyyBatchTexts.tr("ABBYY task not ready: %1").replace('%1','; '.join(task.problems) if task else AbbyyBatchTexts.tr("No valid task selected")))
        if self.expected_digest and task.digest!=self.expected_digest:raise ConfigurationError(AbbyyBatchTexts.tr("The ABBYY task changed since the confirmation. Check and confirm it again before a new job."))
        pages=sum(job['pages'] for job in jobs)
        reservation=self.usage.reserve(pages,self.config.abbyy_page_reserve,self.event)
        pending=[];errors={};handed=False;log_counts={};used_logs=set();started=self.clock();before={}
        try:
            incoming=safe_path(Path(task.incoming));output=safe_path(Path(task.outgoing))
            before=logs(output)
            clean_scope=not any(incoming.glob('*.pdf')) and not any(output.glob('*.pdf'))
            for job in jobs:
                if self.event.is_set():raise UserCancelled()
                name='sds-'+uuid.uuid4().hex+'.pdf'
                staged=safe_path(incoming/'.sds-staging'/name)
                item=Pending(job,name,incoming/name,output/name,staged)
                pending.append(item)
                with Path(job['input']).open('rb') as source,staged.open('xb') as target:
                    copy_bounded(source,target,min(self.config.ocr_max_mb,128)*1024**2,self.event)
            # Re-read configuration immediately before the shared handoff.
            checked,unused,unused_warnings=self.selector(self.config,self.event)
            if checked is None or not checked.ready or (checked.digest,checked.incoming,checked.outgoing)!=(task.digest,task.incoming,task.outgoing):
                raise ConfigurationError(AbbyyBatchTexts.tr("The ABBYY task changed since the preparation. No handoff."))
            if self.event.is_set():raise UserCancelled()
            started=self.clock()
            for item in pending:
                if item.incoming.exists() or item.output.exists():raise ConfigurationError(AbbyyBatchTexts.tr("Unexpected name collision. No foreign file was overwritten."))
                os.replace(item.staged,item.incoming);handed=True
                item.signature=signature(item.incoming.stat())
            self.progress(AbbyyBatchTexts.tr("Handed over to ABBYY, waiting for the next cycle (up to 1 min)"))
            deadline=started+min(1800,120+30*pages)
            cancelling=False;new_log=False
            while not all(item.done for item in pending):
                now=self.clock()
                if self.event.is_set() and not cancelling:
                    cancelling=True;self.progress(AbbyyBatchTexts.tr("Cancellation requested. A job ABBYY has already read finishes outside the app; late results are discarded."))
                    for item in pending:
                        try:safe_path(item.incoming).unlink(missing_ok=True)
                        except OSError:pass
                current=logs(output)
                for path,identity in current.items():
                    if before.get(path)==identity:continue
                    new_log=True
                    safe_path(path)
                    if not 0<identity[1]<=1024**2:continue
                    try:text=decode_log(path.read_bytes())
                    except (OSError,UnicodeError):continue
                    causes=log_errors(text);count=log_pages(text)
                    matching=[item for item in pending if item.name.casefold() in text.casefold()]
                    if not matching and clean_scope and count is not None and any(item.output.is_file() for item in pending):
                        names={item.name for item in pending};known=names|{item.output.stem+' (2).pdf' for item in pending}
                        if not any(p.name not in names for p in incoming.glob('*.pdf')) and not any(p.name not in known for p in output.glob('*.pdf')) and len([p for p,i in current.items() if before.get(p)!=i])==1 and not causes:matching=pending
                    if not matching:continue
                    used_logs.add(path)
                    if count is not None:log_counts[path]=count
                    else:log_counts.pop(path,None)
                    for line in causes:
                        for item in matching:
                            if str(item.incoming).casefold() in line.casefold():
                                errors[item.name]=ConfigurationError(line[:2000]);item.done=True
                for item in pending:
                    if item.done:continue
                    safe_path(item.output)
                    duplicate=item.output.with_name(item.output.stem+' (2).pdf')
                    if duplicate.exists():
                        errors[item.name]=ConfigurationError(AbbyyBatchTexts.tr("The ABBYY output has the unexpected suffix (2). Not taken over."));item.done=True;continue
                    if item.output.is_file():
                        size=item.output.stat().st_size
                        if size==0:continue
                        if size>min(self.config.ocr_max_mb,128)*1024**2:
                            errors[item.name]=ConfigurationError(AbbyyBatchTexts.tr("The ABBYY output exceeds the size limit."));item.done=True;continue
                        if not item.stable or item.stable[0]!=size:item.stable=(size,now)
                        elif now-item.stable[1]>=2:
                            try:
                                from pypdf import PdfReader
                                doc=PdfReader(item.output,strict=True)
                                if len(doc.pages)!=item.job['pages'] or not any((page.extract_text() or '').strip() for page in doc.pages):raise ValueError()
                                if cancelling:errors[item.name]=UserCancelled()
                                else:
                                    with item.output.open('rb') as source,Path(item.job['output']).open('xb') as target:
                                        copy_bounded(source,target,min(self.config.ocr_max_mb,128)*1024**2,self.event)
                                if not cancelling and getattr(self.usage,'root',None) is not None:
                                    from .abbyy_value_evidence import Evidence
                                    try:Evidence(self.usage.root).confirm(dict(task.fields))
                                    except (OSError,ConfigurationError):
                                        from ..diagnostics import event as record
                                        record('abbyy_value_evidence',outcome='not_saved')
                                item.done=True
                            except UserCancelled:errors[item.name]=UserCancelled();item.done=True
                            except Exception as error:
                                from ..diagnostics import failure
                                failure('abbyy_output', error)
                                errors[item.name]=ConfigurationError(AbbyyBatchTexts.tr("The ABBYY output is not completely readable, has a different page count or no text layer."));item.done=True
                    if item.incoming.exists() and signature(item.incoming.stat())!=item.signature:
                        errors[item.name]=ConfigurationError(AbbyyBatchTexts.tr("The file handed over to ABBYY was changed. Not taken over."));item.done=True
                if all(item.done for item in pending):break
                if now-started>=150 and not new_log and all(not item.incoming.exists() or signature(item.incoming.stat())==item.signature for item in pending if not item.done):
                    error=UserCancelled() if cancelling else ConfigurationError(AbbyyBatchTexts.tr("Hot Folder did not pick up the file. Is the task %1 started?").replace('%1',task.name))
                    for item in pending:
                        if not item.done:errors[item.name]=error;item.done=True
                    break
                if now>=deadline:
                    for item in pending:
                        if not item.done:errors[item.name]=UserCancelled() if cancelling else ConfigurationError(AbbyyBatchTexts.tr("ABBYY time limit reached."));item.done=True
                    break
                if any(item.stable for item in pending) or new_log:self.progress(AbbyyBatchTexts.tr("In progress"))
                self.wait(.25)
            return {item.job['key']:errors.get(item.name) for item in pending}
        finally:
            for item in pending:
                for path in (item.incoming,item.staged,item.output,item.output.with_name(item.output.stem+' (2).pdf')):
                    try:safe_path(path).unlink(missing_ok=True)
                    except (OSError,ConfigurationError):pass
            for path in used_logs:
                if path in before:continue
                try:safe_path(path).unlink(missing_ok=True)
                except (OSError,ConfigurationError):pass
            if not handed:self.usage.settle(reservation,0)
            elif log_counts and sum(log_counts.values())>=sum(item.job['pages'] for item in pending if item.done and item.name not in errors):
                # ABBYY may split pages. Reject the resulting PDF, but account
                # for all pages already charged by its own attributable log.
                self.usage.settle(reservation,min(5000,sum(log_counts.values())))
            else:self.progress(AbbyyBatchTexts.tr("ABBYY usage is not clearly confirmed by the log. Reserved pages stay counted as a precaution."))
