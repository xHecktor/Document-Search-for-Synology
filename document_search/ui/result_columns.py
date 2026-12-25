"""Compatibility for persisted result widths; sizing belongs to kit.ColumnLayout."""
from PySide6.QtCore import QObject,QTimer
from .result_load_metrics import measure_load

class ResultColumns(QObject):
    def __init__(self,table,settings):
        super().__init__(table);self.table=table;self.settings=settings;self.columns=table._kit_columns
        if not settings.contains('tables/results'):
            saved=settings.value('column_widths',[],type=list)
            if saved:
                self.columns.busy=True
                try:
                    for column,width in enumerate(saved[:table.model().columnCount()]):
                        if int(width)>0:table.setColumnWidth(column,int(width))
                    self.columns.user_sized=True
                except (ValueError,TypeError):pass
                finally:self.columns.busy=False
        self._enforcing=False
        self.heading_timer=QTimer(self);self.heading_timer.setSingleShot(True);self.heading_timer.timeout.connect(self.ensure_headings)
        header = table.horizontalHeader()
        header.sectionResized.connect(lambda *args:self.heading_timer.start(0))
        header.sectionMoved.connect(table.model().clear_splitter_cache)
        header.sectionCountChanged.connect(table.model().clear_splitter_cache)
        self.columns._timer.timeout.connect(self.ensure_headings)
        self.ensure_headings();self.columns.schedule()
    @measure_load('header_minimum_widths')
    def ensure_headings(self):
        if self._enforcing:return
        from shiboken6 import isValid
        if not isValid(self.table):return
        self._enforcing=True;busy=self.columns.busy;self.columns.busy=True
        try:
            header=self.table.horizontalHeader()
            for column in range(header.count()):
                if header.isSectionHidden(column):continue
                minimum=max(self.columns.heading_width(column),header.sectionSizeHint(column))
                if header.sectionSize(column)<minimum:header.resizeSection(column,minimum)
        finally:self.columns.busy=busy;self._enforcing=False
    @property
    def widths(self):return {column:self.table.columnWidth(column) for column in range(self.table.model().columnCount())}
    def set_visible(self,column,visible):
        busy=self.columns.busy
        self.columns.busy=True
        try:self.table.setColumnHidden(column,not visible)
        finally:self.columns.busy=busy
        self.table.model().clear_splitter_cache()
        self.columns.structure_changed()
    def schedule(self,*args):self.columns.schedule()
    def fill(self):self.columns._fill_rest()
    def save(self):
        self.columns.save();self.settings.setValue('column_widths',list(self.widths.values()))
