"""Deferred optional program setup, using the existing confirmed provider actions."""
from PySide6.QtCore import QObject,QTimer,Signal
from .message_dialog import MessageBox
from ..external_tools import NAMES
from ..tool_messages import message_text
from ..tool_states import has_status,status_text
from ..setup_extras import ORDER,tesseract_ready
SETUP_ORDER=(*ORDER,'ghostscript')


class SetupProgramTexts(QObject):
    pass



def _outcome(kind,info=None,*,version=False):
    """One summary line; `kind` is set_up, open or present. Texts are made in the GUI thread."""
    text=status_text(info)
    if version and info.version:text+=' · '+info.version
    message=message_text(info.message)
    if message:text+='. '+message
    if kind=='present':return SetupProgramTexts.tr("Already present: %1").replace('%1',info.version+' · '+status_text(info))
    return (SetupProgramTexts.tr("Set up: %1") if kind=='set_up' else SetupProgramTexts.tr("Open: %1")).replace('%1',text)


class SetupPrograms(QObject):
    changed=Signal()
    def __init__(self,window):
        super().__init__(window);self.window=window;self.selected=set()
        self.running=False;self.current=None;self.queue=[];self.outcomes={};self.uv_repeated=set()
        self.timer=QTimer(self);self.timer.setInterval(100);self.timer.timeout.connect(self.tick)

    def refresh(self):self.changed.emit()

    def start(self):
        if self.running or self.window.tool_updates.busy or self.window.closing:return
        self.outcomes={}
        selected=[key for key in SETUP_ORDER if key in self.selected]
        if 'ocrmypdf' in selected and 'tesseract' not in selected and not tesseract_ready(self.window.tool_updates.states['tesseract']):
            answer=MessageBox.question(self.window,SetupProgramTexts.tr("Tesseract required"),
                SetupProgramTexts.tr("OCRmyPDF needs Tesseract with German and English. Add Tesseract to the selection explicitly as well? Without approval, OCRmyPDF stays open."),
                MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)
            if answer==MessageBox.StandardButton.Yes:
                self.selected.add('tesseract');selected=[key for key in SETUP_ORDER if key in self.selected]
            else:
                selected.remove('ocrmypdf')
                self.outcomes['ocrmypdf']=SetupProgramTexts.tr("Open: Tesseract was not approved.")
        self.queue=selected;self.current=None;self.uv_repeated.clear();self.running=True
        self.refresh();self.timer.start();self.tick()

    def tick(self):
        if not self.running:return
        controller=self.window.tool_updates
        if self.window.closing:self.stop();return
        if self.current:
            key=self.current
            if any(context[0]==key for context in controller.contexts.values()):return
            info=controller.states[key]
            if key in {'ocrmypdf','paddleocr'} and has_status(info,'uv_ready','uv_present') and key not in self.uv_repeated:
                self.uv_repeated.add(key);controller.request(key);return
            self.outcomes[key]=_outcome('set_up' if info.functional else 'open',info,version=True)
            self.current=None
        while self.queue:
            key=self.queue.pop(0);info=controller.states[key]
            if key=='ocrmypdf' and not tesseract_ready(controller.states['tesseract']):
                self.outcomes[key]=SetupProgramTexts.tr("Open: Tesseract with German and English is not confirmed yet.");continue
            if info.installed and info.validated:
                self.outcomes[key]=_outcome('present',info);continue
            if info.action:
                self.current=key;controller.request(key);self.render_summary();return
            self.outcomes[key]=_outcome('open',info)
        self.running=False;self.timer.stop();self.render_summary();self.refresh()

    def render_summary(self):
        def line(name,text):return SetupProgramTexts.tr("%1: %2").replace('%1',name).replace('%2',text)
        lines=[line(NAMES[key],self.outcomes[key]) for key in SETUP_ORDER if key in self.outcomes]
        if self.running and self.current:lines.append(line(NAMES[self.current],SetupProgramTexts.tr("Operation running. Progress in the table.")))
        if not lines:lines=[SetupProgramTexts.tr("No programs selected. The core application stays usable.")]
        self.summary_text=(SetupProgramTexts.tr("Interim status") if self.running else SetupProgramTexts.tr("Final overview"))+'\n'+'\n'.join(lines)
        self.window.status.setText(self.summary_text)
        self.changed.emit()

    def stop(self):
        if self.current:
            self.window.tool_updates.cancel(self.current)
            self.outcomes[self.current]=SetupProgramTexts.tr("Open: further steps stopped. Please end or cancel a Windows setup already started there.")
        for key in self.queue:self.outcomes[key]=SetupProgramTexts.tr("Open: not started.")
        self.queue=[];self.current=None;self.running=False;self.timer.stop();self.render_summary();self.refresh()

