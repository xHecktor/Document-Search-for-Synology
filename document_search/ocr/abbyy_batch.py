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


def signature_of(path):
    return signature(path.stat())


def new_logs(before,current):
    """Logs that appeared or grew since the start."""
    return {path:identity for path,identity in current.items() if before.get(path)!=identity}


def remove(path):
    try:safe_path(path).unlink(missing_ok=True)
    except (OSError,ConfigurationError):pass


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
    error: Exception|None=None

    @property
    def duplicate(self):
        """Name that Hot Folder uses if the output already exists."""
        return self.output.with_name(self.output.stem+' (2).pdf')

    def finish(self,error=None):
        """The last error counts; a success never clears an earlier one."""
        self.done=True
        if error is not None:self.error=error


class Batch:
    def __init__(self,config,event,progress,*,selector=selected,usage=None,clock=time.monotonic,wait=None,expected_digest=''):
        self.config,self.event,self.progress=config,event,progress
        self.expected_digest=expected_digest
        self.selector,self.usage,self.clock=selector,usage or Usage(),clock
        self.wait=wait or (lambda seconds:time.sleep(seconds))
        self.maximum=min(config.ocr_max_mb,128)*1024**2
        self.pending=[]
        self.handed=self.cancelling=self.new_log=False
        # Logs that belong to this job, and the page counts they state.
        self.used_logs,self.log_counts=set(),{}
        self.before={}

    def run(self,jobs):
        """Key of each job → its error, or None if the output was collected."""
        if not jobs:return {}
        self.task=self.ready_task()
        pages=sum(job['pages'] for job in jobs)
        reservation=self.usage.reserve(pages,self.config.abbyy_page_reserve,self.event)
        try:
            self.incoming=safe_path(Path(self.task.incoming));self.output=safe_path(Path(self.task.outgoing))
            self.before=logs(self.output)
            self.clean_scope=not any(self.incoming.glob('*.pdf')) and not any(self.output.glob('*.pdf'))
            for job in jobs:self.stage(job)
            self.check_task_unchanged()
            if self.event.is_set():raise UserCancelled()
            started=self.clock()
            self.hand_over()
            self.collect(started,started+min(1800,120+30*pages))
            return {item.job['key']:item.error for item in self.pending}
        finally:
            self.clean_up()
            self.settle(reservation)

    def ready_task(self):
        task,all_tasks,warnings=self.selector(self.config,self.event)
        if task is None or not task.ready:raise ConfigurationError(AbbyyBatchTexts.tr("ABBYY task not ready: %1").replace('%1','; '.join(task.problems) if task else AbbyyBatchTexts.tr("No valid task selected")))
        if self.expected_digest and task.digest!=self.expected_digest:raise ConfigurationError(AbbyyBatchTexts.tr("The ABBYY task changed since the confirmation. Check and confirm it again before a new job."))
        return task

    def stage(self,job):
        """Copy the input next to the watched folder, under a name that only this job uses."""
        if self.event.is_set():raise UserCancelled()
        name='sds-'+uuid.uuid4().hex+'.pdf'
        staged=safe_path(self.incoming/'.sds-staging'/name)
        self.pending.append(Pending(job,name,self.incoming/name,self.output/name,staged))
        with Path(job['input']).open('rb') as source,staged.open('xb') as target:
            copy_bounded(source,target,self.maximum,self.event)

    def check_task_unchanged(self):
        """Re-read configuration immediately before the shared handoff."""
        task=self.task
        checked,all_tasks,warnings=self.selector(self.config,self.event)
        if checked is None or not checked.ready or (checked.digest,checked.incoming,checked.outgoing)!=(task.digest,task.incoming,task.outgoing):
            raise ConfigurationError(AbbyyBatchTexts.tr("The ABBYY task changed since the preparation. No handoff."))

    def hand_over(self):
        for item in self.pending:
            if item.incoming.exists() or item.output.exists():raise ConfigurationError(AbbyyBatchTexts.tr("Unexpected name collision. No foreign file was overwritten."))
            os.replace(item.staged,item.incoming);self.handed=True
            item.signature=signature_of(item.incoming)
        self.progress(AbbyyBatchTexts.tr("Handed over to ABBYY, waiting for the next cycle (up to 1 min)"))

    def open_items(self):
        return [item for item in self.pending if not item.done]

    def collect(self,started,deadline):
        while self.open_items():
            now=self.clock()
            if self.event.is_set() and not self.cancelling:self.withdraw()
            self.read_logs()
            for item in self.pending:
                if not item.done:self.collect_output(item,now)
            if not self.open_items():break
            error=self.give_up(now-started,now>=deadline)
            if error is not None:
                for item in self.open_items():item.finish(error)
                break
            if any(item.stable for item in self.pending) or self.new_log:self.progress(AbbyyBatchTexts.tr("In progress"))
            self.wait(.25)

    def withdraw(self):
        self.cancelling=True;self.progress(AbbyyBatchTexts.tr("Cancellation requested. A job ABBYY has already read finishes outside the app; late results are discarded."))
        for item in self.pending:
            try:safe_path(item.incoming).unlink(missing_ok=True)
            except OSError:pass

    def give_up(self,elapsed,expired):
        """Error of the unfinished files if nothing more can be expected."""
        ignored=elapsed>=150 and not self.new_log and all(
            not item.incoming.exists() or signature_of(item.incoming)==item.signature for item in self.open_items())
        if not ignored and not expired:return None
        if self.cancelling:return UserCancelled()
        if ignored:return ConfigurationError(AbbyyBatchTexts.tr("Hot Folder did not pick up the file. Is the task %1 started?").replace('%1',self.task.name))
        return ConfigurationError(AbbyyBatchTexts.tr("ABBYY time limit reached."))

    def read_logs(self):
        """Take over errors and page counts from logs that can be attributed to this job."""
        current=logs(self.output)
        for path,(modified,size) in new_logs(self.before,current).items():
            self.new_log=True
            safe_path(path)
            if not 0<size<=1024**2:continue
            try:text=decode_log(path.read_bytes())
            except (OSError,UnicodeError):continue
            causes=log_errors(text);count=log_pages(text)
            matching=[item for item in self.pending if item.name.casefold() in text.casefold()]
            if not matching and count is not None and not causes and self.is_only_job(current):matching=self.pending
            if not matching:continue
            self.used_logs.add(path)
            if count is not None:self.log_counts[path]=count
            else:self.log_counts.pop(path,None)
            for line in causes:
                for item in matching:
                    if str(item.incoming).casefold() in line.casefold():item.finish(ConfigurationError(line[:2000]))

    def is_only_job(self,current):
        """Whether a log without file names can only mean this job."""
        if not self.clean_scope or not any(item.output.is_file() for item in self.pending):return False
        names={item.name for item in self.pending};known=names|{item.duplicate.name for item in self.pending}
        return (all(path.name in names for path in self.incoming.glob('*.pdf'))
                and all(path.name in known for path in self.output.glob('*.pdf'))
                and len(new_logs(self.before,current))==1)

    def collect_output(self,item,now):
        safe_path(item.output)
        if item.duplicate.exists():
            return item.finish(ConfigurationError(AbbyyBatchTexts.tr("The ABBYY output has the unexpected suffix (2). Not taken over.")))
        if item.output.is_file():
            size=item.output.stat().st_size
            if size==0:return
            if size>self.maximum:
                return item.finish(ConfigurationError(AbbyyBatchTexts.tr("The ABBYY output exceeds the size limit.")))
            if not item.stable or item.stable[0]!=size:item.stable=(size,now)
            elif now-item.stable[1]>=2:self.take_over(item)
        if item.incoming.exists() and signature_of(item.incoming)!=item.signature:
            item.finish(ConfigurationError(AbbyyBatchTexts.tr("The file handed over to ABBYY was changed. Not taken over.")))

    def take_over(self,item):
        """Check an output that no longer grows and copy it to the job."""
        try:
            from pypdf import PdfReader
            doc=PdfReader(item.output,strict=True)
            if len(doc.pages)!=item.job['pages'] or not any((page.extract_text() or '').strip() for page in doc.pages):raise ValueError()
            if self.cancelling:return item.finish(UserCancelled())
            with item.output.open('rb') as source,Path(item.job['output']).open('xb') as target:
                copy_bounded(source,target,self.maximum,self.event)
            self.confirm_values()
            item.finish()
        except UserCancelled:item.finish(UserCancelled())
        except Exception as error:
            from ..diagnostics import failure
            failure('abbyy_output', error)
            item.finish(ConfigurationError(AbbyyBatchTexts.tr("The ABBYY output is not completely readable, has a different page count or no text layer.")))

    def confirm_values(self):
        """Remember that a job with these task values succeeded."""
        if getattr(self.usage,'root',None) is None:return
        from .abbyy_value_evidence import Evidence
        try:Evidence(self.usage.root).confirm(dict(self.task.fields))
        except (OSError,ConfigurationError):
            from ..diagnostics import event as record
            record('abbyy_value_evidence',outcome='not_saved')

    def clean_up(self):
        for item in self.pending:
            for path in (item.incoming,item.staged,item.output,item.duplicate):remove(path)
        for path in self.used_logs:
            if path not in self.before:remove(path)

    def settle(self,reservation):
        """Replace the reserved pages by the used ones, if that is certain."""
        counted=sum(self.log_counts.values())
        if not self.handed:self.usage.settle(reservation,0)
        elif self.log_counts and counted>=sum(item.job['pages'] for item in self.pending if item.done and item.error is None):
            # ABBYY may split pages. Reject the resulting PDF, but account
            # for all pages already charged by its own attributable log.
            self.usage.settle(reservation,min(5000,counted))
        else:self.progress(AbbyyBatchTexts.tr("ABBYY usage is not clearly confirmed by the log. Reserved pages stay counted as a precaution."))
