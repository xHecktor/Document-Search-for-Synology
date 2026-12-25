"""One dismissible update banner; version suppression applies only on close."""
import html
import json
from PySide6.QtCore import QObject,Qt
from .kit import Banner,Button,CheckBox
from ..external_tools import NAMES,version
from ..tool_states import has_status


INFO='info'


class StartupUpdateTexts(QObject):
    pass



def update_text(available,app_version):
    """At most three programs by name; a new version of the app comes first."""
    tools=['<b>'+html.escape(NAMES[key]+' '+available[key])+'</b>' for key in NAMES if key in available]
    extra=len(tools)-3;tools=tools[:3]
    if extra>0:tools.append(StartupUpdateTexts.tr("and %n more",'',extra))
    text=StartupUpdateTexts.tr("Updates available: %1").replace('%1',', '.join(tools))
    if app_version:
        text=StartupUpdateTexts.tr("%1 is available.").replace('%1','<b>Document Search for Synology '+html.escape(app_version)+'</b>')
        if tools:text+=' '+StartupUpdateTexts.tr("Also: %1").replace('%1',', '.join(tools))
    return text


class StartupUpdates(QObject):
    def __init__(self,parent,settings,open_programs):
        super().__init__(parent);self.settings=settings;self.shown={};self.closed_versions={};self.signature=None
        action=Button(StartupUpdateTexts.tr("Show"));action.clicked.connect(open_programs)
        self.banner=Banner(INFO,'',parent,action=action,closable=True)
        self.banner.text.setTextFormat(Qt.TextFormat.RichText)
        self.banner.layout().setAlignment(self.banner.symbol,Qt.AlignmentFlag.AlignVCenter)
        self.never=CheckBox(StartupUpdateTexts.tr("Don't show again"));self.banner.layout().insertWidget(2,self.never)
        self.banner.closed.connect(self.closed);self.banner.hide()

    def closed(self):
        self.closed_versions=dict(self.shown)
        if self.never.isChecked():
            try:saved=json.loads(self.settings.value('updates/hidden-versions','{}'))
            except (ValueError,TypeError):saved={}
            if not isinstance(saved,dict):saved={}
            saved.update(self.shown);self.settings.setValue('updates/hidden-versions',json.dumps(saved));self.settings.sync()

    def present(self,states,app_version='',*,enabled=True,complete=True):
        if not enabled:self.banner.hide();return
        if not complete:return
        available={key:info.available for key,info in states.items() if has_status(info,'update_available') and info.available}
        if app_version:available={'synology':app_version,**available}
        if not available:self.banner.hide();return
        try:saved=json.loads(self.settings.value('updates/hidden-versions','{}'))
        except (ValueError,TypeError):saved={}
        if not isinstance(saved,dict):saved={}
        def newer_than(values):
            return any(key not in values or version(value)>version(values[key]) for key,value in available.items())
        if not newer_than(saved) or self.closed_versions and not newer_than(self.closed_versions):self.banner.hide();return
        signature=tuple(available.items())
        if signature==self.signature:return
        self.signature=signature;self.shown=available;self.never.setChecked(False)
        self.banner.set_text(INFO,update_text(available,app_version));self.banner.show()
