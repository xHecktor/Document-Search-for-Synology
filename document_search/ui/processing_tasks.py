"""Read-only task inventory; only the app's default task preference is editable."""
from .kit import Button
from dataclasses import replace
from PySide6.QtCore import QObject,QTimer,Qt
from PySide6.QtWidgets import QWidget, QVBoxLayout, QTableWidgetItem, QLabel
from .kit import TableWidget, STATE_ROLE, RadioDelegate, Heading, ButtonRow
from .abbyy_task_form import AbbyyTaskForm,checked_usage


# Product name, the same in every language.
HOT_FOLDER='ABBYY Hot Folder'


class ProcessingTaskTexts(QObject):
    pass



class ProcessingTasks(QWidget):
    def __init__(self,dialog,*,reserve_control=None,deferred=False,parent=None):
        super().__init__(parent if parent is not None else dialog)
        self._deferred=deferred;self.dialog=dialog;self.owner=dialog.parentWidget()
        self.signature=None;self.rows=[];self.default_name=dialog.config.abbyy_task_name
        self._steps=self._build(reserve_control)
        if not deferred:
            for _ in self.build_steps():pass

    def build_steps(self):return self._steps

    def _build(self,reserve_control):
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        layout.addWidget(Heading(HOT_FOLDER,level=2))
        yield
        self.table=TableWidget(0,3,fill=0,key='abbyy-task-default')
        self.table.setHorizontalHeaderLabels([ProcessingTaskTexts.tr("Hot Folder task"),ProcessingTaskTexts.tr("State"),ProcessingTaskTexts.tr("Default")]);layout.addWidget(self.table)
        yield
        self.form=AbbyyTaskForm(self);self.form.reserve_control=reserve_control;layout.addWidget(self.form)
        self.notice=QLabel();self.notice.setWordWrap(True);layout.addWidget(self.notice)
        yield
        note=QLabel(ProcessingTaskTexts.tr("Tasks are created and changed in ABBYY Hot Folder; the app reads them when opened and on every change. Handover to ABBYY is always flat. You choose which task a job uses in the PDF check, step 3."))
        note.setWordWrap(True);layout.addWidget(note)
        button=Button(ProcessingTaskTexts.tr("Open ABBYY Hot Folder"));button.clicked.connect(lambda:self.owner.tool_updates.start_hotfolder() if self.owner and hasattr(self.owner,'tool_updates') else None)
        layout.addWidget(ButtonRow([button]))
        yield
        self.default_delegate=RadioDelegate(self.table,label=ProcessingTaskTexts.tr("Default task"))
        self.table.setItemDelegateForColumn(2,self.default_delegate);self.default_delegate.chosen.connect(lambda index:self.clicked(index.row(),2))
        self.table.cellClicked.connect(lambda row,column:self.show_task(row))
        self.timer=QTimer(self);self.timer.setInterval(10000);self.timer.timeout.connect(self.poll)
        self.refresh()
        if not self.owner:self.show_task(0)
        if not self._deferred:self.activate()

    def activate(self):
        self._deferred=False
        if self.owner and hasattr(self.owner,'tool_updates'):
            self.owner.tool_updates.changed.connect(self.refresh);self.owner.tool_updates.ensure_checked('abbyy')
        self.timer.start()
    def showEvent(self,event):
        super().showEvent(event)
        self.poll()

    def poll(self):
     if not self.isVisible() or getattr(self,'_polling',False):return
     from ..ocr.abbyy_tasks import task_metadata_signature
     from .deferred import submit
     self._polling=True;rows=tuple(self.rows)
     def ready(signature):
      self._polling=False
      if not self.isVisible():return
      if rows!=tuple(self.rows):self.poll();return
      if signature is not None and self.signature is not None and signature!=self.signature and self.owner is not None:self.owner.tool_updates.check('abbyy',updates=False)
      self.signature=signature
     submit(self,'abbyy_task_metadata',lambda cancelled:task_metadata_signature(rows),ready,lambda text:setattr(self,'_polling',False))
    def choose_first_task(self):
     chosen=next((task.name for task in self.rows if task.valid),'')
     if chosen:
      self.default_name=chosen
      self.dialog.config=replace(self.dialog.config,abbyy_task_name=chosen)
      self.owner.tool_updates.select_abbyy_task(chosen)
      self.notice.setText(ProcessingTaskTexts.tr("First readable task saved as the default."))

    def fill_table(self,default):
     self.table.setRowCount(len(self.rows))
     for row,task in enumerate(self.rows):
      for column,value in enumerate((task.name,task.state,'')):
       item=QTableWidgetItem(value);item.setFlags(Qt.ItemFlag.ItemIsSelectable|Qt.ItemFlag.ItemIsEnabled);self.table.setItem(row,column,item)
       if column==1:item.setData(STATE_ROLE,'warning' if task.state_key=='unknown' else 'ready' if task.ready else 'error')
       if column==2:item.setTextAlignment(Qt.AlignmentFlag.AlignCenter);item.setToolTip(ProcessingTaskTexts.tr("Default task") if task.name==default or len(self.rows)==1 else ProcessingTaskTexts.tr("Use as default"))
      self.table.item(row,2).setData(Qt.ItemDataRole.CheckStateRole,Qt.CheckState.Checked if task.name==default or len(self.rows)==1 else Qt.CheckState.Unchecked)
     if self.rows and self.table.currentRow()<0:self.table.setCurrentCell(next((i for i,task in enumerate(self.rows) if task.name==default),0),0)

    def refresh(self):
     if self.owner is None or not hasattr(self.owner,'tool_updates'):return
     rows=list(self.owner.tool_updates.abbyy_tasks)
     if rows!=self.rows:self.signature=None
     self.rows=rows
     # The signature is read by poll() in the pool, never during page construction.
     if self.default_name not in {task.name for task in self.rows}:self.choose_first_task()
     self.table.blockSignals(True)
     self.fill_table(self.default_name)
     self.table.setMaximumHeight(self.table.horizontalHeader().height()+max(1,min(5,len(self.rows)))*34);self.table.blockSignals(False);self.show_task(self.table.currentRow() if self.table.currentRow()>=0 else 0)
    def show_task(self,row):
     task=self.rows[row] if 0<=row<len(self.rows) else None;state=self.owner.tool_updates.states.get('abbyy') if self.owner and hasattr(self.owner,'tool_updates') else None
     self.form.present(task,used=checked_usage(state),reserve=self.dialog.abbyy_page_reserve.value() if hasattr(self.dialog,'abbyy_page_reserve') else self.dialog.config.abbyy_page_reserve,deferred=self._deferred)
    def clicked(self,row,column):
     if column==2 and 0<=row<len(self.rows):self.default_name=self.rows[row].name;self.dialog.update_dirty();self.refresh()
     self.show_task(row)
