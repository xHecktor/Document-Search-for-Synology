"""One visible configuration form per selected program, preserving draft values."""
from .kit import Hint
from .kit import Button, TextField
from .kit import Form,ButtonRow

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QStackedWidget, QFileDialog, QSizePolicy
from .theme import set_margins,set_enabled,role
from .settings_structure import move_field
from ..errors import SearchError
from ..tool_messages import message_text
from ..tool_states import check_value


FIELDS=(
    ('libreoffice','office','Programmpfad',False),
    ('tesseract','tesseract_executable','Programmpfad',False),
    ('tesseract','ocr_tessdata','Modellordner',True),
    ('ocrmypdf','ocr_executable','Programmpfad',False),
    ('paddleocr','paddle_runtime','Laufzeitordner',True),
    ('ghostscript','ghostscript_executable','Programmpfad',False),
    ('abbyy','abbyy_executable','FineReader-Programmpfad',False),
    ('abbyy','abbyy_hotfolder_executable','Hot-Folder-Programmpfad',False),
)


from .kit import Choice, CheckBox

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
            display=TextField();display.setReadOnly(True);display.setAccessibleName(title+' anzeigen')
            yield
            display.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            yield
            display.setToolTip('Pfad markieren und mit Strg+C kopieren')
            yield
            self.views[field]=display
            yield
            choose=Button('Ordner ändern …' if folder else 'Pfad ändern …')
            yield
            choose.clicked.connect(lambda checked=False,f=field,k=key,d=folder:self.choose(f,k,d))
            yield
            automatic=Button('Automatisch')
            yield
            automatic.clicked.connect(lambda checked=False,f=field,k=key:self.automatic(f,k))
            yield
            for button in (choose,automatic):button.setAutoDefault(False)
            yield
            self.controls[field]=(choose,automatic)
            yield
            form.add_row(title,display,help_text=mode if mode is not None else '')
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
        value=(QFileDialog.getExistingDirectory(self.dialog,'Modell- oder Laufzeitordner auswählen',current)
               if folder else QFileDialog.getOpenFileName(self.dialog,'Programmpfad auswählen',current,
                    'Programme (*.exe *.com);;Alle Dateien (*)')[0])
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
            detected=(check_value(state,'model_folder') if field=='ocr_tessdata' else
                check_value(state,'runtime_folder') if field=='paddle_runtime' else
                check_value(state,'hot_folder_path') if field=='abbyy_hotfolder_executable' else
                check_value(state,'fine_reader_path',state.path) if field=='abbyy_executable' else state.path)
            self.views[field].setText(raw or detected or 'Noch nicht erkannt')
            if field in self.mode_labels:self.mode_labels[field].setText('Benutzerdefiniert' if raw else 'Automatisch')
            for button in self.controls[field]:
                set_enabled(button,key not in manager.active,'Eine Prüfung oder Einrichtung läuft.')
        self.draft_notes[key].setText(('Entwurf geprüft. Wird erst nach Speichern verwendet.' if state.functional or key=='abbyy' and state.validated else
            'Entwurf noch nicht einsatzbereit. '+message_text(state.message)) if changed and proven else
            'Ungespeicherter Pfad. Die Funktionsprüfung läuft oder ist noch offen.' if changed else
            'Automatisch erkannte Pfade bleiben automatisch, bis du einen eigenen Pfad wählst.')


def attach(dialog):
    table=getattr(dialog,'extra_components',None)
    if table is None:return
    # hidden-adapter: Rohpfade bilden das gemeinsame Entwurfsmodell; das sichtbare Formular zeigt nur das ausgewählte Programm.
    dialog.program_paths.setParent(dialog);dialog.program_paths.hide()
    dialog.program_settings=ProgramSettings(dialog,table)
    table.content_layout.insertWidget(3,dialog.program_settings)
