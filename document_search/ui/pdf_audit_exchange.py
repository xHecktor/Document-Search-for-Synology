"""External OCR lives inside audit step 3, using the same job lifecycle."""
from ..formatting import datetime_text, number
from .kit import Hint
from .kit import Button, CheckBox, Choice, TextField
from .theme import ButtonRow, StatusDot, relative_font
from .kit import Link as LinkButton, ExampleBox, StepCard, TableWidget, ProgressBar, ActionDelegate
from datetime import datetime
from pathlib import Path
import threading
from PySide6.QtCore import QObject,Qt,QThread,Signal,Slot,QStandardPaths,QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFileDialog, QTableWidget, QTableWidgetItem
from .theme import set_margins,set_enabled,STATE_ROLE
from .kit import PathLabel
from ..ocr.exchange import ExchangeStore,open_jobs
from ..errors import ConfigurationError,UserCancelled
from .. import diagnostics
from ..tool_messages import message_text as tool_message_text
from ..tool_states import has_status
from ..pdf_audit.keys import AuditConfigurationError
from .pdf_audit_messages import AuditMessage, message_text, worker_error

# Column of the button "Cancel", and how long a copy may lie in the inbox before the app asks to look at ABBYY
# (a task looks every minute).
CANCEL_COLUMN=4
OVERDUE_MINUTES=3

class ExchangeTexts(QObject):
    pass


def exchange_labels():
    """Level and displayed state of each exchange row status."""
    return {'waiting':('neutral',ExchangeTexts.tr("waiting in the inbox")), 'processing':('checking',ExchangeTexts.tr("in progress")),
            'ready':('ready',ExchangeTexts.tr("done, checked")),'unchanged':('neutral',ExchangeTexts.tr("at the program")),
            'conflict':('warning',ExchangeTexts.tr("Problem")),'error':('error',ExchangeTexts.tr("Problem")),
            'found':('checking',ExchangeTexts.tr("being checked")),'imported':('ready',ExchangeTexts.tr("filed"))}


def completion_summary(rows,automatic):
    total=len(rows);waiting=sum(row.status=='ready' for row in rows)
    finished=waiting+sum(row.status=='imported' for row in rows)
    if not finished:return ExchangeTexts.tr("0 of %1 done.").replace('%1',str(total))
    if waiting:
        #: %1 finished files, %2 all files; the count is the files waiting to be filed.
        text=ExchangeTexts.tr("%1 of %2 done, %Ln waiting for “File results”.","",waiting)
    elif automatic:text=ExchangeTexts.tr("%1 of %2 done, filed automatically.")
    else:text=ExchangeTexts.tr("%1 of %2 done, filed.")
    return text.replace('%2',number(total)).replace('%1',number(finished))



def task_caption(name,default):
    return (ExchangeTexts.tr("ABBYY Hot Folder: %1 (default)") if default
            else ExchangeTexts.tr("ABBYY Hot Folder: %1")).replace('%1',name)


# Keys of the method, structure and row states, and a product name: not display texts.
OTHER = 'other'
PRESERVE, FLAT = 'preserve', 'flat'
READY, NEUTRAL, IMPORTED = 'ready', 'neutral', 'imported'
ABBYY_PROGRAM = 'ABBYY FineReader'

# Folder on disk, not a display text: the same name in every language, so an existing
# exchange folder is found again after switching the language.
DEFAULT_FOLDER = 'SDS-Externe-OCR'


def example_source():
    #: Invented file name for the example of result names.
    return Path(ExchangeTexts.tr("Invoice.pdf"))


def recognition_example(source):
    #: %1 handed-off file, %2 the file the program returns.
    return ExchangeTexts.tr("%1 → %2").replace('%2',str(source.with_name(source.stem+'_OCR.pdf'))).replace('%1',str(source))


class ExchangeThread(QThread):
    """``message`` is the text for success, made in the GUI thread; errors end with an AuditMessage."""
    completed=Signal(object);ended=Signal(object);progress=Signal(int,int,object)
    def __init__(self,path,operation,message,parent):
        super().__init__(parent);self.path=path;self.operation=operation;self.message=message;self.cancelled=threading.Event()
    def run(self):
        store=None
        try:
            store=ExchangeStore(self.path);value=self.operation(store,self.cancelled,self.progress.emit)
            self.completed.emit(value);self.ended.emit(self.message)
        except UserCancelled:self.ended.emit(AuditMessage('exchange_cancelled'))
        except ConfigurationError as error:self.ended.emit(worker_error(error))
        except Exception as error:
            diagnostics.failure('external_ocr',error);self.ended.emit(AuditMessage('exchange_failed'))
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
        self.rows=();self.jobs=();self.jobs_request=0;self.rows_shown=0;self.reading=False;self.poll_worker=None;self.stopped=False;self.tasks={};self.exported_paths=set();self.program_running=None;self.program_seen=None;self.pending_withdrawal=None
        yield
        from PySide6.QtCore import QTimer

        layout=QVBoxLayout(self);set_margins(layout,'flat')
        yield
        layout.addWidget(QLabel(ExchangeTexts.tr("Program or task")),0,Qt.AlignmentFlag.AlignLeft)
        yield
        self.method=Choice();self.method.setMaximumWidth(420);self.method.setAccessibleName(ExchangeTexts.tr("Program or task"));layout.addWidget(self.method,0,Qt.AlignmentFlag.AlignLeft)
        yield
        updates=getattr(dialog.parentWidget(),'tool_updates',None)
        yield
        for task in getattr(updates,'abbyy_tasks',()):
            self.tasks[task.name]=task;self.method.addItem(task_caption(task.name,task.name==dialog.config.abbyy_task_name),task.name)
        yield
        self.method.addItem(ExchangeTexts.tr("Other program"),OTHER)
        yield
        cards=QHBoxLayout();layout.addLayout(cards)
        yield
        self.handoff=StepCard(1,ExchangeTexts.tr("Handoff"),ExchangeTexts.tr("PDFs without OCR to the program"));self.program=StepCard(2,ExchangeTexts.tr("Other program"),ExchangeTexts.tr("recognizes the text outside the app"));self.filing=StepCard(3,ExchangeTexts.tr("Filing"),ExchangeTexts.tr("PDFs with OCR to their place"))
        yield
        from .font_steps import LateSigns,read_font_families
        for _ in read_font_families():
            yield
            if getattr(dialog,'_hurried',False):break  # the window is opened now, the arrows follow
        signs=LateSigns(self)
        for index,card in enumerate((self.handoff,self.program,self.filing)):
            if index:
                arrow=Hint('');font=arrow.font();font.setPixelSize(20);arrow.setFont(font);signs.add(arrow,'➔');cards.addWidget(arrow,0,Qt.AlignmentFlag.AlignVCenter)
            yield
            cards.addWidget(card,1,Qt.AlignmentFlag.AlignTop);card.layout().setAlignment(Qt.AlignmentFlag.AlignTop);card.content.setAlignment(Qt.AlignmentFlag.AlignTop)
        yield
        self.folder=TextField(dialog.config.external_ocr_directory or str(Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation))/DEFAULT_FOLDER))
        yield
        self.result_folder=TextField(dialog.config.external_ocr_result_directory);self.result_folder.setPlaceholderText(ExchangeTexts.tr("Like the handoff folder"))
        yield
        self.structure=Choice();self.structure.addItem(ExchangeTexts.tr("Keep folder structure"),PRESERVE);self.structure.addItem(ExchangeTexts.tr("Export flat"),FLAT);self.structure.setCurrentIndex(self.structure.findData(dialog.config.external_ocr_structure));self.structure.setMaximumWidth(420)
        yield
        self.folder_labels=[];self.folder_titles=[]
        yield
        self.recognition_heading=QLabel(ExchangeTexts.tr("How the app recognizes finished PDFs"));relative_font(self.recognition_heading,bold=True);self.program.content.addWidget(self.recognition_heading)
        yield
        for title,editor,section in [(ExchangeTexts.tr("Handoff folder"),self.folder,self.handoff),(ExchangeTexts.tr("Return folder"),self.result_folder,self.program)]:
            caption=QLabel(title);caption.setWordWrap(True);self.folder_titles.append(caption);section.content.addWidget(caption);host=QWidget();row=QHBoxLayout(host);set_margins(row,'flat');row.addWidget(editor,1)
            yield
            choose=Button(ExchangeTexts.tr("Choose folder …"));choose.clicked.connect(lambda checked=False,editor=editor,title=title:self.choose(editor,title));row.addWidget(choose)
            yield
            label=PathLabel();label.hide();dot=StatusDot(READY,'');dot.hide();row.addWidget(dot);label.status_dot=dot;row.addWidget(label,1);section.content.addWidget(host);self.folder_labels.append((editor,choose,label))
        yield
        self.structure_label=QLabel(ExchangeTexts.tr("Folder structure"));self.handoff.content.addWidget(self.structure_label);self.handoff.content.addWidget(self.structure)
        yield
        self.whole_file=QLabel(ExchangeTexts.tr("External programs process whole files; the page selection does not apply here."));self.whole_file.setWordWrap(True);self.handoff.content.addWidget(self.whole_file)
        yield
        self.flat_note=QLabel(ExchangeTexts.tr("Read from the task. Handoff is always flat; files with the same name get a counter."));self.flat_note.setWordWrap(True);self.handoff.content.insertWidget(2,self.flat_note)
        yield
        self.handoff.content.addStretch(1)
        yield
        self.open_folder=Button(ExchangeTexts.tr("Open handoff"));self.open_folder.clicked.connect(self.open_export);
        yield
        self.export_button=Button(ExchangeTexts.tr("Copy to handoff folder (0 PDFs)"));self.export_button.set_primary(True);self.export_button.setProperty('workflowPrimary',True);self.export_button.clicked.connect(self.export)
        yield
        actions=QHBoxLayout();actions._button_reason=True;actions.addWidget(self.open_folder);actions.addStretch(1);actions.addWidget(self.export_button);self.handoff.content.addLayout(actions)
        yield
        self.recognition=QWidget();recognition=QVBoxLayout(self.recognition);set_margins(recognition,'flat');
        yield
        self.patterns=TextField(dialog.config.external_ocr_patterns);recognition.addWidget(QLabel(ExchangeTexts.tr("Result names")));recognition.addWidget(self.patterns)
        yield
        self.recursive=CheckBox(ExchangeTexts.tr("Also search subfolders of the return folder"));self.recursive.setChecked(dialog.config.external_ocr_recursive);recognition.addWidget(self.recursive)
        yield
        self.recognition_example=ExampleBox(recognition_example(example_source()),prefix=ExchangeTexts.tr("Example:"));recognition.addWidget(self.recognition_example)
        yield
        self.recognition_status=QLabel(ExchangeTexts.tr("Default from the settings"));recognition.addWidget(self.recognition_status);reset=Button(ExchangeTexts.tr("Restore default"));reset.clicked.connect(self.reset_recognition);recognition.addWidget(reset);self.program.content.addWidget(self.recognition)
        yield
        from .abbyy_task_form import AbbyyTaskForm
        self.task_summary=StatusDot();self.program.content.addWidget(self.task_summary)
        yield
        disclosure=QWidget();disclosure_layout=QVBoxLayout(disclosure);set_margins(disclosure_layout,'flat');self.task_disclosure=disclosure;self.task_form=AbbyyTaskForm();self.task_form.hide()
        yield
        self.task_link=LinkButton(ExchangeTexts.tr("All details of the task"));self.task_link.setProperty('navigation',True);font=self.task_link.font();font.setPixelSize(12);self.task_link.setFont(font);disclosure_layout.addWidget(self.task_link);disclosure_layout.addWidget(self.task_form)
        yield
        self.task_link.clicked.connect(self.toggle_task);self.program.content.addWidget(disclosure)
        yield
        self.watch_state=StatusDot(NEUTRAL,'');self.watch_state.setWordWrap(True);self.watch_state.hide();self.program.content.addWidget(self.watch_state)
        self.start_program=Button(ExchangeTexts.tr("Open ABBYY Hot Folder"));self.start_program.clicked.connect(self.open_program);self.start_program.hide()
        self.program.content.addWidget(self.start_program,0,Qt.AlignmentFlag.AlignLeft)
        yield
        self.program.content.addStretch(1)
        yield
        self.return_progress=StatusDot(NEUTRAL,ExchangeTexts.tr("0 of 0 returned, the app checks every minute"));relative_font(self.return_progress,bold=True);self.return_progress.setWordWrap(True);self.program.content.addWidget(self.return_progress)
        yield
        self.abbyy_progress = ProgressBar(text=True)
        self.program.content.addWidget(self.abbyy_progress)
        buttons = QHBoxLayout()
        self.check_now = Button(ExchangeTexts.tr("Check now"))
        self.check_now.clicked.connect(self.poll)
        buttons.addWidget(self.check_now)
        returned=Button(ExchangeTexts.tr("Open return"));returned.clicked.connect(self.open_return)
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
        self.destination=Choice(parent=self);self.destination.addItem(ExchangeTexts.tr("Next to the original"),False);self.destination.addItem(ExchangeTexts.tr("Replace original"),True);self.destination.hide()
        yield
        self.auto_file=CheckBox(ExchangeTexts.tr("File finished results automatically"));self.auto_file.setChecked(True);auto_row=QHBoxLayout();auto_row.addWidget(self.auto_file)
        yield
        self.auto_reason=Hint(ExchangeTexts.tr("never when replacing"));auto_row.addWidget(self.auto_reason);auto_row.addStretch(1);self.filing.content.addLayout(auto_row)
        yield
        self.recycle_original=self.placement.backup;self.recycle_reason=QLabel();self.recycle_reason.hide()
        yield
        self.filing.content.addStretch(1)
        yield
        self.import_button=Button(ExchangeTexts.tr("File results (0)"));self.import_button.set_primary(True);self.import_button.setProperty('workflowPrimary',True);self.import_button.clicked.connect(self.import_results);self.filing.content.addWidget(ButtonRow(primary=self.import_button,reason=False))
        yield
        self.table=TableWidget(0,5,fill=3,key='ocr-exchange');self.table.setProperty('fillColumn',3);self.table.setShowGrid(False);self.table.setWordWrap(False);self.table.verticalHeader().setMinimumSectionSize(34);self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle);self.table.setHorizontalHeaderLabels([ExchangeTexts.tr("File"),ExchangeTexts.tr("1 Handed off"),ExchangeTexts.tr("2 State"),ExchangeTexts.tr("3 Filing"),'']);self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);layout.addWidget(self.table);self.table.hide()
        self.cancel_action=ActionDelegate(self.table,self.cancel_label);self.cancel_action.triggered.connect(lambda index:self.withdraw(index.row()));self.table.setItemDelegateForColumn(CANCEL_COLUMN,self.cancel_action)
        self.table.column_layout().fixed[CANCEL_COLUMN]=ActionDelegate.width_for(self.table,ExchangeTexts.tr("Cancel"))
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
        QTimer.singleShot(0,self.dialog,self.dialog.fit_visible_steps)
    def toggle_task(self):
        expanded=self.task_form.isHidden();self.task_form.setVisible(expanded);self.task_link.setText(ExchangeTexts.tr("Hide details") if expanded else ExchangeTexts.tr("All details of the task"))
        self.dialog.fit_steps()
    def poll_task_changes(self):
        if self.program_running is False:self.check_program()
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
        if new!=self.tasks:
            self.task_signature=None
            selected=self.method.currentData();self.tasks=new
            default=self.dialog.config.abbyy_task_name
            if default not in new:default=next((task.name for task in new.values() if task.ready),'')
            self.method.blockSignals(True);self.method.clear()
            for task in new.values():self.method.addItem(task_caption(task.name,task.name==default),task.name)
            self.method.addItem(ExchangeTexts.tr("Other program"),OTHER);key=selected if selected=='other' or selected in new else default or 'other';self.method.setCurrentIndex(max(0,self.method.findData(key)));self.method.blockSignals(False);self.method_changed()
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0,self.dialog,self.dialog.fit_visible_steps)
            self.poll_task_changes()
        else:self.refresh()

    def reset_recognition(self):
        self.result_folder.setText(self.dialog.config.external_ocr_result_directory);self.patterns.setText(self.dialog.config.external_ocr_patterns);self.recursive.setChecked(self.dialog.config.external_ocr_recursive)
    def recognition_changed(self,*args):
        changed=(self.result_folder.text()!=self.dialog.config.external_ocr_result_directory or self.patterns.text()!=self.dialog.config.external_ocr_patterns or self.recursive.isChecked()!=self.dialog.config.external_ocr_recursive)
        self.recognition_status.setText(ExchangeTexts.tr("Changed for this job") if changed else ExchangeTexts.tr("Default from the settings"))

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
    def open_return(self):self.open_place(self.folders()[1],ExchangeTexts.tr("The return folder could not be opened."))

    def open_place(self,path,problem):
        """On a worker: looking for an Explorer window of this folder takes up to a second."""
        from .. import external
        from .deferred import submit
        submit(self,'open_folder',lambda cancelled:external.open_file(path),lambda _:None,lambda _:self.status.setText(problem))

    def table_rows(self):return (*self.completed_rows,*self.rows)

    def cancel_label(self,index):
        rows=self.table_rows()
        if index.row()>=len(rows) or rows[index.row()].status=='imported' or not rows[index.row()].job:return ''
        return ExchangeTexts.tr("Cancel"),'plain' if self.dialog.worker is not None else 'action'

    def withdraw(self,index):
        rows=self.table_rows()
        if index>=len(rows) or self.dialog.worker is not None:return
        if self.poll_worker is not None:
            # The running check ends first; its rows may still name this order.
            self.pending_withdrawal=rows[index];self.poll_worker.cancelled.set();return
        self.withdraw_row(rows[index])

    def withdraw_row(self,row):
        def operation(store,event,progress):
            store.withdraw(row.job,row.name if row.source else '',event)
            return store.jobs()
        def done(jobs):
            self.exported_paths.discard(row.source)
            self.show_rows(tuple(item for item in self.rows if (item.job,item.name)!=(row.job,row.name)))
            self.present_jobs(jobs)
        self.start(operation,ExchangeTexts.tr("Order canceled, the original is unchanged. If the program already took the copy, its result stays in the return folder."),done)

    def check_program(self):
        """Read on a worker whether ABBYY Hot Folder runs."""
        if not self.tasks or getattr(self,'_program_polling',False):return
        from ..ocr.abbyy_tasks import program_running
        from .deferred import submit
        executable=self.dialog.config.abbyy_hotfolder_executable;self._program_polling=True
        def ready(state):
            self._program_polling=False
            if state and self.program_running is False:self.program_seen=datetime.now().astimezone()
            self.program_running=state;self.show_program()
        submit(self,'abbyy_running',lambda cancelled:program_running(cancelled,executable=executable),ready,lambda _:setattr(self,'_program_polling',False))

    def overdue_minutes(self):
        """Minutes since the oldest handoff whose copy still lies untouched in the inbox; 0 if none is late."""
        ages=[]
        for row in self.rows:
            if row.status!='waiting':continue
            try:since=datetime.fromisoformat(row.exported_at).astimezone()
            except ValueError:continue
            # A program that was opened later gets the same time from then on.
            if self.program_seen is not None:since=max(since,self.program_seen)
            ages.append((datetime.now().astimezone()-since).total_seconds()/60)
        oldest=int(max(ages,default=0))
        return oldest if oldest>=OVERDUE_MINUTES else 0

    def show_program(self):
        """The app sees the process and whether files are picked up; ABBYY does not say whether a task is started."""
        known=self.method.currentData() in self.tasks and self.program_running is not None
        overdue=self.overdue_minutes() if known and self.program_running else 0
        if not known:level,text,shown='neutral','',False
        elif not self.program_running:level,text,shown='warning',ExchangeTexts.tr("ABBYY Hot Folder is not running. Handed off PDFs wait until it is open."),True
        elif overdue:level,text,shown='warning',ExchangeTexts.tr("ABBYY Hot Folder is running, but has not picked up a PDF for %n minute(s). Check whether the task is started there.","",overdue),True
        else:level,text,shown='ready',ExchangeTexts.tr("ABBYY Hot Folder is running"),False
        changed=self.watch_state.isHidden()==known or self.watch_state.text()!=text
        self.watch_state.set_state(level,text);self.watch_state.setVisible(known);self.start_program.setVisible(shown)
        if changed:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0,self.dialog,self.dialog.fit_visible_steps)

    def open_program(self):
        from PySide6.QtCore import QTimer
        updates=getattr(self.dialog.parentWidget(),'tool_updates',None)
        if updates is None:return
        updates.start_hotfolder();QTimer.singleShot(3000,self,self.check_program)
    def eventFilter(self,watched,event):
        from PySide6.QtCore import QEvent
        if event.type()==QEvent.Type.Show and self.dialog.__dict__.get('_build_complete',True):
            self.start_polling()
        if event.type() in (QEvent.Type.Hide,QEvent.Type.Close):self.stop_polling()
        return False
    def start_polling(self):
        if getattr(self.dialog.parentWidget(), 'test_run_active', False):
            return
        self.stopped=False;self.poll_timer.start();self.task_watch.start()
        self.poll_task_changes();self.check_program()
        QTimer.singleShot(0,self,self.poll)

    def stop_polling(self):
        self.stopped=True;self.poll_timer.stop();self.task_watch.stop()
        if self.poll_worker:self.poll_worker.cancelled.set()
        return bool(self.poll_worker)
    def method_changed(self):
        task=self.tasks.get(self.method.currentData())
        self.task_disclosure.setVisible(task is not None);self.recognition.setVisible(task is None)
        if task:self.present_task(task)
        self.program.set_title(ABBYY_PROGRAM if task else ExchangeTexts.tr("Other program"));self.flat_note.setVisible(task is not None);self.task_summary.setVisible(task is not None);self.recognition_heading.setVisible(task is None)
        self.folder_titles[0].setText(ExchangeTexts.tr("Handoff folder (inbox of the ABBYY task)") if task else ExchangeTexts.tr("Handoff folder"))
        self.folder_titles[1].setText(ExchangeTexts.tr("Return folder (output of the ABBYY task)") if task else ExchangeTexts.tr("Return folder"))
        self.structure.setVisible(task is None)
        if self.structure_label:self.structure_label.setVisible(task is None)
        for (editor,choose,label),value in zip(self.folder_labels,(task.incoming,task.outgoing) if task else ('','')):
            editor.setVisible(task is None);choose.setVisible(task is None);label.setVisible(task is not None);label.status_dot.setVisible(task is not None);label.setText(value)
        self.refresh()
        # The cards have fixed heights; other task texts can need more lines.
        QTimer.singleShot(0,self.dialog,self.dialog.fit_visible_steps)
    def present_task(self,task):
        from .abbyy_task_form import checked_usage
        info=getattr(getattr(self.dialog.parentWidget(),'tool_updates',None),'states',{}).get('abbyy')
        count=sum(row.state=='warning' for row in __import__('document_search.ocr.abbyy_tasks',fromlist=['task_details']).task_details(task))
        summary=(ExchangeTexts.tr("Task without errors · %n hint(s)","",count) if task.ready
                 else ExchangeTexts.tr("Task with errors · %n hint(s)","",count))
        self.task_summary.set_state('ready' if task.ready else 'error',summary)
        self.compression_warning.setText(
            ExchangeTexts.tr("The ABBYY task uses MRC compression; images in the result can look weaker than in the original.") if task.mrc
            else ExchangeTexts.tr("The ABBYY task uses lossy JPEG compression; images in the result can look weaker than in the original."))
        self.task_form.present(task,used=checked_usage(info),reserve=self.dialog.config.abbyy_page_reserve,replacing=bool(self.destination.currentData()),summary_error=tool_message_text(info.message) if info and has_status(info,'error') else '')
    def choose(self,editor,title):
        value=QFileDialog.getExistingDirectory(self,title,editor.text())
        if value:editor.setText(value)
    def folders(self):
        task=self.tasks.get(self.method.currentData())
        return (task.incoming,task.outgoing) if task else (self.folder.text(),self.result_folder.text() or self.folder.text())
    def present_jobs(self,jobs):
        self.jobs_request+=1;self.reading=False
        if jobs==self.jobs:return
        self.jobs=jobs;self.refresh()
        if self.dialog.__dict__.get('_build_complete',True):self.dialog.show_details()
    def reload_jobs(self,then=None):
        """Read the open jobs on a worker, then show them and call ``then``; only the latest request counts."""
        from .deferred import submit
        from ..diagnostics import event
        self.jobs_request+=1;request=self.jobs_request;self.reading=True
        def ended():
            if request==self.jobs_request:self.reading=False
        def failed(_):
            ended();event('ui_check_failed',kind='exchange_jobs',state='error')
        def ready(jobs):
            ended()
            if request!=self.jobs_request:return
            self.present_jobs(jobs)
            if then is not None:then()
        submit(self,'exchange_jobs',lambda cancelled:open_jobs(self.store_path),ready,failed)
    def refresh(self):
        busy=self.dialog.worker is not None or self.poll_worker is not None
        marked=self.dialog.model.marked_results()
        task=self.tasks.get(self.method.currentData())
        self.compression_warning.setVisible(bool(task and task.lossy and self.destination.currentData()))
        if task:self.present_task(task)
        self.show_program()
        self.show_export_button(marked,busy,task)
        ready=[row for row in self.rows if row.status=='ready']
        set_enabled(self.import_button,bool(ready) and not busy and not self.placement.error.text(),ExchangeTexts.tr("Waiting for a checked result. The app recognizes new PDFs automatically."))
        self.import_button.setText(ExchangeTexts.tr("File results (%1)").replace('%1',str(len(ready))))
        self.show_returned(len(ready)+len(self.completed_rows))
        set_enabled(self.check_now, not busy, ExchangeTexts.tr("A check is already running."))
        source=Path(marked[0].path) if marked else example_source()
        if self.placement.source!=source:self.placement.set_source(source,tuple(self.dialog.roots.item(i).text() for i in range(self.dialog.roots.count())))
        self.recognition_example.set_text(recognition_example(source))
        replacing=bool(self.destination.currentData())
        if replacing:
            from .replacement_policy import show_backup_description
            show_backup_description(self.recycle_original, (row.source for row in ready), self.dialog.backup_availability)
        self.recycle_reason.hide()

    def show_export_button(self,marked,busy,task):
        handed=bool(marked) and all(str(row.path) in self.exported_paths for row in marked)
        set_enabled(self.export_button,bool(marked) and not busy and not handed,ExchangeTexts.tr("Already handed off.") if handed else ExchangeTexts.tr("First mark PDFs or wait for the running recognition."))
        if handed:
            caption=ExchangeTexts.tr("Hand off to ABBYY") if task else ExchangeTexts.tr("Copy to handoff folder")
        else:
            caption=(ExchangeTexts.tr("Hand off to ABBYY (%Ln PDF(s))","",len(marked)) if task
                     else ExchangeTexts.tr("Copy to handoff folder (%Ln PDF(s))","",len(marked)))
        self.export_button.setText(caption)
        # Check mark as a kit icon instead of a text glyph (no fallback font on Windows).
        from .kit import icons
        from PySide6.QtGui import QIcon
        self.export_button.setIcon(icons.icon('check',self.export_button) if handed else QIcon())

    def show_returned(self,returned):
        total=max(len(self.rows)+len(self.completed_rows),sum(job.get('count',0) for job in self.jobs))
        self.return_progress.set_state('ready' if total and returned==total else 'warning' if returned else 'neutral',ExchangeTexts.tr("%1 of %2 returned, the app checks every minute").replace('%2',str(total)).replace('%1',str(returned)))
        self.abbyy_progress.setRange(0, max(total, 1))
        self.abbyy_progress.setValue(returned)
        self.abbyy_progress.setFormat(ExchangeTexts.tr("%1 of %2 returned").replace('%2',str(total)).replace('%1',str(returned)))

    def start(self,operation,message,completed,*,show_results=False):
        dialog=self.dialog
        if dialog.worker or self.poll_worker:return
        task=ExchangeThread(self.store_path,operation,message,dialog);dialog.worker=task
        task.completed.connect(completed);task.ended.connect(lambda message:dialog.status.setText(message_text(message)));task.progress.connect(dialog.receive_ocr)
        task.finished.connect(dialog.on_worker_finished);task.finished.connect(self.refresh)
        if show_results:
            dialog.run_results.begin()
            task.finished.connect(dialog.run_results.finish)
        from PySide6.QtCore import QTimer
        task.finished.connect(lambda:QTimer.singleShot(0,self,self.poll))
        dialog.progress.show();dialog.progress.setRange(0,0);dialog.cancel.show();set_enabled(dialog.cancel,True)
        for control in (dialog.start,dialog.add,dialog.remove,dialog.smb,dialog.csv,dialog.ocr_controls):set_enabled(control,False,ExchangeTexts.tr("An external job is running."))
        self.refresh();dialog.status.setText(ExchangeTexts.tr("External job running …"));task.start()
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
            rows=self.skip_unreadable(rows)
            if not rows:
                return
        roots=tuple(dialog.roots.item(i).text() for i in range(dialog.roots.count()));smb=dialog.smb.isChecked()
        account, check_write = self.write_scope()
        origins = dict(dialog.audit_state.source_accounts)
        def operation(store,event,progress):
            usage,stamp=self.reserve_pages(task,rows,event) if task else (None,None)
            try:job=store.export(rows,directory,event,structure=structure,roots=roots,allow_smb=smb,result_directory=results,patterns=self.patterns.text(),recursive=self.recursive.isChecked(),abbyy=bool(task),
                                    account_id=account, origins=origins, check_write=check_write)
            except BaseException:
                if usage:usage.settle(stamp,0)
                raise
            return job,store.jobs()
        def done(value):
            job,jobs=value
            self.exported_paths.update(str(row.path) for row in rows);self.auto_file.setChecked(not bool(self.destination.currentData()));self.present_jobs(jobs);self.status.setText(ExchangeTexts.tr("%Ln PDF(s) exported. Results are recognized automatically.","",job['count']))
        self.start(operation,ExchangeTexts.tr("Export complete. Results are recognized automatically."),done)
    def skip_unreadable(self,rows):
        """A Hot Folder keeps unreadable text; reports these files and returns the others."""
        from ..ocr.engine import OcrResult, SKIPPED
        skipped = tuple(row for row in rows if row.unreadable or row.mismatch)
        for count, row in enumerate(skipped, 1):
            self.dialog.receive_ocr(count, len(rows), OcrResult(
                row.path, status=SKIPPED, message=ExchangeTexts.tr("Skipped: text not readable, choose Tesseract")))
        return tuple(row for row in rows if not (row.unreadable or row.mismatch))

    def reserve_pages(self,task,rows,event):
        """Runs on a worker; the task must still be the one that was shown."""
        from ..ocr.abbyy_tasks import read_task
        current=read_task(task.file)
        if not current.ready or current.digest!=task.digest:raise AuditConfigurationError('task_changed')
        from ..ocr.abbyy_usage import Usage
        usage=Usage(self.store_path.parent)
        return usage,usage.reserve(sum(row.pages for row in rows),self.dialog.config.abbyy_page_reserve,event)

    def poll(self):
        if self.stopped or not self.dialog.isVisible() or self.dialog.worker or self.poll_worker:return
        self.check_program()
        shown=self.rows_shown
        # Rows shown while the jobs were read are newer than this check.
        self.reload_jobs(lambda:self.inspect_jobs() if shown==self.rows_shown else None)
    def inspect_jobs(self):
        # A check that started meanwhile is no obstacle; an exchange job polls again when it ends.
        if self.stopped or not self.dialog.isVisible() or self.poll_worker or isinstance(self.dialog.worker,ExchangeThread):return
        if not self.jobs:self.show_rows(());return
        abbyy_folders = {Path(task.incoming) for task in self.tasks.values() if task.incoming}
        task=ExchangeThread(self.store_path,lambda store,event,progress:store.inspect_all(event, abbyy_folders=abbyy_folders),'',self)
        self.poll_worker=task;task.completed.connect(self.show_rows)
        task.ended.connect(lambda message:self.status.setText(message_text(message)) if message else None)
        task.finished.connect(self.poll_finished);self.refresh();task.start()
    def poll_finished(self):
        task=self.poll_worker;self.poll_worker=None
        if task:
            from .workers import retire_thread
            retire_thread(task)
        self.refresh()
        if self.pending_withdrawal is not None and not self.dialog.closing:
            row,self.pending_withdrawal=self.pending_withdrawal,None
            self.withdraw_row(row);return
        if self.auto_file.isChecked() and not self.destination.currentData() and any(row.status=='ready' for row in self.rows) and not self.dialog.closing:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0,self,self.import_results)
        if self.dialog.closing:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0,self.dialog,self.dialog.close)
    def row_state(self,row):
        """Level and word; a Hot Folder has its own words."""
        labels=exchange_labels()
        level,label=labels[row.status]
        hot_folder=self.method.currentData() != 'other'
        if row.status == 'unchanged' and hot_folder:
            label = labels['waiting'][1]
        if hot_folder or getattr(row, 'abbyy', False):
            label = {'ready': ExchangeTexts.tr("returned"), 'imported': ExchangeTexts.tr("returned"), 'error': ExchangeTexts.tr("Error"),
                     'conflict': ExchangeTexts.tr("Error")}.get(row.status, label)
        return level,label

    def show_rows(self,rows):
        self.rows_shown+=1
        completed={(row.job,row.source):row for row in self.completed_rows}
        completed.update({(row.job,row.source):row for row in rows if row.status=='imported'})
        self.completed_rows=list(completed.values());self.rows=tuple(row for row in rows if row.status!='imported');all_rows=self.table_rows();self.table.setRowCount(len(all_rows));self.table.setVisible(bool(all_rows));self.table.setMaximumHeight(self.table.horizontalHeader().height()+max(1,min(8,len(all_rows)))*max(34,self.table.fontMetrics().lineSpacing()+16)+8)
        for index,row in enumerate(all_rows):
            level,label=self.row_state(row)
            try:date=datetime_text(datetime.fromisoformat(row.exported_at).astimezone(), with_year=False)
            except ValueError:date='–'
            filing=row.result or row.message if row.status=='imported' else ExchangeTexts.tr("waiting for “File results”") if row.status=='ready' else row.message if row.status in {'error','conflict'} else ''
            for column,value in enumerate((row.name,date,label,filing)):
                item=QTableWidgetItem(value);item.setToolTip('\n'.join((row.source,row.message)));self.table.setItem(index,column,item)
                if column==2:item.setData(STATE_ROLE,level)
            action=QTableWidgetItem()
            if row.status!='imported':action.setToolTip(ExchangeTexts.tr("Delete the copy in the handoff folder and forget this order. The original stays unchanged."))
            self.table.setItem(index,CANCEL_COLUMN,action)
        from .theme import interactive_table
        interactive_table(self.table,fill=3,key='external-ocr-open-files')
        for column,width in ((0,300),(1,140),(2,160)):self.table.setColumnWidth(column,width)
        self.table.resizeRowsToContents()
        self.table.setFixedHeight(self.table.horizontalHeader().height()+sum(self.table.rowHeight(i) for i in range(min(8,len(all_rows))))+2*self.table.frameWidth())
        self.status.setText(completion_summary(all_rows,self.auto_file.isChecked()));self.refresh()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0,self,self.fit_table)
    def import_permissions(self,ready,replace_source):
        """Asks before originals are replaced or their protection is lost.

        Returns the permissions per original, None if the user cancels."""
        from .ocr_decision import ocr_decision, permissions_for, protected_file
        protected = tuple(row.original for row in ready if row.original and protected_file(row.original))
        if not protected and not replace_source:
            return {}
        attached = [row for row in ready if row.original and row.original.attachments]
        text = ExchangeTexts.tr("Replace %Ln original(s)? The originals are kept in the recycle bin or as a .bak backup next to the file.", "", len(ready)) if replace_source else ''
        decision = ocr_decision(self, protected=protected, confirmation=text, accept=ExchangeTexts.tr("File results"),
                                attachment_files=len(attached), replacing=replace_source)
        accepted = decision.exec() == decision.DialogCode.Accepted
        values = decision.values()
        decision.deleteLater()
        if not accepted:
            return None
        permissions = {}
        for source in protected:
            permissions[source.path] = {key: value for key, value in permissions_for(source, values).items()
                                        if key.startswith('allow_') or key == 'skip_reason'}
        if replace_source:
            for row in attached:
                permissions.setdefault(row.source, {})['allow_attachment_replace'] = bool(values.get('allow_attachment_replace'))
        values.clear()
        return permissions

    def import_results(self):
        ready=[row for row in self.rows if row.status=='ready']
        if not ready or self.placement.error.text():return
        replace_source=bool(self.destination.currentData())
        permissions=self.import_permissions(ready,replace_source)
        if permissions is None:return
        identifiers=tuple(dict.fromkeys(row.job for row in ready))
        _account, check_write = self.write_scope()
        placement = self.placement.config()
        def operation(store,event,progress):
            results=[]
            for identifier in identifiers:
                def received(result):results.append(result);progress(len(results),len(ready),result)
                store.import_results(identifier,event,replace_source=replace_source,recycle_original=True,permissions=permissions,placement=placement,on_result=received,check_write=check_write)
            return results,store.jobs()
        def done(value):
            results,jobs=value
            from dataclasses import replace
            for result in results:
                if result.status in {'created','replaced'}:
                    row=next((row for row in ready if row.source==result.source),None)
                    if row:self.completed_rows.append(replace(row,status=IMPORTED,message=result.output,result=result.output))
            self.show_rows(());self.present_jobs(jobs)
        self.start(operation,ExchangeTexts.tr("External OCR taken over. Exchange files were removed."),done,show_results=True)
    def open_export(self):self.open_place(self.folders()[0],ExchangeTexts.tr("The export folder could not be opened."))
