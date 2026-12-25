"""One read-only ABBYY task form reused by programs and external OCR."""
from datetime import datetime
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QWidget, QVBoxLayout, QGridLayout, QSizePolicy
from ..formatting import datetime_text
from .kit import Form, StatusLine, PathLabel, Hint, Section
from .settings_storage_accounts import HeightForWidthFloor
from .theme import set_margins
from .layout_items import clear_layout
from ..ocr.abbyy_tasks import task_details, TaskDetail


class AbbyyTaskFormTexts(QObject):
    pass


class AbbyyTaskForm(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.layout_box=QVBoxLayout(self);set_margins(self.layout_box,'flat')
        self.rows=();self.reserve_control=None;self.other_values=None
        self.grid=QGridLayout();self.layout_box.addLayout(self.grid)
        self.overall=StatusLine();self.overall.word.setWordWrap(True);self.overall.detail.setWordWrap(True)
        # Wrapped status words keep the height they need at their width (the kit row sizes them one pixel short).
        self.floors=[HeightForWidthFloor(self.overall.word)]
        self.layout_box.insertWidget(0,self.overall);self._steps=iter(());self._values=[]

    def build_steps(self):return self._steps

    def present(self,task,*,used=0,reserve=4500,replacing=False,summary_error='',deferred=False):
        rows=task_details(task,used=used,reserve=reserve,replacing=replacing,summary_error=summary_error)
        if rows==self.rows:return
        self._steps=self._present(task,rows)
        if not deferred:
            for _ in self.build_steps():pass

    def _rebuild(self,displayed,shape):
        """New fields in two columns, one row per step."""
        if self.reserve_control is not None:self.reserve_control.setParent(self)
        clear_layout(self.grid);self._values=[];self.floors=self.floors[:1]
        forms=(Form(parent=self),Form(parent=self));self.grid.addWidget(forms[0],0,0);self.grid.addWidget(forms[1],0,1)
        for index,row in enumerate(displayed):
            text=PathLabel(row.value) if shape[index][1]=='path' else StatusLine(row.state,row.value)
            text.setMinimumWidth(0)
            if isinstance(text,StatusLine):
                text.word.setWordWrap(True)
                text.word.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                self.floors.append(HeightForWidthFloor(text.word))
                # Reserve readable text width in both forms. Otherwise Qt
                # can leave one column with only room for the status dot.
                text.setMinimumWidth(160)
            forms[index%2].add_row(row.label,text);self._values.append(text)
            if row.key=='quota' and self.reserve_control is not None:forms[index%2].add_row(AbbyyTaskFormTexts.tr("Reserve"),self.reserve_control)
            yield
        self.grid.setColumnStretch(0,1);self.grid.setColumnStretch(1,1);self._shape=shape

    def _present(self,task,rows):
        displayed=[row for row in rows if row.key not in {'task','postProcessAction'}]
        displayed[5]=TaskDetail(AbbyyTaskFormTexts.tr("Format"),displayed[5].value,displayed[5].state)
        displayed.append(TaskDetail(AbbyyTaskFormTexts.tr("Read", "past participle: when the task file was read"),datetime_text(datetime.now().astimezone()),'neutral'))
        self.visible_rows=tuple(displayed)
        caption=task.state if task else AbbyyTaskFormTexts.tr("No task selected")
        self.overall.set_state('warning' if task and task.state_key=='unknown' else 'ready' if task and task.ready else 'error',caption,'; '.join(task.problems if task else (AbbyyTaskFormTexts.tr("No Hot Folder task selected"),)))
        yield
        shape=tuple((row.label,'path' if '/' in row.value or '\\' in row.value else 'status') for row in displayed)
        if shape!=getattr(self,'_shape',None):
            yield from self._rebuild(displayed,shape)
        else:
            for widget,row in zip(self._values,displayed):
                if isinstance(widget,PathLabel):widget.set_path(row.value)
                else:widget.set_state(row.state,row.value)
                yield
        if self.other_values is not None:self.other_values.hide();self.other_values.deleteLater()
        self.other_values=Section(AbbyyTaskFormTexts.tr("Other values of the task"),collapsible=True,expanded=False,parent=self)
        self.layout_box.addWidget(self.other_values)
        form=Form(parent=self.other_values.body);self.other_values.add(form)
        for key,value in (task.fields if task else ()):
            if key.startswith('raw:'):form.add_row(key.split(':',2)[-1],Hint(str(value)))
            yield
        self.rows=rows


def checked_usage(info):
    import re
    from ..tool_states import check_value
    value=check_value(info,'abbyy_usage')
    match=re.match(r'(\d+)\b',value)
    return int(match[1]) if match else None
