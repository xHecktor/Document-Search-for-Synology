"""Optional program checks/installations with independent jobs and per-tool state."""
from dataclasses import replace
import threading

from PySide6.QtCore import QObject,QThreadPool,QTimer,Signal,Qt

from document_search.ui.message_dialog import MessageBox

from ..external_tools import ToolCatalog,ToolInfo,NAMES,stamp
from ..tool_messages import ToolError,message_text,note
from ..tool_states import action,has_action,has_status,state_key
from ..errors import UserCancelled,SearchError
from .workers import Task


class ToolUpdateTexts(QObject):
    pass


# Status of a job while it waits for or runs in its worker.
JOB_STATES={'install':'installing','remove':'uninstalling','model_install':'installing_models','model_remove':'removing_model'}


class ToolUpdates(QObject):
    changed=Signal()

    def __init__(self,window,catalog=None):
        super().__init__(window)
        self.window=window
        self.catalog=catalog or ToolCatalog(lambda:window.config)
        self.states={key:ToolInfo(key) for key in NAMES}
        self.checked_bindings={}
        from ..tool_proofs import ProofStore
        self.proofs=ProofStore(window.settings_store.path.parent/'tool-checks.json')
        self.states.update({key:value for key,value in self.proofs.latest().items() if key in self.states})
        self.model_inventories={}
        self.inventory_file=window.settings_store.path.parent/'model-inventory.json'
        try:
            import json
            from ..ocr.model_inventory import ModelLanguage
            if not self.inventory_file.is_symlink() and self.inventory_file.stat().st_size<=1024**2:
                self.model_inventories={key:tuple(ModelLanguage(**row) for row in rows) for key,rows in json.loads(self.inventory_file.read_text(encoding='utf-8')).items() if key in {'tesseract','paddleocr'}}
        except (OSError,ValueError,TypeError,AttributeError):pass
        self.abbyy_tasks=()
        self.function_bindings={}
        self.manual_pending=set()
        self.jobs={}
        self.contexts={}
        self.active={}
        self.cancel_events={}
        self.cancelled=set()
        self.pending_requests=set()
        self.failure_notes={}
        self.pending_languages={}
        self.custom_callbacks={}
        self.pool=QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.closing=False
        self.close_timer=QTimer(self)
        self.close_timer.setSingleShot(True)
        self.close_timer.timeout.connect(window.close)

    @property
    def busy(self):return bool(self.jobs)

    @property
    def ghostscript_ready(self):return self.states['ghostscript'].functional

    @ghostscript_ready.setter
    def ghostscript_ready(self,value):
        self.states['ghostscript']=replace(self.states['ghostscript'],functional=bool(value))

    @property
    def ghostscript_message(self):return self.states['ghostscript'].message or note('ghostscript_unchecked')

    @ghostscript_message.setter
    def ghostscript_message(self,value):
        self.states['ghostscript']=replace(self.states['ghostscript'],message=value)

    @property
    def installing(self):return any(kind in {'install','remove','model_install','model_remove'} for key,kind,binding in self.contexts.values())

    def binding(self,key):
        return self.config_binding(key,self.window.config)

    @staticmethod
    def config_binding(key,config):
        if key=='ghostscript':return (config.ghostscript_executable,)
        if key=='paddleocr':return (config.paddle_runtime,config.ocr_languages)
        if key=='abbyy':return (config.abbyy_executable,config.abbyy_hotfolder_executable,config.abbyy_task_name,config.abbyy_page_reserve)
        if key!='libreoffice':
            return (config.ocr_executable,config.tesseract_executable,config.ocr_tessdata,config.ocr_languages)
        return (config.office_executable,)

    def recheck_manual(self):
        if self.closing or self.window.closing:return
        for key in tuple(self.manual_pending):self.check(key,updates=False)

    def submit(self,key,kind,operation,*,cancel_event=None):
        if self.closing or key in self.active:return
        self.window.request_id+=1
        identifier=self.window.request_id
        task=Task(identifier,'tool_'+kind,None)
        task.baseline_info=self.states[key]
        from ..windows_setup import owner_hwnd
        hwnd=int(self.window.winId()) if hasattr(self.window,'winId') else 0
        def invoke(event):
            token=owner_hwnd.set(hwnd)
            try:return operation(event,lambda text:task.signals.progress.emit(identifier,'tool_'+kind,text))
            finally:owner_hwnd.reset(token)
        task.operation=invoke
        task.signals.completed.connect(self.completed)
        task.signals.failed.connect(self.failed)
        task.signals.exception_raised.connect(self.exception)
        task.signals.finished.connect(self.finished)
        task.signals.progress.connect(self.progress)
        self.jobs[identifier]=task
        self.contexts[identifier]=(key,kind,self.binding(key))
        self.active[key]=identifier
        if cancel_event is not None:self.cancel_events[identifier]=cancel_event
        self.states[key]=replace(self.states[key],functional=False,**state_key(JOB_STATES.get(kind,'checking_release' if key=='ghostscript' and kind=='prepare' else 'checking')),message='')
        self.changed.emit()
        self.pool.start(task)
        return identifier

    def check(self,key,*,updates=True):
        if self.closing or self.window.closing or key in self.active:return
        if self.window.demo:
            self.states[key]=ToolInfo(key,**state_key('demo_unchecked'))
            self.changed.emit()
            return
        if key=='abbyy':
            def operation(event,progress):
                quick=self.catalog.quick_info(key)
                if quick is not None:return quick,()
                from ..ocr.abbyy_tasks import tasks,check_task
                return self.catalog.provider(key).probe(event,updates=False),tuple(check_task(task,event) for task in tasks())
            self.submit(key,'abbyy_check',operation)
            return
        def operation(event,progress):
            quick=self.catalog.quick_info(key)
            if quick is not None:return quick
            info=self.catalog.info(key,event) if updates else self.catalog.provider(key).probe(event,updates=False)
            return self.ensure_function(key,info,event,progress)
        self.submit(key,'check',operation)

    def ensure_checked(self,key):
        """Reuse a session result; explicit check buttons still force a probe."""
        if self.checked_bindings.get(key)!=self.binding(key):self.check(key,updates=False)

    def check_all(self,*,updates=True):
        for key in self.states:self.check(key,updates=updates)
        dictionary=getattr(self.window._runtime,'dictionary',None)
        if updates and dictionary is not None and dictionary.installed():self.window.search_flow_part.download_dictionary()

    def ensure_function(self,key,info,event,progress):
        if key=='abbyy' or not info.validated or not info.path:return info
        proven=self.proofs.proven(info,self.window.config)
        if proven:return proven
        previous=self.proofs.latest().get(key)
        if info.functional and previous is None:
            self.proofs.remember(info,self.window.config)
            return info
        try:
            from ..tool_proofs import fingerprint
            before=fingerprint(info,self.window.config,receipt=False)
            previous=self.proofs.valid_languages(info,self.window.config)
            pending=set(self.window.config.ocr_languages.split('+'))-set(previous)
            config=replace(self.window.config,ocr_languages='+'.join(sorted(pending))) if pending and key in {'tesseract','ocrmypdf'} else self.window.config
            result=self.function_result(self.catalog.provider(key,config),info,event,progress)
            if result.functional:result=replace(result,ready_languages=tuple(sorted(set(result.ready_languages)|set(previous))))
            if before!=fingerprint(result,self.window.config,receipt=False):
                return replace(result,functional=False,ready_languages=(),**state_key('present'),message=note('changed_during_check'))
            self.proofs.remember(result,self.window.config)
            return result
        except UserCancelled:raise
        except (SearchError,OSError,ValueError) as error:
            result=replace(info,functional=False,ready_languages=(),**state_key('function_failed'),message=getattr(error,'note','') or str(error))
            self.proofs.remember(result,self.window.config)
            return result
        except (TypeError,AttributeError):
            return replace(info,functional=False,ready_languages=(),**state_key('check_impossible'),
                           message=note('function_check_unavailable'))

    def mark_failure(self,key,reason):
        if key not in self.states:return
        self.states[key]=replace(self.states[key],functional=False,ready_languages=(),**state_key('error'),message=str(reason))
        self.proofs.remember(self.states[key],self.window.config)
        self.function_bindings.pop(key,None)
        self.changed.emit()

    def request(self,key,*,preserve_languages=False,families=None):
        if self.closing or self.window.closing:return
        if self.window.demo:
            MessageBox.information(self.window,ToolUpdateTexts.tr("Demo mode"),ToolUpdateTexts.tr("Set up programs in the normal application."))
            return
        if key in self.active:
            context=self.contexts.get(self.active[key])
            if context and context[1]=='check':self.pending_requests.add(key)
            return
        if key=="abbyy":
            self.window.open_abbyy();return
        if key not in self.catalog.factories:
            self.window.open_ocr_setup()
            return
        provider=self.catalog.provider(key)
        if key=='paddleocr' and families:provider.desired_families=tuple(families)
        identifier=self.submit(key,'prepare',lambda event,progress:(provider,provider.prepare(event)))
        if identifier is not None:self.jobs[identifier].preserve_languages=preserve_languages

    def completed(self,identifier,kind,value):
        context=self.contexts.get(identifier)
        if context is None:return
        task=self.jobs.get(identifier)
        if task is not None and task.cancelled.is_set():return
        key,operation,binding=context
        if self.closing or self.window.closing:return
        if binding!=self.binding(key):
            self.states[key]=ToolInfo(key,**state_key('path_changed'))
            self.changed.emit()
            return
        if operation in ('check','abbyy_check'):
            self.checked_bindings[key]=binding
        if operation=='abbyy_check':
            self.states[key],self.abbyy_tasks=value
            self.changed.emit()
        elif operation=='inventory':self.inventory_completed(identifier,key,*value)
        elif operation=='custom':
            self.active.pop(key,None)
            callback,baseline=self.custom_callbacks.pop(identifier)
            self.states[key]=baseline
            self.changed.emit()
            callback(value)
        elif operation=='prepare_remove':self.removal_prepared(key,binding,*value)
        elif operation=='prepare':self.setup_prepared(key,binding,*value,preserve_languages=getattr(task,'preserve_languages',False))
        elif operation=='install' and key=='tesseract' and has_status(value,'confirm_languages'):
            self.states[key]=value;self.active.pop(key,None);self.changed.emit()
            selected=getattr(task,'selected_languages',None)
            self.install_languages(selected or self.window.config.ocr_languages,default_after=selected)
        else:self.program_checked(key,operation,binding,value,task)

    def inventory_completed(self,identifier,key,info,rows):
        callback,_=self.custom_callbacks.pop(identifier)
        self.model_inventories[key]=tuple(rows)
        self.store_inventories()
        self.states[key]=info
        if info.functional:self.function_bindings[key]=self.binding(key)
        self.changed.emit();callback(rows)

    def store_inventories(self):
        """Only a cache for the next start: a failed write is no error for the user."""
        import json,os,tempfile
        from dataclasses import asdict
        from pathlib import Path
        try:
            self.inventory_file.parent.mkdir(parents=True,exist_ok=True)
            descriptor,name=tempfile.mkstemp(prefix='model-inventory-',dir=self.inventory_file.parent)
            try:
                with os.fdopen(descriptor,'w',encoding='utf-8') as output:json.dump({engine:[asdict(row) for row in items] for engine,items in self.model_inventories.items()},output,ensure_ascii=False)
                os.replace(name,self.inventory_file)
            finally:Path(name).unlink(missing_ok=True)
        except (OSError,ValueError,TypeError):pass

    def removal_prepared(self,key,binding,provider,plan):
        self.active.pop(key,None)
        self.states[key]=plan.info;self.changed.emit()
        if plan.method=='windows':
            from .. import external
            from PySide6.QtCore import QUrl
            external.open_url(QUrl('ms-settings:appsfeatures'))
            return
        #: %1 is the program and its version, %2 explains what is removed.
        text=ToolUpdateTexts.tr("%1\n\n%2\n\nThe active OCR engine is reset to Automatic after the removal is verified. Uninstall now?").replace('%2',message_text(plan.explanation)).replace('%1',NAMES[key]+' '+(plan.info.version or ToolUpdateTexts.tr("(version unknown)")))
        if not self.user_agrees(key,ToolUpdateTexts.tr("Confirm uninstallation"),text):return
        if binding!=self.binding(key) or self.closing or self.window.closing:return
        from ..component_lifecycle import execute_removal
        event=threading.Event()
        self.submit(key,'remove',lambda unused,progress:execute_removal(provider,plan,event,progress),cancel_event=event)

    def setup_prepared(self,key,binding,provider,plan,*,preserve_languages):
        self.active.pop(key,None)
        self.states[key]=plan.info
        self.changed.emit()
        selected_languages=None
        if key in {'tesseract','ocrmypdf','paddleocr'} and plan.info.installed is False and not has_action(plan.info,'install_uv') and not preserve_languages:
            selected_languages=self.select_install_languages(key)
            if not selected_languages:return
            provider.config=replace(provider.config,ocr_languages=selected_languages)
            plan=replace(plan,config=provider.config)
        #: %1 is the program.
        explanation=message_text(plan.explanation) or ToolUpdateTexts.tr("%1 is set up through the confirmed package manager in version %2.").replace('%2',plan.info.available).replace('%1',NAMES[key])
        office=ToolUpdateTexts.tr("LibreOffice is installed under Program Files; Windows may ask for administrator rights.")+' ' if key=='libreoffice' else ''
        #: %1 explains the setup, %2 is an extra note for LibreOffice or empty.
        text=ToolUpdateTexts.tr("%1 %2Internet access and possibly administrator rights are needed. The package and source terms are accepted. Your own documents stay untouched. Please cancel a Windows setup already started there; canceling here stops further steps. Continue now?").replace('%2',office).replace('%1',explanation)
        #: %1 is the program.
        title=ToolUpdateTexts.tr("Set up %1").replace('%1',NAMES[key])
        if not self.user_agrees(key,title,text) or self.closing or self.window.closing:
            self.states[key]=replace(plan.info,**state_key('not_started'))
            self.changed.emit()
            return
        if binding!=self.binding(key):
            self.states[key]=replace(plan.info,**state_key('settings_changed'));self.changed.emit();return
        event=threading.Event()
        job=self.submit(key,'install',lambda unused,progress:provider.execute(plan,event,progress),cancel_event=event)
        if job is not None:
            self.jobs[job].initial_info=plan.info
            self.jobs[job].selected_languages=selected_languages

    def user_agrees(self,key,title,text):
        yes,no=MessageBox.StandardButton.Yes,MessageBox.StandardButton.No
        return MessageBox.question(self.action_parent(key),title,text,yes|no,no)==yes

    def program_checked(self,key,operation,binding,value,task):
        """Result of a check, a function check, an installation or a removal."""
        if operation=='check':
            value=self.with_earlier_proof(key,binding,value,getattr(task,'baseline_info',None))
        installed=operation in {'install','model_install'}
        if (operation=='function' or installed) and value.functional:value=replace(value,function_checked_at=stamp())
        self.states[key]=value
        if key in self.manual_pending and value.installed and value.functional:self.manual_pending.discard(key)
        if installed and value.functional and value.installed and not self.store_installation(key,value,task):return
        if operation=='remove' and (value.installed is False or key=='paddleocr' and value.settings==(('paddle_runtime',''),)):
            self.store_removal(key,value)
        if value.functional:self.function_bindings[key]=self.binding(key)
        if value.functional and operation in {'check','function','install','model_install'}:
            self.proofs.remember(value,self.window.config)
        self.changed.emit()

    def with_earlier_proof(self,key,binding,value,baseline):
        """A check of the same program keeps the result of the last function check."""
        same=(baseline and baseline.functional and self.function_bindings.get(key)==binding and value.validated
              and (value.path,value.version,value.languages)==(baseline.path,baseline.version,baseline.languages)
              and has_status(value,'present','current','update_available','update_unknown'))
        if not same:return value
        return replace(value,functional=True,ready_languages=baseline.ready_languages,function_checked_at=baseline.function_checked_at or baseline.checked_at)

    def store_installation(self,key,value,task):
        """``False`` if the installation wants to change other settings than its own."""
        from ..component_lifecycle import remember_install
        try:remember_install(value,getattr(task,'initial_info',ToolInfo(key)))
        except (OSError,ValueError,SearchError):pass
        changes=dict(value.settings) if value.settings else ({'office_executable':value.path} if key=='libreoffice' else {})
        if getattr(task,'selected_languages',None):changes['ocr_languages']=task.selected_languages
        allowed={'ghostscript_executable','office_executable','ocr_executable','tesseract_executable','ocr_tessdata','paddle_runtime','ocr_languages'}
        if not set(changes)<=allowed:return False
        if not self.store_settings(changes):
            self.states[key]=replace(value,message=note('path_not_saved'))
        return True

    def store_removal(self,key,value):
        field={'libreoffice':'office_executable','tesseract':'tesseract_executable','ocrmypdf':'ocr_executable','paddleocr':'paddle_runtime'}.get(key)
        changes={field:''} if field else {}
        if self.window.config.ocr_engine==key:changes['ocr_engine']='auto'
        if not self.store_settings(changes):
            self.states[key]=replace(value,message=note('removed_unsaved'))
        elif 'ocr_engine' in changes:
            self.states[key]=replace(value,message=note('engine_reset',value.message))

    def store_settings(self,changes):
        config=replace(self.window.config,**changes)
        try:self.window.settings_store.save(config)
        except OSError:return False
        self.window.config=config
        self.window.service.config=config
        self.sync_settings(changes)
        return True

    def sync_settings(self,changes):
        """Refresh untouched draft fields without replacing the user's other edits."""
        from PySide6.QtCore import QSignalBlocker
        from PySide6.QtWidgets import QWidget
        from shiboken6 import isValid
        dialog=self.window.settings_dialog
        if not isinstance(dialog,QWidget) or not isValid(dialog):return
        names={'office_executable':'office','ocr_executable':'ocr_executable',
            'tesseract_executable':'tesseract_executable','ocr_tessdata':'ocr_tessdata','paddle_runtime':'paddle_runtime','ocr_engine':'ocr_engine'}
        synced={}
        for key,value in changes.items():
            widget=getattr(dialog,names.get(key,key),None)
            current=(widget.currentData() if key=='ocr_engine' else widget.text()) if widget is not None else None
            if widget is not None and current==getattr(dialog.config,key):
                with QSignalBlocker(widget):
                    if key=='ocr_engine':widget.setCurrentIndex(widget.findData(value))
                    else:widget.setText(value)
                synced[key]=value
        if synced:dialog.config=replace(dialog.config,**synced)

    def progress(self,identifier,kind,text):
        context=self.contexts.get(identifier)
        if context:
            key,_,_=context
            self.states[key]=replace(self.states[key],status=text,message=text)
            self.changed.emit()

    def exception(self,identifier,kind,error):
        if isinstance(error,UserCancelled):self.cancelled.add(identifier)
        # Refusals of the providers carry a key; the worker's text is already translated.
        if identifier in self.contexts:
            self.failure_notes[identifier]=getattr(error,'note','') or ('' if isinstance(error,SearchError) else note('action_failed'))

    def failed(self,identifier,kind,text,expired):
        context=self.contexts.get(identifier)
        text=self.failure_notes.pop(identifier,'') or text
        if context:
            key,_,binding=context
            if context[1] in ('check','abbyy_check') and identifier not in self.cancelled and binding==self.binding(key):self.checked_bindings[key]=binding
            if context[1]=='inventory':
                callback,baseline=self.custom_callbacks.pop(identifier)
                self.states[key]=baseline;self.changed.emit();callback((),text)
                return
            task=self.jobs.get(identifier)
            if getattr(task,'draft_function',False):
                callback,baseline=self.custom_callbacks.pop(identifier)
                self.states[key]=baseline
                self.changed.emit()
                callback(replace(baseline,functional=False,**state_key('function_failed'),message=text))
                return
            self.states[key]=replace(self.states[key],functional=False,**state_key('cancelled' if identifier in self.cancelled else 'not_completed'),message=text)
            if identifier not in self.cancelled:
                self.states[key]=replace(self.states[key],ready_languages=())
                self.proofs.remember(self.states[key],self.window.config)
            if context[1]=='function':self.states[key]=replace(self.states[key],function_checked_at=stamp(),checked_at=stamp())
            self.changed.emit()

    def finished(self,identifier):
        task=self.jobs.pop(identifier,None)
        context=self.contexts.pop(identifier,None)
        self.cancel_events.pop(identifier,None)
        self.custom_callbacks.pop(identifier,None)
        self.failure_notes.pop(identifier,None)
        self.cancelled.discard(identifier)
        if context:
            key,_,_=context
            if self.active.get(key)==identifier:
                self.active.pop(key,None)
                if task and task.cancelled.is_set():
                    self.states[key]=replace(self.states[key],**state_key('check_cancelled'))
        self.changed.emit()
        if context and context[0] in self.pending_requests and not self.closing:
            self.pending_requests.discard(context[0])
            self.request(context[0])
        if context and context[0] in self.pending_languages and not self.closing:
            self.check_languages(context[0],self.pending_languages.pop(context[0]))
        if self.closing and not self.jobs:self.close_timer.start(0)

    def cancel(self,key=None):
        if key is None:self.pending_requests.clear()
        else:self.pending_requests.discard(key)
        for identifier,task in self.jobs.items():
            context=self.contexts.get(identifier)
            if context is None or key is not None and context[0]!=key:continue
            if identifier in self.cancel_events:
                self.cancel_events[identifier].set()
                tool=context[0]
                self.states[tool]=replace(self.states[tool],**state_key('stopped'),message=note('stop_windows_setup'))
            else:task.cancelled.set()
        self.changed.emit()

    def custom_office(self,executable,callback):
        baseline=self.states["libreoffice"]
        config=replace(self.window.config,office_executable=executable)
        provider=self.catalog.provider("libreoffice",config)
        identifier=self.submit("libreoffice","custom",lambda event,progress:provider.probe(event,updates=False))
        if identifier is not None:self.custom_callbacks[identifier]=(callback,baseline)

    def close(self):
        self.closing=True
        self.pending_requests.clear()
        self.cancel()
        if not self.jobs:self.close_timer.stop()

    def check_ghostscript(self,callback):
        from ..ocr.tools import ghostscript_check
        baseline=self.states['ghostscript']
        configured=self.window.config.ghostscript_executable
        identifier=self.submit('ghostscript','custom',lambda event,progress:ghostscript_check(event,configured=configured))
        if identifier is not None:
            def ready(result):
                self.ghostscript_ready,text=result;self.ghostscript_message=text
                self.changed.emit();callback(text)
            self.custom_callbacks[identifier]=(ready,baseline)

    def uninstall(self,key):
        if self.closing or self.window.closing or self.window.demo or key in self.active:return
        from ..component_lifecycle import prepare_removal
        provider=self.catalog.provider(key)
        self.submit(key,'prepare_remove',lambda event,progress:(provider,prepare_removal(provider,event)))

    def check_function(self,key,config=None):
        if self.window.demo or self.closing:return
        provider=self.catalog.provider(key,config)
        def operation(event,progress):
            info=provider.probe(event,updates=False)
            if not info.validated or not info.path or has_status(info,'unsupported_version'):return info
            return self.function_result(provider,info,event,progress)
        if config is not None and config!=self.window.config:
            baseline=self.states[key]
            def ready(info):
                dialog=getattr(self.window,'settings_dialog',None)
                from shiboken6 import isValid
                if dialog is not None and isValid(dialog):
                    try:matches=self.config_binding(key,dialog.processing_config())==self.config_binding(key,config)
                    except SearchError:matches=False
                    if matches:
                        dialog.draft_program_states[key]=(config,info)
                        dialog.show_program_path(key,info)
                        dialog.refresh_ocr_options()
                        if info.functional:self.proofs.remember(info,config)
            identifier=self.submit(key,'custom',operation)
            if identifier is not None:
                self.custom_callbacks[identifier]=(ready,baseline)
                self.jobs[identifier].draft_function=True
        else:self.submit(key,'function',operation)

    @staticmethod
    def function_result(provider,info,event,progress):
        key=info.identifier
        progress(note('synthetic_function_check'))
        from ..ocr.tool_selftest import tesseract_test,ocr_test
        if key=='tesseract':tesseract_test(info.path,provider.config,event,provider.call)
        elif key=='ocrmypdf':ocr_test(provider.config,event)
        elif key in {'libreoffice','ghostscript'}:provider.self_test(info.path,event)
        elif key=='paddleocr':
            from ..external_tools import ToolPlan
            root=provider.active_root()
            if root is None:return info
            done=provider.execute(ToolPlan(replace(info,**action('self_test')),('selftest',),provider.config,payload=root),event,progress)
            # The full probe names the runtime folder; without it the proof matches no later start.
            return replace(provider.probe(event,updates=False),settings=done.settings)
        else:return info
        return replace(info,functional=True,ready_languages=tuple(provider.config.ocr_languages.split('+')) if key in {'tesseract','ocrmypdf'} else (),
                       **state_key('function_passed'),checked_at=stamp(),function_checked_at=stamp())

    def manage_languages(self,key,*,parent=None):
        if key not in {'tesseract','ocrmypdf','paddleocr'}:return
        from .ocr_models_dialog import OcrModelsDialog
        dialog=getattr(self,'models_dialog',None)
        from shiboken6 import isValid
        if dialog is not None and isValid(dialog) and dialog.isVisible():
            if dialog.key!=('tesseract' if key=='ocrmypdf' else key):dialog.set_engine(key)
            dialog.raise_();dialog.activateWindow();return
        owner=parent or getattr(self.window,'settings_dialog',None) or self.window
        if not isValid(owner):owner=self.window
        if dialog is None or not isValid(dialog):
            dialog=OcrModelsDialog(self.window,key,owner);self.models_dialog=dialog
        else:
            import time
            from .latency import OpenMeasurement
            started=time.perf_counter()
            dialog.setParent(owner,Qt.WindowType.Dialog)
            dialog.setWindowModality(Qt.WindowModality.NonModal)
            dialog.set_engine(key)
            measurement=OpenMeasurement(dialog,'ocr_models',started)
            for identifier,context in tuple(self.contexts.items()):
                if context[0]==dialog.key and identifier in self.jobs:measurement.track(self.jobs[identifier])
        dialog.setModal(False);dialog.show();dialog.raise_();dialog.activateWindow()

    def action_parent(self,key):
        from shiboken6 import isValid
        for dialog in (getattr(self,'models_dialog',None),getattr(self.window,'settings_dialog',None)):
            if dialog is not None and isValid(dialog) and dialog.isVisible():return dialog
        return self.window

    def inventory_models(self,key,callback):
        baseline=self.states[key]
        if self.window.demo:
            from ..ocr.model_inventory import ModelLanguage
            from ..ocr.languages import tesseract_catalog
            catalog=tesseract_catalog()
            codes=('deu','eng') if key=='paddleocr' else tuple(catalog)
            from ..ocr.language_names import language_name
            callback(tuple(ModelLanguage(code,language_name(code)) for code in codes),ToolUpdateTexts.tr("Demo mode: no model check or installation."))
            return None
        from ..ocr.model_inventory import inventory
        provider=self.catalog.provider(key)
        proof=baseline if self.function_bindings.get(key)==self.binding(key) else None
        identifier=self.submit(key,'inventory',lambda event,progress:inventory(provider,event,proof))
        if identifier is not None:self.custom_callbacks[identifier]=(callback,baseline)
        return identifier

    def check_languages(self,key,codes):
        if self.window.demo or self.closing or not codes:return
        if key in self.active:
            self.pending_languages[key]=tuple(codes);return
        if key=='paddleocr':self.check_function(key);return
        from ..ocr.tool_selftest import tesseract_test
        from ..tool_usage import using
        config=replace(self.window.config,ocr_languages='+'.join(codes))
        provider=self.catalog.provider(key,config)
        def operation(event,progress):
            with using('tesseract','ocrmypdf'):
                info=provider.probe(event,updates=False)
                if not info.validated or not info.path:
                    raise ToolError('check_tesseract_first')
                tesseract_test(info.path,config,event,provider.call)
                old=self.proofs.proven(info,self.window.config)
                previous=set(old.ready_languages) if old else set()
                return replace(info,functional=True,ready_languages=tuple(sorted(previous|set(codes))),**state_key('function_passed'),checked_at=stamp())
        self.submit(key,'function',operation)

    def language_selected(self,engine,code):
        keys=('tesseract','paddleocr') if engine=='auto' else (engine,)
        for key in keys:
            info=self.states.get(key)
            if info is not None and info.installed and code in info.languages:
                self.check_languages(key,(code,))

    def install_languages(self,selected,*,import_system=False,repair=False,default_after=None):
        if self.window.demo or self.closing:return
        config=self.window.config
        provider=self.catalog.provider('tesseract',config)
        from ..ocr.tessdata import prepare,copy_models,verify_complete
        def confirmed(plan):
            if config!=self.window.config:return
            def operation(event,progress):
                from ..ocr.tool_models import install_models
                from ..ocr.tool_selftest import tesseract_test
                from ..ocr.languages import tesseract_catalog
                from ..tool_usage import updating
                with updating('tesseract','ocrmypdf'):
                    initial=provider.probe(event,updates=False)
                    if not initial.validated or not initial.path:raise ToolError('set_up_tesseract_first')
                    folder=copy_models(plan,event,progress)
                    selected_codes=set(filter(None,selected.split('+')))
                    desired={'deu','eng','osd'}|set(config.ocr_languages.split('+'))|selected_codes
                    download=desired-set(plan.previous)
                    if repair:download|=selected_codes
                    if not download<=set(tesseract_catalog()):raise ToolError('no_download_source')
                    if download:install_models(event,directory=folder,languages=tuple(sorted(download)),progress=progress,repair=repair)
                    # Also restore the known output configs in a previously migrated folder.
                    else:install_models(event,directory=folder,languages=(),progress=progress)
                    candidate=replace(config,ocr_tessdata=folder)
                    target=self.catalog.provider('tesseract',candidate)
                    actual=verify_complete(target,plan,event)
                    if not desired<=set(actual):raise ToolError('models_unreadable')
                    checked=tuple(sorted((selected_codes|set(config.ocr_languages.split('+')))-{'osd'}))
                    tesseract_test(initial.path,replace(candidate,ocr_languages='+'.join(checked)),event,target.call)
                    info=target.probe(event,updates=False)
                    return replace(info,functional=True,ready_languages=checked,**state_key('models_checked'),settings=(('ocr_tessdata',folder),))
            job=self.submit('tesseract','model_install',operation)
            if job is not None and default_after:self.jobs[job].selected_languages=default_after
        baseline=self.states['tesseract']
        identifier=self.submit('tesseract','custom',lambda event,progress:prepare(provider,event,system=import_system))
        if identifier is not None:self.custom_callbacks[identifier]=(confirmed,baseline)

    def install_families(self,keys):
        if self.window.demo or self.closing:return
        provider=self.catalog.provider('paddleocr')
        baseline=self.states['paddleocr']
        def ready(plan):
            if MessageBox.question(self.action_parent('paddleocr'),ToolUpdateTexts.tr("Install model families"),message_text(plan.explanation),MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)!=MessageBox.StandardButton.Yes:return
            self.submit('paddleocr','model_install',lambda event,progress:provider.execute(plan,event,progress))
        if provider.active_root() is None:
            self.request('paddleocr',preserve_languages=True,families=keys);return
        identifier=self.submit('paddleocr','custom',lambda event,progress:provider.prepare_families(keys,event))
        if identifier is not None:self.custom_callbacks[identifier]=(ready,baseline)

    def remove_language(self,key,code):
        if self.window.demo or self.closing:return
        def operation(event,progress):
            from ..tool_usage import updating
            from ..external_tools import stamp
            with updating('tesseract','ocrmypdf') if key=='tesseract' else updating('paddleocr'):
                if key=='tesseract':
                    from ..ocr.tool_models import remove_model
                    remove_model(code,event)
                else:
                    from ..ocr.paddle_runtime import remove_family
                    provider=self.catalog.provider(key)
                    remove_family(provider,code,event)
                # Never keep a green proof after changing its model inventory.
                info=self.catalog.provider(key).probe(event,updates=False)
                return replace(info,functional=False,**state_key('model_removed'),checked_at=stamp())
        self.submit(key,'model_remove',operation)

    def select_install_languages(self,key):
        from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QDialogButtonBox
        from .ocr_languages import OcrLanguages
        dialog=QDialog(self.action_parent(key));dialog.setWindowTitle(ToolUpdateTexts.tr("OCR languages before the first installation"))
        layout=QVBoxLayout(dialog)
        text=QLabel(ToolUpdateTexts.tr("German and English are preselected. Tesseract languages need their own language files; PaddleOCR uses the released shared model package. OCRmyPDF needs the chosen languages in Tesseract. Deselect unsupported languages before the installation."))
        text.setWordWrap(True);layout.addWidget(text)
        picker=OcrLanguages('deu+eng+'+self.window.config.ocr_languages,engine='tesseract' if key=='ocrmypdf' else key,states=self.states)
        picker.button.setChecked(True);layout.addWidget(picker)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return None
        return picker.text() or None

    def select_abbyy_task(self,name):
        if self.closing or self.window.demo or name==self.window.config.abbyy_task_name:return
        if name and not any(task.name==name and task.valid for task in self.abbyy_tasks):return
        config=replace(self.window.config,abbyy_task_name=name)
        try:self.window.settings_store.save(config)
        except OSError:
            MessageBox.information(self.action_parent('abbyy'),ToolUpdateTexts.tr("ABBYY task"),ToolUpdateTexts.tr("The task name could not be saved."));return
        self.window.config=config;self.window.service.config=config
        from shiboken6 import isValid
        dialog=getattr(self.window,'settings_dialog',None)
        if dialog is not None and isValid(dialog):dialog.config=replace(dialog.config,abbyy_task_name=name)
        self.changed.emit();self.check('abbyy')

    def prepare_abbyy(self):
        from shiboken6 import isValid
        dialog=getattr(self.window,'settings_dialog',None)
        if dialog is None or not isValid(dialog):
            self.window.edit_settings('components');dialog=getattr(self.window,'settings_dialog',None)
        if dialog is not None:dialog.tabs.setCurrentIndex(5)
        if dialog is not None:
            components=getattr(dialog,'components',None)
            if components is not None and 'abbyy' in components.keys:components.table.setCurrentCell(components.keys.index('abbyy'),0)

    def start_hotfolder(self):
        if self.window.demo or self.closing:return
        from ..ocr.abbyy import AbbyyProvider
        caps=AbbyyProvider(self.window.config).capabilities(threading.Event())
        if not caps.hot_folder:
            MessageBox.information(self.action_parent('abbyy'),ToolUpdateTexts.tr("Hot Folder"),ToolUpdateTexts.tr("No Hot Folder program file detected. Choose the path under document processing."));return
        from .. import external
        try:external.open_program(caps.hot_folder)
        except OSError:MessageBox.information(self.action_parent('abbyy'),ToolUpdateTexts.tr("Hot Folder"),ToolUpdateTexts.tr("Hot Folder could not be opened."))
