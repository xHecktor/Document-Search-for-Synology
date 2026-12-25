"""Fixed argument lists; bounded probes and honest foreign-setup cancellation."""
from document_search import console_process

import os
import subprocess
import tempfile
import time
import sys
import json
from pathlib import Path
from .errors import ConfigurationError, UserCancelled, worker_error_text
from PySide6.QtCore import QObject


class ToolProcessesTexts(QObject):
    pass


MAX_OUTPUT=1024*1024


def run(command,event,*,timeout=15,foreign_setup=False,env=None):
    if os.name=='nt' and foreign_setup:
        from .windows_setup import run_elevated
        return run_elevated(command,event,timeout=timeout)
    if os.name=='nt' and getattr(sys,'frozen',False):
        return isolated(command,event,timeout=timeout,foreign_setup=foreign_setup,env=env)
    return native_run(command,event,timeout=timeout,foreign_setup=foreign_setup,env=env)


def native_run(command,event,*,timeout=15,foreign_setup=False,env=None):
    if event.is_set():raise UserCancelled()
    if os.name=='nt' and foreign_setup:
        from .windows_setup import run_elevated
        return run_elevated(command,event,timeout=timeout)
    options={}
    with tempfile.TemporaryFile() as output:
        try:
            process=console_process.popen(list(map(str,command)),stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL if foreign_setup else output,
                stderr=subprocess.STDOUT,env=env,**options, purpose='tool_probe', gui=foreign_setup and str(command[0])!=sys.executable)
        except OSError as error:
            from .windows_setup import start_failure
            raise start_failure(error) from None
        deadline=time.monotonic()+timeout if timeout else None
        try:
            while process.poll() is None:
                if event.is_set() and not foreign_setup:raise UserCancelled()
                if deadline is not None and time.monotonic()>=deadline:
                    raise ConfigurationError(lambda: ToolProcessesTexts.tr("The program check reached its time limit."))
                if not foreign_setup and os.fstat(output.fileno()).st_size>MAX_OUTPUT:
                    raise ConfigurationError(lambda: ToolProcessesTexts.tr("The program output is too large."))
                # A started foreign setup is cancelled in its own Windows dialog;
                # the application only prevents subsequent installation steps.
                time.sleep(.05)
            if event.is_set() and not foreign_setup:raise UserCancelled()
            output.seek(0)
            data=output.read(MAX_OUTPUT+1)
            if len(data)>MAX_OUTPUT:raise ConfigurationError(lambda: ToolProcessesTexts.tr("The program output is too large."))
            return process.returncode,data.decode('utf-8',errors='replace')
        finally:
            if process.poll() is None and not foreign_setup:
                process.terminate()
                try:process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill();process.wait(timeout=2)


def isolated(command,event,*,timeout,foreign_setup,env):
    from .i18n import interface_language
    from .ocr.private_temp import private_directory
    selectors={'PATH','TESSDATA_PREFIX','UV_TOOL_DIR','UV_TOOL_BIN_DIR','NO_COLOR','UV_NO_PROGRESS'}
    with private_directory(prefix='sds-tool-process-') as folder:
        root=Path(folder);job=root/'job.json';result=root/'result.json'
        job.write_text(json.dumps({'command':list(map(str,command)),'timeout':timeout,'foreign_setup':foreign_setup,
            'language':interface_language(),
            'environment':{key:value for key,value in (env or {}).items() if key in selectors}}),encoding='utf-8')
        code,_=native_run([sys.executable,'--tool-process',str(job),str(result)],event,
            timeout=None if foreign_setup else (timeout or 15)+5,foreign_setup=foreign_setup)
        if code or not result.is_file() or result.stat().st_size>6*MAX_OUTPUT:
            raise ConfigurationError(lambda: ToolProcessesTexts.tr("The isolated tool process could not confirm the result."))
        value=json.loads(result.read_text(encoding='utf-8'))
        if 'error' in value:
            error=ConfigurationError(value['error']);error.code=value.get('error_code',-1);error.winerror=error.code;error.diagnostic_reason=str(error)
            raise error
        return value['code'],value['text']


def run_job(job_file,result_file):
    import threading
    from .ocr.discovery import prepare_external_loader
    from .tool_registry import refreshed_environment
    prepare_external_loader()
    language = None
    try:
        raw=Path(job_file).read_bytes()
        if len(raw)>65536:raise ValueError()
        job=json.loads(raw)
        language = job.get("language")
        if not job['foreign_setup']:
            from .pdf_audit.resource_limit import limit_memory
            if not limit_memory(memory_bytes=1024**3,kill_children=True):raise ValueError()
        env=refreshed_environment()
        for key in tuple(env):
            if key.startswith('UV_') and key not in {'UV_TOOL_DIR','UV_TOOL_BIN_DIR'}:env.pop(key)
        env.update(job['environment'])
        code,text=native_run(job['command'],threading.Event(),timeout=job['timeout'],foreign_setup=job['foreign_setup'],env=env)
        value={'code':code,'text':text}
    except ConfigurationError as error:
        value = {"error": worker_error_text(language, lambda error=error: str(error)), "error_code": getattr(error, "code", -1)}
    except Exception:
        # An unexpected error can include private paths or process details.
        value = {"error": worker_error_text(
            language, lambda: ToolProcessesTexts.tr("The isolated tool process failed.")
        )}
    Path(result_file).write_text(json.dumps(value),encoding='utf-8')
    return 0
