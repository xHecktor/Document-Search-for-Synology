"""One isolated, serialized LibreOffice service; idle expiry and safe fallback."""
import atexit,os,sys,subprocess,threading,uuid
from pathlib import Path
from functools import lru_cache
from .. import console_process
from ..errors import ConfigurationError,UserCancelled
from PySide6.QtCore import QObject


class OfficeServiceTexts(QObject):
    pass


@lru_cache(maxsize=8)
def uno_python(executable):
    program=Path(executable).resolve().parent
    candidates=[program/'python.exe',program/'python',*program.glob('python-core-*/bin/python.exe')]
    if os.name!='nt':candidates.extend([Path('/usr/bin/python3'),Path(sys.executable)])
    for candidate in dict.fromkeys(candidates):
        if not candidate.is_file():continue
        try:
            result=console_process.run([str(candidate),'-c','import uno'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5,purpose='office_uno_probe')
            if result.returncode==0:return candidate
        except (OSError,subprocess.SubprocessError):pass
    return None

class OfficeService:
    def __init__(self,idle_seconds=600):
        self.lock=threading.RLock();self.process=None;self.timer=None;self.binding=None;self.idle_seconds=idle_seconds;self.stopping=False
    def stop(self):
        with self.lock:
            if self.timer:self.timer.cancel();self.timer=None
            if self.process:
                from .office import _stop
                try:
                    python=uno_python(self.binding[0]) if self.binding else None
                    if python and self.process.poll() is None:
                        try:
                            console_process.run([str(python),str(Path(__file__).with_name('office_uno.py')),self.pipe,'--shutdown'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5,purpose='office_service_stop')
                            self.process.wait(timeout=3)
                        except (OSError,subprocess.SubprocessError):pass
                    _stop(self.process)
                except (OSError,subprocess.SubprocessError):pass
                self.process=None;self.binding=None
    def shutdown(self,timeout=2):
        import time,signal
        from .. import diagnostics
        self.stopping=True
        if self.timer:self.timer.cancel();self.timer=None
        process=self.process
        if process is None:return
        started=time.monotonic();deadline=started+timeout;forced=False
        try:
            python=getattr(self,'python',None)
            if python:
                console_process.run([str(python),str(Path(__file__).with_name('office_uno.py')),self.pipe,'--shutdown'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=max(.05,timeout/2),purpose='office_service_stop')
            else:process.terminate()
            process.wait(timeout=max(.01,deadline-time.monotonic()-.25))
        except (OSError,subprocess.SubprocessError):
            forced=True
            try:
                if os.name=='nt':
                    console_process.run(['taskkill','/PID',str(process.pid),'/T','/F'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=max(.05,deadline-time.monotonic()),purpose='office_service_stop')
                else:os.killpg(process.pid,signal.SIGKILL)
            except (OSError,subprocess.SubprocessError,TypeError):
                try:process.kill()
                except OSError:pass
        finally:
            self.process=None;self.binding=None
            diagnostics.event('office_service_stop',outcome='forced' if forced else 'graceful',elapsed_ms=round((time.monotonic()-started)*1000,2))
    def start(self,executable,root,cancelled):
        from .office import PROFILE
        if self.stopping or cancelled.is_set():raise UserCancelled()
        with self.lock:
            if self.stopping or cancelled.is_set():raise UserCancelled()
            binding=(str(executable),str(root))
            if self.process is None or self.process.poll() is not None or self.binding!=binding:
                self.stop();self.binding=binding;self.pipe='sds_'+uuid.uuid4().hex
                profile=root/'office-service-profile';user=profile/'user';user.mkdir(parents=True,exist_ok=True)
                (user/'registrymodifications.xcu').write_text(PROFILE,encoding='utf-8')
                options={'creationflags':getattr(subprocess,'CREATE_NEW_PROCESS_GROUP',0)} if os.name=='nt' else {'start_new_session':True}
                self.process=console_process.popen([str(executable),'-env:UserInstallation='+profile.as_uri(),'--headless','--nologo','--nodefault','--norestore','--accept=pipe,name='+self.pipe+';urp;StarOffice.ServiceManager'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,purpose='office_service',**options)
            if cancelled.is_set():self.stop();raise UserCancelled()
    def warm(self,executable,root,cancelled):
        if self.stopping or cancelled.is_set():raise UserCancelled()
        self.python=uno_python(str(executable))
        if self.python is None:return False
        self.start(executable,root,cancelled)
        with self.lock:
            if self.timer:self.timer.cancel()
            self.timer=threading.Timer(self.idle_seconds,self.stop);self.timer.daemon=True;self.timer.start()
        return True
    def convert(self,executable,document,output,extension,root,cancelled):
        python=uno_python(str(executable));self.python=python
        if python is None:return False
        from .office import run_controlled
        with self.lock:
            if self.stopping or cancelled.is_set():raise UserCancelled()
            if self.timer:self.timer.cancel();self.timer=None
            binding=(str(executable),str(root))
            try:
                self.start(executable,root,cancelled)
                code=run_controlled([str(python),str(Path(__file__).with_name('office_uno.py')),self.pipe,str(document),str(output),extension],cancelled,timeout=60,cwd=document.parent)
                if code or not output.is_file():raise ConfigurationError(lambda: OfficeServiceTexts.tr("The Office service could not convert."))
                return True
            except UserCancelled:
                self.stop();raise
            except (OSError,ConfigurationError,subprocess.SubprocessError):
                self.stop();return False
            finally:
                if self.process is not None:
                    self.timer=threading.Timer(self.idle_seconds,self.stop);self.timer.daemon=True;self.timer.start()

SERVICE=OfficeService()
def shutdown():SERVICE.shutdown()
atexit.register(shutdown)
