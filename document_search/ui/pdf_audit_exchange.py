"""External OCR lives inside audit step 3, using the same job lifecycle."""
from .kit import Hint
from .kit import Button, CheckBox, Choice, TextField
from PySide6.QtGui import QBrush
from .kit import Form
from .theme import Section, ButtonRow, LinkButton, StepCardHeader, StatusDot, role, relative_font
from .kit import ExampleBox, StepCard, TableWidget, ProgressBar, STATE_ROLE
from datetime import datetime
from pathlib import Path
import threading
from PySide6.QtCore import Qt,QThread,Signal,Slot,QStandardPaths,QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFileDialog, QTableWidget, QTableWidgetItem
from document_search.ui.message_dialog import MessageBox
from .theme import set_margins,set_enabled,state_label,STATE_ROLE,color
from .kit import PathLabel
from ..ocr.exchange import ExchangeStore
from ..errors import ConfigurationError,UserCancelled
from .. import diagnostics

LABELS={'waiting':('neutral','wartet im Eingang'), 'processing':('checking','in Bearbeitung'),
        'ready':('ready','fertig, geprüft'),'unchanged':('neutral','beim Programm'),
        'conflict':('warning','Problem'),'error':('error','Problem'),
        'found':('checking','wird geprüft'),'imported':('ready','abgelegt')}


def completion_summary(rows,automatic):
    total=len(rows);waiting=sum(row.status=='ready' for row in rows)
    finished=waiting+sum(row.status=='imported' for row in rows)
    if not finished:return f'0 von {total} fertig.'
    if waiting:return f'{finished} von {total} fertig, {waiting} warten auf „Ergebnisse ablegen“.'
    return f'{finished} von {total} fertig, '+('automatisch abgelegt.' if automatic else 'abgelegt.')


class ExchangeThread(QThread):
    completed=Signal(object);ended=Signal(str);progress=Signal(int,int,object)
    def __init__(self,path,operation,message,parent):
        super().__init__(parent);self.path=path;self.operation=operation;self.message=message;self.cancelled=threading.Event()
    def run(self):
        store=None
        try:
            store=ExchangeStore(self.path);value=self.operation(store,self.cancelled,self.progress.emit)
            self.completed.emit(value);self.ended.emit(self.message)
        except UserCancelled:self.ended.emit('Externer Auftrag abgebrochen. Originale und abgeschlossene Ausgaben bleiben erhalten.')
        except ConfigurationError as error:self.ended.emit(str(error))
        except Exception as error:
            diagnostics.failure('external_ocr',error);self.ended.emit('Externer Auftrag nicht abgeschlossen. Dateizugriff und Diagnoseprotokoll prüfen.')
        finally:
            if store is not None:store.close()
            self.operation=None


class ExchangePanel(QWidget):
    """Two folders and one combined queue; discovery/checking is automatic."""
    def __init__(self,dialog, *, deferred=False,parent=None):
        super().__init__(parent if parent is not None else dialog)
        self._build_steps=self._build(dialog)
        if not deferred:
            for _ in self.build_steps():pass

    def build_steps(self):
        return self._build_steps

    def _build(self, dialog):
        self.dialog=dialog;self.store_path=Path(dialog.cache_path).parent/'external-ocr.sqlite'
        yield
        self.rows=();self.jobs=();self.poll_worker=None;self.stopped=False;self.tasks={};self.exported_paths=set()
        yield
        from PySide6.QtCore import QTimer

        layout=QVBoxLayout(self);set_margins(layout,'flat')
        yield
        layout.addWidget(QLabel('Programm oder Aufgabe'),0,Qt.AlignmentFlag.AlignLeft)
        yield
        self.method=Choice();self.method.setMaximumWidth(420);self.method.setAccessibleName('Programm oder Aufgabe');layout.addWidget(self.method,0,Qt.AlignmentFlag.AlignLeft)
        yield
        updates=getattr(dialog.parentWidget(),'tool_updates',None)
        yield
        for task in getattr(updates,'abbyy_tasks',()):
            self.tasks[task.name]=task;self.method.addItem('ABBYY Hot Folder: '+task.name+(' (Standard)' if task.name==dialog.config.abbyy_task_name else ''),task.name)
        yield
        self.method.addItem('Anderes Programm','other')
        yield
        cards=QHBoxLayout();layout.addLayout(cards)
        yield
        self.handoff=StepCard(1,'Übergabe','PDFs ohne OCR an das Programm');self.program=StepCard(2,'Anderes Programm','erkennt den Text außerhalb der App');self.filing=StepCard(3,'Ablage','PDFs mit OCR an ihren Platz')
        yield
        for index,card in enumerate((self.handoff,self.program,self.filing)):
            if index:
                arrow=Hint('➔');font=arrow.font();font.setPixelSize(20);arrow.setFont(font);cards.addWidget(arrow,0,Qt.AlignmentFlag.AlignVCenter)
            yield
            cards.addWidget(card,1,Qt.AlignmentFlag.AlignTop);card.layout().setAlignment(Qt.AlignmentFlag.AlignTop);card.content.setAlignment(Qt.AlignmentFlag.AlignTop)
        yield
        self.folder=TextField(dialog.config.external_ocr_directory or str(Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation))/'SDS-Externe-OCR'))
        yield
        self.result_folder=TextField(dialog.config.external_ocr_result_directory);self.result_folder.setPlaceholderText('Wie Übergabeordner')
        yield
        self.structure=Choice();self.structure.addItem('Ordnerstruktur beibehalten','preserve');self.structure.addItem('Flach exportieren','flat');self.structure.setCurrentIndex(self.structure.findData(dialog.config.external_ocr_structure));self.structure.setMaximumWidth(420)
        yield
        self.folder_labels=[];self.folder_titles=[]
        yield
        self.recognition_heading=QLabel("So erkennt die App fertige PDFs");relative_font(self.recognition_heading,bold=True);self.program.content.addWidget(self.recognition_heading)
        yield
        for title,editor,section in [('Übergabeordner',self.folder,self.handoff),('Rückgabeordner',self.result_folder,self.program)]:
            caption=QLabel(title);caption.setWordWrap(True);self.folder_titles.append(caption);section.content.addWidget(caption);host=QWidget();row=QHBoxLayout(host);set_margins(row,'flat');row.addWidget(editor,1)
            yield
            choose=Button('Ordner wählen …');choose.clicked.connect(lambda checked=False,editor=editor,title=title:self.choose(editor,title));row.addWidget(choose)
            yield
            label=PathLabel();label.hide();dot=StatusDot('ready','');dot.hide();row.addWidget(dot);label.status_dot=dot;row.addWidget(label,1);section.content.addWidget(host);self.folder_labels.append((editor,choose,label))
        yield
        self.structure_label=QLabel('Ordnerstruktur');self.handoff.content.addWidget(self.structure_label);self.handoff.content.addWidget(self.structure)
        yield
        self.whole_file=QLabel('Externe Programme verarbeiten ganze Dateien; die Seitenwahl gilt hier nicht.');self.whole_file.setWordWrap(True);self.handoff.content.addWidget(self.whole_file)
        yield
        self.flat_note=QLabel('Aus der Aufgabe gelesen. Übergabe immer flach; Namensgleiche erhalten einen Zähler.');self.flat_note.setWordWrap(True);self.handoff.content.insertWidget(2,self.flat_note)
        yield
        self.handoff.content.addStretch(1)
        yield
        self.open_folder=Button('Übergabe öffnen');self.open_folder.clicked.connect(self.open_export);
        yield
        self.export_button=Button('In Übergabeordner kopieren (0 PDFs)');self.export_button.set_primary(True);self.export_button.setProperty('workflowPrimary',True);self.export_button.clicked.connect(self.export)
        yield
        actions=QHBoxLayout();actions._button_reason=True;actions.addWidget(self.open_folder);actions.addStretch(1);actions.addWidget(self.export_button);self.handoff.content.addLayout(actions)
        yield
        self.recognition=QWidget();recognition=QVBoxLayout(self.recognition);set_margins(recognition,'flat');
        yield
        self.patterns=TextField(dialog.config.external_ocr_patterns);recognition.addWidget(QLabel('Ergebnisnamen'));recognition.addWidget(self.patterns)
        yield
        self.recursive=CheckBox('Unterordner der Rückgabe mit durchsuchen');self.recursive.setChecked(dialog.config.external_ocr_recursive);recognition.addWidget(self.recursive)
        yield
        self.recognition_example=ExampleBox('Rechnung.pdf → Rechnung_OCR.pdf');recognition.addWidget(self.recognition_example)
        yield
        self.recognition_status=QLabel('Standard aus den Einstellungen');recognition.addWidget(self.recognition_status);reset=Button('Standard wiederherstellen');reset.clicked.connect(self.reset_recognition);recognition.addWidget(reset);self.program.content.addWidget(self.recognition)
        yield
        from .abbyy_task_form import AbbyyTaskForm
        self.task_summary=StatusDot();self.program.content.addWidget(self.task_summary)
        yield
        disclosure=QWidget();disclosure_layout=QVBoxLayout(disclosure);set_margins(disclosure_layout,'flat');self.task_disclosure=disclosure;self.task_form=AbbyyTaskForm();self.task_form.hide()
        yield
        self.task_link=LinkButton('Alle Angaben der Aufgabe');self.task_link.setProperty('navigation',True);font=self.task_link.font();font.setPixelSize(12);self.task_link.setFont(font);disclosure_layout.addWidget(self.task_link);disclosure_layout.addWidget(self.task_form)
        yield
        self.task_link.clicked.connect(self.toggle_task);self.program.content.addWidget(disclosure)
        yield
        self.program.content.addStretch(1)
        yield
        self.return_progress=StatusDot('neutral','0 von 0 zurück, App prüft jede Minute');relative_font(self.return_progress,bold=True);self.return_progress.setWordWrap(True);self.program.content.addWidget(self.return_progress)
        yield
        self.abbyy_progress = ProgressBar(text=True)
        self.program.content.addWidget(self.abbyy_progress)
        buttons = QHBoxLayout()
        self.check_now = Button('Jetzt prüfen')
        self.check_now.clicked.connect(self.poll)
        buttons.addWidget(self.check_now)
        returned=Button('Rückgabe öffnen');returned.clicked.connect(self.open_return)
        buttons.addWidget(returned)
        self.program.content.addLayout(buttons)
        yield
        from .ocr_placement import PlacementForm
        self.placement=PlacementForm(dialog.config,job=True,deferred=True)
        yield from self.placement.build_steps()
        self.filing.content.addWidget(self.placement)
        yield
        self.compression_warning=Hint(tone='warning');self.placement.forms['replace'].layout().addWidget(self.compression_warning);self.compression_warning.hide()
        yield
        self.destination=Choice(parent=self);self.destination.addItem('Neben dem Original',False);self.destination.addItem('Original ersetzen',True);self.destination.hide()
        yield
        self.auto_file=CheckBox('Fertige automatisch ablegen');self.auto_file.setChecked(True);auto_row=QHBoxLayout();auto_row.addWidget(self.auto_file)
        yield
        self.auto_reason=Hint('nie beim Ersetzen');auto_row.addWidget(self.auto_reason);auto_row.addStretch(1);self.filing.content.addLayout(auto_row)
        yield
        self.recycle_original=self.placement.backup;self.recycle_reason=QLabel();self.recycle_reason.hide()
        yield
        self.filing.content.addStretch(1)
        yield
        self.import_button=Button('Ergebnisse ablegen (0)');self.import_button.set_primary(True);self.import_button.setProperty('workflowPrimary',True);self.import_button.clicked.connect(self.import_results);self.filing.content.addWidget(ButtonRow(primary=self.import_button,reason=False))
        yield
        self.table=TableWidget(0,4,fill=3,key='ocr-exchange');self.table.setProperty('fillColumn',3);self.table.setShowGrid(False);self.table.setWordWrap(False);self.table.verticalHeader().setMinimumSectionSize(34);self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle);self.table.setHorizontalHeaderLabels(['Datei','1 Übergeben','2 Zustand','3 Ablage']);self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);layout.addWidget(self.table);self.table.hide()
        yield
        self.status=QLabel();self.status.setWordWrap(True);layout.addWidget(self.status)
        yield
        self.destination.currentIndexChanged.connect(self.destination_changed)
        yield
        self.placement.changed.connect(self.placement_changed);self.method.currentIndexChanged.connect(self.method_changed)
        yield
        for editor in (self.folder,self.result_folder,self.patterns):editor.textChanged.connect(self.recognition_changed)
        yield
        self.recursive.toggled.connect(self.recognition_changed)
        yield
        dialog.model.marks_changed.connect(self.refresh)
        yield
        self.auto_file.toggled.connect(self.auto_file_changed)
        yield
        self.poll_timer=QTimer(self);self.poll_timer.setInterval(60000);self.poll_timer.timeout.connect(self.poll)
        yield
        from ..ocr.abbyy_tasks import task_metadata_signature
        self.task_signature=None;self.task_watch=QTimer(self);self.task_watch.setInterval(10000);self.task_watch.timeout.connect(self.poll_task_changes)
        yield
        if updates is not None:updates.changed.connect(self.refresh_tasks)
        yield
        dialog.installEventFilter(self);self.completed_rows=[];self.reload_jobs();self.method.setCurrentIndex(max(0,self.method.findData(dialog.config.abbyy_task_name)));self.method_changed();self.placement_changed();self.refresh()
        if dialog.isVisible() and dialog.__dict__.get('_build_complete',True):self.start_polling()
        yield
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'table'):
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0,self,self.fit_table)
    def fit_cards(self):
        cards=(self.handoff,self.program,self.filing)
        needed=max(card.layout().heightForWidth(max(1,card.width())) if card.layout().hasHeightForWidth() else card.layout().sizeHint().height() for card in cards)
        for card in cards:
            if card.height()!=needed or card.maximumHeight()!=needed:card.setFixedHeight(needed)

    def fit_table(self):
        if not self.table.rowCount():return
        height=self.table.horizontalHeader().height()+sum(self.table.rowHeight(i) for i in range(min(8,self.table.rowCount())))+2*self.table.frameWidth()
        if self.table.horizontalScrollBar().isVisible():height+=self.table.horizontalScrollBar().height()
        self.table.setFixedHeight(height)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0,self.dialog,self.dialog.fit_steps)
    def toggle_task(self):
        expanded=self.task_form.isHidden();self.task_form.setVisible(expanded);self.task_link.setText('Angaben ausblenden' if expanded else 'Alle Angaben der Aufgabe')
        self.dialog.fit_steps()
    def poll_task_changes(self):
        if self.stopped or not self.dialog.isVisible() or getattr(self,'_task_polling',False):return
        from ..ocr.abbyy_tasks import task_metadata_signature
        from .deferred import submit
        self._task_polling=True;tasks=tuple(self.tasks.values())
        def ready(signature):
            self._task_polling=False
            if self.stopped or not self.dialog.isVisible():return
            if tasks!=tuple(self.tasks.values()):self.poll_task_changes();return
            if signature is None:return
            changed=self.task_signature is not None and signature!=self.task_signature
            self.task_signature=signature
            updates=getattr(self.dialog.parentWidget(),'tool_updates',None)
            if changed and updates is not None:updates.check('abbyy',updates=False)
        submit(self,'abbyy_task_metadata',lambda cancelled:task_metadata_signature(tasks),ready,lambda text:setattr(self,'_task_polling',False))
    def refresh_tasks(self):
        updates=getattr(self.dialog.parentWidget(),'tool_updates',None)
        if updates is None:return
        new={task.name:task for task in updates.abbyy_tasks}
        from ..ocr.abbyy_tasks import task_metadata_signature
        if new!=self.tasks:
            self.task_signature=None
            selected=self.method.currentData();self.tasks=new
            default=self.dialog.config.abbyy_task_name
            if default not in new:default=next((task.name for task in new.values() if task.ready),'')
            self.method.blockSignals(True);self.method.clear()
            for task in new.values():self.method.addItem('ABBYY Hot Folder: '+task.name+(' (Standard)' if task.name==default else ''),task.name)
            self.method.addItem('Anderes Programm','other');key=selected if selected=='other' or selected in new else default or 'other';self.method.setCurrentIndex(max(0,self.method.findData(key)));self.method.blockSignals(False);self.method_changed()
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0,self.dialog,self.dialog.fit_steps)
            self.poll_task_changes()
        else:self.refresh()

    def reset_recognition(self):
        self.result_folder.setText(self.dialog.config.external_ocr_result_directory);self.patterns.setText(self.dialog.config.external_ocr_patterns);self.recursive.setChecked(self.dialog.config.external_ocr_recursive)
    def recognition_changed(self,*args):
        changed=(self.result_folder.text()!=self.dialog.config.external_ocr_result_directory or self.patterns.text()!=self.dialog.config.external_ocr_patterns or self.recursive.isChecked()!=self.dialog.config.external_ocr_recursive)
        self.recognition_status.setText('Für diesen Auftrag geändert' if changed else 'Standard aus den Einstellungen')

    @Slot(int)
    def destination_changed(self, _index):
        placement = 'replace' if self.destination.currentData() else 'adjacent'
        self.placement.buttons[placement].setChecked(True)

    @Slot(bool)
    def auto_file_changed(self, _checked):
        self.show_rows(self.rows)

    def placement_changed(self):
        replacing=self.placement.values()['ocr_placement']=='replace';self.destination.blockSignals(True);self.destination.setCurrentIndex(1 if replacing else 0);self.destination.blockSignals(False)
        if replacing:self.auto_file.setChecked(False)
        self.auto_file.setEnabled(not replacing);self.auto_reason.setVisible(replacing);self.refresh()
    def open_return(self):
        from .. import external
        try:external.open_file(self.folders()[1])
        except (OSError,ConfigurationError):self.status.setText('Rückgabeordner konnte nicht geöffnet werden.')
    def eventFilter(self,watched,event):
        from PySide6.QtCore import QEvent,QTimer
        if event.type()==QEvent.Type.Show and self.dialog.__dict__.get('_build_complete',True):
            self.start_polling()
        if event.type() in (QEvent.Type.Hide,QEvent.Type.Close):self.stop_polling()
        return False
    def start_polling(self):
        if getattr(self.dialog.parentWidget(), 'testlauf_active', False):
            return
        self.stopped=False;self.poll_timer.start();self.task_watch.start()
        self.poll_task_changes()
        QTimer.singleShot(0,self,self.poll)

    def stop_polling(self):
        self.stopped=True;self.poll_timer.stop();self.task_watch.stop()
        if self.poll_worker:self.poll_worker.cancelled.set()
        return bool(self.poll_worker)
    def method_changed(self):
        task=self.tasks.get(self.method.currentData())
        self.task_disclosure.setVisible(task is not None);self.recognition.setVisible(task is None)
        if task:self.present_task(task)
        self.program.set_title('ABBYY FineReader' if task else 'Anderes Programm');self.flat_note.setVisible(task is not None);self.task_summary.setVisible(task is not None);self.recognition_heading.setVisible(task is None)
        self.folder_titles[0].setText('Übergabeordner (Eingang der ABBYY-Aufgabe)' if task else 'Übergabeordner');self.folder_titles[1].setText('Rückgabeordner (Ausgabe der ABBYY-Aufgabe)' if task else 'Rückgabeordner')
        self.structure.setVisible(task is None)
        if self.structure_label:self.structure_label.setVisible(task is None)
        for (editor,choose,label),value in zip(self.folder_labels,(task.incoming,task.outgoing) if task else ('','')):
            editor.setVisible(task is None);choose.setVisible(task is None);label.setVisible(task is not None);label.status_dot.setVisible(task is not None);label.setText(value)
        self.refresh()
    def present_task(self,task):
        from .abbyy_task_form import checked_usage
        info=getattr(getattr(self.dialog.parentWidget(),'tool_updates',None),'states',{}).get('abbyy')
        count=sum(row.state=='warning' for row in __import__('document_search.ocr.abbyy_tasks',fromlist=['task_details']).task_details(task))
        self.task_summary.set_state('ready' if task.ready else 'error',('Aufgabe ohne Fehler' if task.ready else 'Aufgabe mit Fehler')+' · '+str(count)+(' Hinweis' if count==1 else ' Hinweise'))
        self.compression_warning.setText('Die ABBYY-Aufgabe nutzt '+('MRC-Kompression' if task.mrc else 'verlustbehaftete JPEG-Kompression')+'; Bilder im Ergebnis können schwächer aussehen als im Original.')
        self.task_form.present(task,used=checked_usage(info),reserve=self.dialog.config.abbyy_page_reserve,replacing=bool(self.destination.currentData()),summary_error=info.message if info and info.status=='Fehler' else '')
    def choose(self,editor,title):
        value=QFileDialog.getExistingDirectory(self,title,editor.text())
        if value:editor.setText(value)
    def folders(self):
        task=self.tasks.get(self.method.currentData())
        return (task.incoming,task.outgoing) if task else (self.folder.text(),self.result_folder.text() or self.folder.text())
    def reload_jobs(self):
        store=ExchangeStore(self.store_path)
        try:self.jobs=store.jobs()
        finally:store.close()
    def refresh(self):
        busy=self.dialog.worker is not None or self.poll_worker is not None
        handed=bool(self.dialog.model.marked_results()) and all(str(row.path) in self.exported_paths for row in self.dialog.model.marked_results())
        set_enabled(self.export_button,bool(self.dialog.model.marked_results()) and not busy and not handed,'Bereits übergeben.' if handed else 'Zuerst PDFs markieren oder die laufende Erkennung abwarten.')
        task=self.tasks.get(self.method.currentData())
        self.compression_warning.setVisible(bool(task and task.lossy and self.destination.currentData()))
        if task:self.present_task(task)
        ready=[row for row in self.rows if row.status=='ready']
        set_enabled(self.import_button,bool(ready) and not busy and not self.placement.error.text(),'Wartet auf ein geprüftes Ergebnis. Die App erkennt neue PDFs automatisch.')
        self.export_button.setText(('An ABBYY übergeben' if task else 'In Übergabeordner kopieren')+('' if handed else f' ({len(self.dialog.model.marked_results())} PDFs)'))
        # Runde S-a1 (3): Haken als Symbol des Baukastens statt „✓“ (keine Ersatzschrift unter Windows).
        from .kit import icons
        from PySide6.QtGui import QIcon
        self.export_button.setIcon(icons.icon('check',self.export_button) if handed else QIcon())
        self.import_button.setText(f'Ergebnisse ablegen ({len(ready)})')
        returned=len(ready)+len(self.completed_rows);total=max(len(self.rows)+len(self.completed_rows),sum(job.get('count',0) for job in self.jobs));self.return_progress.set_state('ready' if total and returned==total else 'warning' if returned else 'neutral',f'{returned} von {total} zurück, App prüft jede Minute')
        self.abbyy_progress.setRange(0, max(total, 1))
        self.abbyy_progress.setValue(returned)
        self.abbyy_progress.setFormat(f'{returned} von {total} zurück')
        set_enabled(self.check_now, not busy, 'Eine Prüfung läuft bereits.')
        marked=self.dialog.model.marked_results()
        source=Path(marked[0].path) if marked else Path('Rechnung.pdf')
        if self.placement.source!=source:self.placement.set_source(source,tuple(self.dialog.roots.item(i).text() for i in range(self.dialog.roots.count())))
        self.recognition_example.set_text(str(source)+' → '+str(source.with_name(source.stem+'_OCR.pdf')))
        replacing=bool(self.destination.currentData())
        if replacing:
            from .replacement_policy import show_backup_description
            show_backup_description(self.recycle_original, (row.source for row in ready), self.dialog.backup_availability)
        self.recycle_reason.hide()
    def start(self,operation,message,completed,*,show_results=False):
        dialog=self.dialog
        if dialog.worker or self.poll_worker:return
        task=ExchangeThread(self.store_path,operation,message,dialog);dialog.worker=task
        task.completed.connect(completed);task.ended.connect(dialog.status.setText);task.progress.connect(dialog.receive_ocr)
        task.finished.connect(dialog.on_worker_finished);task.finished.connect(self.refresh)
        if show_results:
            dialog.run_results.begin()
            task.finished.connect(dialog.run_results.finish)
        from PySide6.QtCore import QTimer
        task.finished.connect(lambda:QTimer.singleShot(0,self,self.poll))
        dialog.progress.show();dialog.progress.setRange(0,0);dialog.cancel.show();set_enabled(dialog.cancel,True)
        for control in (dialog.start,dialog.add,dialog.remove,dialog.smb,dialog.csv,dialog.ocr_controls):set_enabled(control,False,'Ein externer Auftrag läuft.')
        self.refresh();dialog.status.setText('Externer Auftrag läuft …');task.start()
    def write_scope(self):
        from ..drive.account_writes import write_checker

        runtime = getattr(self.dialog.parentWidget(), '_runtime', None)
        if runtime is None:
            return '', None
        account = runtime.config.account_id
        return account, write_checker(runtime, account, accounts=(item.id for item in runtime.config.accounts))

    def export(self):
        dialog=self.dialog;rows=tuple(row for row in dialog.model.marked_results() if str(row.path) not in self.exported_paths)
        if not rows:return
        directory,results=self.folders();task=self.tasks.get(self.method.currentData())
        structure='flat' if task else self.structure.currentData()
        if task:
            from ..ocr.engine import OcrResult
            skipped = tuple(row for row in rows if row.unreadable or row.mismatch)
            for count, row in enumerate(skipped, 1):
                dialog.receive_ocr(count, len(rows), OcrResult(
                    row.path, status='skipped', message='Übersprungen: Text nicht lesbar, Tesseract wählen'))
            rows = tuple(row for row in rows if not (row.unreadable or row.mismatch))
            if not rows:
                return
        roots=tuple(dialog.roots.item(i).text() for i in range(dialog.roots.count()));smb=dialog.smb.isChecked()
        account, check_write = self.write_scope()
        origins = dict(dialog.audit_state.source_accounts)
        def operation(store,event,progress):
            usage=stamp=None
            if task:
                from ..ocr.abbyy_tasks import read_task
                current=read_task(task.file)
                if not current.ready or current.digest!=task.digest:raise ConfigurationError('Die gewählte Hot-Folder-Aufgabe wurde geändert. Unter Programme und Updates erneut auswählen.')
                from ..ocr.abbyy_usage import Usage
                usage=Usage(self.store_path.parent);stamp=usage.reserve(sum(row.pages for row in rows),dialog.config.abbyy_page_reserve,event)
            try:return store.export(rows,directory,event,structure=structure,roots=roots,allow_smb=smb,result_directory=results,patterns=self.patterns.text(),recursive=self.recursive.isChecked(),abbyy=bool(task),
                                    account_id=account, origins=origins, check_write=check_write)
            except BaseException:
                if usage:usage.settle(stamp,0)
                raise
        def done(job):
            self.exported_paths.update(str(row.path) for row in rows);self.auto_file.setChecked(not bool(self.destination.currentData()));self.reload_jobs();self.status.setText(f"{job['count']} PDFs exportiert. Ergebnisse werden automatisch erkannt.")
        self.start(operation,'Export abgeschlossen. Ergebnisse werden automatisch erkannt.',done)
    def poll(self):
        if self.stopped or not self.dialog.isVisible() or self.dialog.worker or self.poll_worker:return
        self.reload_jobs()
        if not self.jobs:self.show_rows(());return
        abbyy_folders = {Path(task.incoming) for task in self.tasks.values() if task.incoming}
        task=ExchangeThread(self.store_path,lambda store,event,progress:store.inspect_all(event, abbyy_folders=abbyy_folders),'',self)
        self.poll_worker=task;task.completed.connect(self.show_rows)
        task.ended.connect(lambda text:self.status.setText(text) if text else None)
        task.finished.connect(self.poll_finished);self.refresh();task.start()
    def poll_finished(self):
        task=self.poll_worker;self.poll_worker=None
        if task:
            from .workers import retire_thread
            retire_thread(task)
        self.refresh()
        if self.auto_file.isChecked() and not self.destination.currentData() and any(row.status=='ready' for row in self.rows) and not self.dialog.closing:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0,self,self.import_results)
        if self.dialog.closing:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0,self.dialog,self.dialog.close)
    def show_rows(self,rows):
        completed={(row.job,row.source):row for row in self.completed_rows}
        completed.update({(row.job,row.source):row for row in rows if row.status=='imported'})
        self.completed_rows=list(completed.values());self.rows=tuple(row for row in rows if row.status!='imported');all_rows=(*self.completed_rows,*self.rows);self.table.setRowCount(len(all_rows));self.table.setVisible(bool(all_rows));self.table.setMaximumHeight(self.table.horizontalHeader().height()+max(1,min(8,len(all_rows)))*max(34,self.table.fontMetrics().lineSpacing()+16)+8)
        for index,row in enumerate(all_rows):
            level,label=LABELS[row.status]
            if row.status == 'unchanged' and self.method.currentData() != 'other':
                label = 'wartet im Eingang'
            if self.method.currentData() != 'other' or getattr(row, 'abbyy', False):
                label = {'ready': 'zurück', 'imported': 'zurück', 'error': 'Fehler',
                         'conflict': 'Fehler'}.get(row.status, label)
            try:date=datetime.fromisoformat(row.exported_at).astimezone().strftime('%d.%m. %H:%M')
            except ValueError:date='–'
            filing=row.result or row.message if row.status=='imported' else 'wartet auf „Ergebnisse ablegen“' if row.status=='ready' else row.message if row.status in {'error','conflict'} else ''
            for column,value in enumerate((row.name,date,label,filing)):
                item=QTableWidgetItem(value);item.setToolTip(row.source+'\n'+row.message);self.table.setItem(index,column,item)
                if column==2:item.setData(STATE_ROLE,'ready' if row.status=='ready' else 'warning')
                if column==2:item.setData(STATE_ROLE,level)
        from .theme import interactive_table
        interactive_table(self.table,fill=3,key='external-ocr-open-files')
        for column,width in ((0,300),(1,140),(2,160)):self.table.setColumnWidth(column,width)
        self.table.resizeRowsToContents()
        self.table.setFixedHeight(self.table.horizontalHeader().height()+sum(self.table.rowHeight(i) for i in range(min(8,len(all_rows))))+2*self.table.frameWidth())
        self.status.setText(completion_summary(all_rows,self.auto_file.isChecked()));self.refresh()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0,self,self.fit_table)
    def import_results(self):
        ready=[row for row in self.rows if row.status=='ready']
        if not ready or self.placement.error.text():return
        replace_source=bool(self.destination.currentData());recycle=True;permissions={}
        from .ocr_decision import ocr_decision, permissions_for, protected_file
        protected = tuple(row.original for row in ready if row.original and protected_file(row.original))
        if protected or replace_source:
            text = (f'{len(ready)} Originale ersetzen? Die Originale bleiben im Papierkorb '
                    'oder als .bak-Sicherung neben der Datei erhalten.') if replace_source else ''
            decision = ocr_decision(self, protected=protected, confirmation=text, accept='Ergebnisse ablegen',
                                    attachment_files=sum(bool(row.original and row.original.attachments) for row in ready),
                                    replacing=replace_source)
            accepted = decision.exec() == decision.DialogCode.Accepted
            values = decision.values()
            decision.deleteLater()
            if not accepted:
                return
            for source in protected:
                options = permissions_for(source, values)
                permissions[source.path] = {key: value for key, value in options.items()
                                            if key.startswith('allow_') or key == 'skip_reason'}
            if replace_source:
                for row in ready:
                    if row.original and row.original.attachments:
                        permissions.setdefault(row.source, {})['allow_attachment_replace'] = bool(values.get('allow_attachment_replace'))
            values.clear()
        identifiers=tuple(dict.fromkeys(row.job for row in ready))
        _account, check_write = self.write_scope()
        placement = self.placement.config()
        def operation(store,event,progress):
            results=[]
            for identifier in identifiers:
                def received(result):results.append(result);progress(len(results),len(ready),result)
                store.import_results(identifier,event,replace_source=replace_source,recycle_original=recycle,permissions=permissions,placement=placement,on_result=received,check_write=check_write)
            return results
        def done(results):
            from dataclasses import replace
            for result in results:
                if result.status in {'created','replaced'}:
                    row=next((row for row in ready if row.source==result.source),None)
                    if row:self.completed_rows.append(replace(row,status='imported',message=result.output,result=result.output))
            self.show_rows(());self.reload_jobs()
        self.start(operation,'Externe OCR übernommen. Austauschdateien wurden entfernt.',done,show_results=True)
    def open_export(self):
        from .. import external
        try:external.open_file(self.folders()[0])
        except (OSError,ConfigurationError):self.status.setText('Exportordner konnte nicht geöffnet werden.')
