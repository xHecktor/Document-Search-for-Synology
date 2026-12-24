"""Optional Office layout conversion using an isolated LibreOffice process."""
from document_search import console_process


import os
import hashlib
import re
from contextlib import contextmanager
from functools import lru_cache
from ..data_paths import data_root
from ..download_lock import entry_lock
from .. import diagnostics
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time

from ..errors import ConfigurationError, UserCancelled
from PySide6.QtCore import QObject


class OfficeTexts(QObject):
    pass


MAX_PDF = 500 * 1024 * 1024
PROFILE = '''<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting">
<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>
<prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop>
<prop oor:name="DisableActiveContent" oor:op="fuse"><value>true</value></prop>
</item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update">
<prop oor:name="Link" oor:op="fuse"><value>2</value></prop>
<prop oor:name="Field" oor:op="fuse"><value>false</value></prop>
<prop oor:name="Chart" oor:op="fuse"><value>false</value></prop>
</item>
<item oor:path="/org.openoffice.Office.Calc/Content/Update">
<prop oor:name="Link" oor:op="fuse"><value>1</value></prop>
</item>
</oor:items>'''


def find_office(executable=""):
    if executable:
        path = Path(executable)
        if not path.is_absolute() or path.name.lower() not in {"soffice.exe", "soffice.com", "soffice", "libreoffice", "libreoffice.exe"}:
            raise ConfigurationError(lambda: OfficeTexts.tr("Choose an absolute path to the LibreOffice program soffice."))
        if not path.is_file():
            raise ConfigurationError(lambda: OfficeTexts.tr("The selected LibreOffice program was not found."))
        return path
    for name in ("soffice.com", "libreoffice", "soffice"):
        found = shutil.which(name)
        if found:
            return Path(found)
    if os.name == "nt":
        for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            directory = os.environ.get(name)
            if directory:
                for binary in ("soffice.com", "soffice.exe"):
                    path = Path(directory) / "LibreOffice/program" / binary
                    if path.is_file():
                        return path
    if os.name == 'nt':
        from ..tool_registry import office_candidates
        for path in office_candidates():
            if path.is_file():return path
    return None


def _stop(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        console_process.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=10, purpose='office_preview')
    else:
        os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=10)


def run_controlled(command, cancelled, *, timeout, cwd=None):
    if cancelled.is_set():
        raise UserCancelled()
    options = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    process = console_process.popen(command, cwd=cwd, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options, purpose='office_preview')
    deadline = time.monotonic() + timeout
    try:
        while process.poll() is None:
            if cancelled.wait(0.1):
                raise UserCancelled()
            if time.monotonic() >= deadline:
                raise ConfigurationError(lambda: OfficeTexts.tr("The Office operation exceeded the time limit."))
        return process.returncode
    finally:
        _stop(process)


def convert_pdf(data, extension, executable, cancelled):
    from ..tool_usage import using
    with using("libreoffice"):
        return _convert_pdf(data, extension, executable, cancelled)


CACHE_LIMIT = 300 * 1024 * 1024


def office_version(executable):
    try:info=Path(executable).stat()
    except OSError:return 'unknown'
    return _office_version(str(executable),info.st_mtime_ns,info.st_size)


@lru_cache(maxsize=8)
def _office_version(executable,modified,size):
    try:
        result=console_process.run([str(executable),'--version'],capture_output=True,timeout=10,purpose='office_preview')
        text=result.stdout.decode('utf-8',errors='replace') if isinstance(result.stdout,bytes) else result.stdout
        return text.strip() if result.returncode==0 else 'unknown'
    except (OSError,subprocess.SubprocessError):return 'unknown'


def single_page_filter(version, extension):
    match=re.search(r'(\d+)\.(\d+)',version)
    if extension in {'.xls','.xlsx','.ods'} and match and tuple(map(int,match.groups())) >= (7,4):
        return 'pdf:calc_pdf_Export:{"SinglePageSheets":{"type":"boolean","value":"true"}}'
    return 'pdf'


@contextmanager
def prepared_profile(root, fallback, cancelled):
    try:
        lock=entry_lock(root,'office-profile',cancelled,timeout=0)
        lock.__enter__()
    except ConfigurationError:
        yield fallback
        return
    try:yield root/'office-profile'
    finally:lock.__exit__(None,None,None)


def prune_cache(cache):
    files=sorted(cache.glob('*.pdf'),key=lambda p:p.stat().st_mtime)
    total=sum(p.stat().st_size for p in files)
    for path in files:
        if total<=CACHE_LIMIT:break
        size=path.stat().st_size;path.unlink(missing_ok=True);total-=size


def has_cache():
    return next((data_root() / 'office-cache').glob('*.pdf'), None) is not None


def clear_cache():
    root=data_root();root.mkdir(parents=True,exist_ok=True)
    with entry_lock(root,'office-cache'):
        cache=root/'office-cache'
        if cache.exists():
            for path in cache.glob('*.pdf'):path.unlink(missing_ok=True)


def _convert_pdf(data, extension, executable, cancelled, *, reuse_profile=True, use_cache=True, reuse_service=True):
    if cancelled.is_set():raise UserCancelled()
    root=data_root();root.mkdir(parents=True,exist_ok=True)
    version=office_version(str(executable))
    key=hashlib.sha256(data+extension.encode()+version.encode()).hexdigest()
    cache=root/'office-cache';cache.mkdir(exist_ok=True)
    timings=dict(profile_ms=0.,convert_ms=0.,bytes=len(data),extension=extension,cached=False,mode='single')
    try:
        with entry_lock(root,'office-cache',cancelled):
            target=cache/(key+'.pdf')
            if use_cache and target.is_file() and target.stat().st_size<=MAX_PDF:
                pdf=target.read_bytes()
                if pdf.startswith(b'%PDF-'):
                    timings['cached']=True;return pdf
        with tempfile.TemporaryDirectory(prefix='sds-preview-') as directory:
            work=Path(directory)
            @contextmanager
            def disposable():yield work/'profile'
            with (prepared_profile(root,work/'profile',cancelled) if reuse_profile else disposable()) as profile:
                started=time.perf_counter()
                user=profile/'user';user.mkdir(parents=True,exist_ok=True)
                # Reassert security on each use; LibreOffice may rewrite the profile.
                (user/'registrymodifications.xcu').write_text(PROFILE,encoding='utf-8')
                timings['profile_ms']=round((time.perf_counter()-started)*1000,2)
                document=work/('document'+extension);document.write_bytes(data)
                started=time.perf_counter()
                output=work/'document.pdf'
                from .office_service import SERVICE
                converted=reuse_service and SERVICE.convert(executable,document,output,extension,root,cancelled)
                if converted:
                    result=0;timings['mode']='service'
                else:
                    result=run_controlled([str(executable),'-env:UserInstallation='+profile.as_uri(),
                    '--headless','--nologo','--nodefault','--norestore','--convert-to',
                    single_page_filter(version,extension),'--outdir',str(work),str(document)],
                    cancelled,timeout=60,cwd=work)
                timings['convert_ms']=round((time.perf_counter()-started)*1000,2)
                if result or not output.is_file() or output.stat().st_size>MAX_PDF:
                    raise ConfigurationError(lambda: OfficeTexts.tr("The Office file could not be shown as a PDF preview."))
                pdf=output.read_bytes()
                if not pdf.startswith(b'%PDF-'):
                    raise ConfigurationError(lambda: OfficeTexts.tr("LibreOffice did not return a valid, bounded PDF preview."))
        if use_cache and len(pdf)<=CACHE_LIMIT:
            with entry_lock(root,'office-cache',cancelled):
                temporary=cache/(key+'.tmp');temporary.write_bytes(pdf);temporary.replace(cache/(key+'.pdf'));prune_cache(cache)
        return pdf
    finally:diagnostics.event('office_convert',**timings)


def install_office(cancelled):
    """Compatibility entry point sharing the catalog's explicit install backend."""
    from ..config.settings import Config
    from ..external_tools import OfficeProvider
    provider=OfficeProvider(Config())
    return provider.execute(provider.prepare(cancelled),cancelled).validated
