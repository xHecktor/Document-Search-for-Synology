"""One visible configuration form per selected program, preserving draft values."""
from .kit import Hint
from .kit import Button, TextField
from .kit import Form,ButtonRow

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QStackedWidget, QFileDialog, QSizePolicy
from .theme import set_margins,set_enabled
from ..errors import SearchError
from ..tool_messages import message_text
from ..tool_states import check_value


class ProgramSettingsTexts(QObject):
    pass


# Program, settings field, caption key and whether the field holds a folder.
FIELDS=(
    ('libreoffice','office','program_path',False),
    ('tesseract','tesseract_executable','program_path',False),
    ('tesseract','ocr_tessdata','model_folder',True),
    ('ocrmypdf','ocr_executable','program_path',False),
    ('paddleocr','paddle_runtime','runtime_folder',True),
    ('ghostscript','ghostscript_executable','program_path',False),
    ('abbyy','abbyy_executable','fine_reader_path',False),
    ('abbyy','abbyy_hotfolder_executable','hot_folder_path',False),
)


def field_title(key):
    titles={
        'program_path':lambda:ProgramSettingsTexts.tr("Program path"),
        'model_folder':lambda:ProgramSettingsTexts.tr("Model folder"),
        'runtime_folder':lambda:ProgramSettingsTexts.tr("Runtime folder"),
        'fine_reader_path':lambda:ProgramSettingsTexts.tr("FineReader program path"),
        'hot_folder_path':lambda:ProgramSettingsTexts.tr("Hot Folder program path"),
    }
    return titles[key]()



def detected_path(state,field):
    """Path that the last check of the program found for this field."""
    if field=='ocr_tessdata':return check_value(state,'model_folder')
    if field=='paddle_runtime':return check_value(state,'runtime_folder')
    if field=='abbyy_hotfolder_executable':return check_value(state,'hot_folder_path')
    if field=='abbyy_executable':return check_value(state,'fine_reader_path',state.path)
    return state.path


def draft_note(key,state,changed,proven):
    if not changed:return ProgramSettingsTexts.tr("Automatically detected paths stay automatic until you choose your own path.")
    if not proven:return ProgramSettingsTexts.tr("Unsaved path. The function check is running or still open.")
    if state.functional or key=='abbyy' and state.validated:return ProgramSettingsTexts.tr("Draft checked. Used only after saving.")
    #: %1 is the message of the failed check.
    return ProgramSettingsTexts.tr("Draft not ready yet. %1").replace('%1',message_text(state.message))


class ProgramSettings(QWidget):
    def __init__(self,dialog,components, *, deferred=False):
        super().__init__(components.content_layout.parentWidget())
        self._build_steps=self._build(dialog,components)
        if not deferred:
            for _ in self.build_steps():pass

    def build_steps(self):
        return self._build_steps

    def _build(self, dialog, components):
        self.dialog=dialog;self.components=components
        yield
        self.pages={};self.views={};self.controls={};self.draft_notes={};self.mode_labels={}
        yield
        layout=QVBoxLayout(self);set_margins(layout,'flat')
        yield
        self.stack=QStackedWidget();layout.addWidget(self.stack)
        yield
        for key in components.program_keys:
            if key == 'synology':continue
            yield
            page=QWidget();body=QVBoxLayout(page);set_margins(body,'flat')
            yield
            form=Form()
            yield
            body.addWidget(form)
            yield
            self.pages[key]=(page,form);self.stack.addWidget(page)
        yield
        for key,field,title,folder in FIELDS:
            raw=getattr(dialog,field);page,form=self.pages[key]
            yield
            mode=QLabel() if field=='ocr_tessdata' else None
            yield
            if mode is not None:self.mode_labels[field]=mode
            yield
            display=TextField();display.setReadOnly(True)
            #: Accessible name of a read-only path field; %1 is its caption, such as "Program path".
            display.setAccessibleName(ProgramSettingsTexts.tr("Show %1").replace('%1',field_title(title)))
            yield
            display.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            yield
            display.setToolTip(ProgramSettingsTexts.tr("Select the path and copy it with Ctrl+C"))
            yield
            self.views[field]=display
            yield
            choose=Button(ProgramSettingsTexts.tr("Change folder …") if folder else ProgramSettingsTexts.tr("Change path …"))
            yield
            choose.clicked.connect(lambda checked=False,f=field,k=key,d=folder:self.choose(f,k,d))
            yield
            automatic=Button(ProgramSettingsTexts.tr("Automatic"))
            yield
            automatic.clicked.connect(lambda checked=False,f=field,k=key:self.automatic(f,k))
            yield
            for button in (choose,automatic):button.setAutoDefault(False)
            yield
            self.controls[field]=(choose,automatic)
            yield
            form.add_row(field_title(title),display,help_text=mode if mode is not None else '')
            yield
            form.add_row('',ButtonRow([choose,automatic]))
            yield
            raw.textChanged.connect(lambda *args:self.dirty())
        yield
        for key,(page,form) in self.pages.items():
            note=Hint()
            yield
            page.layout().addWidget(note);self.draft_notes[key]=note
        yield
        abbyy=self.pages['abbyy'][0]
        yield
        components.content_layout.removeWidget(components.abbyy_tasks)
        yield
        abbyy.layout().addWidget(components.abbyy_tasks)
        yield
        components.table.itemSelectionChanged.connect(self.selected)
        yield
        dialog.program_path_changed.connect(self.refresh)
        yield
        self.selected()
        yield

    def dirty(self):
        if hasattr(self.dialog,'changed_notice'):
            self.dialog.update_dirty()

    def selected(self):
        key=self.components.current_key()
        self.setVisible(key in self.pages)
        if key in self.pages:self.stack.setCurrentWidget(self.pages[key][0]);self.refresh(key)

    def choose(self,field,key,folder):
        current=getattr(self.dialog,field).text() or self.views[field].text()
        #: File dialog filter; keep the patterns in parentheses and the ;; separator.
        filters=ProgramSettingsTexts.tr("Programs (*.exe *.com);;All files (*)")
        value=(QFileDialog.getExistingDirectory(self.dialog,ProgramSettingsTexts.tr("Choose model or runtime folder"),current)
               if folder else QFileDialog.getOpenFileName(self.dialog,ProgramSettingsTexts.tr("Choose program path"),current,filters)[0])
        if value:
            getattr(self.dialog,field).setText(value)
            self.dialog.check_program(key)

    def automatic(self,field,key):
        getattr(self.dialog,field).clear()
        self.dialog.check_program(key)

    def refresh(self,key):
        if key not in self.pages:return
        manager=self.components.window.tool_updates
        state=manager.states[key]
        draft=self.dialog.draft_program_states.get(key)
        try:
            config=self.dialog.processing_config()
        except SearchError:
            config=None
        proven=bool(draft and config is not None and manager.config_binding(key,draft[0])==manager.config_binding(key,config))
        if proven:state=draft[1]
        changed=False
        for tool,field,title,folder in FIELDS:
            if tool!=key:continue
            raw=getattr(self.dialog,field).text()
            preference='office_executable' if field=='office' else field
            changed|=raw!=getattr(self.dialog.config,preference)
            self.views[field].setText(raw or detected_path(state,field) or ProgramSettingsTexts.tr("Not detected yet"))
            if field in self.mode_labels:self.mode_labels[field].setText(ProgramSettingsTexts.tr("Custom") if raw else ProgramSettingsTexts.tr("Automatic"))
            for button in self.controls[field]:
                set_enabled(button,key not in manager.active,ProgramSettingsTexts.tr("A check or setup is running."))
        self.draft_notes[key].setText(draft_note(key,state,changed,proven))


def attach(dialog):
    table=getattr(dialog,'extra_components',None)
    if table is None:return
    # hidden-adapter: raw paths form the shared draft model; the visible form shows only the chosen program.
    dialog.program_paths.setParent(dialog);dialog.program_paths.hide()
    dialog.program_settings=ProgramSettings(dialog,table)
    table.content_layout.insertWidget(3,dialog.program_settings)
