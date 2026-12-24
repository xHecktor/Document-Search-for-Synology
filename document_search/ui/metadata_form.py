"""Directly selectable metadata in a responsive kit Form, with full paths."""
import re

from PySide6.QtCore import QObject, Qt,QSettings,QTimer,QEvent
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel,QMenu,QApplication
from .layout_store import legacy_layout
from .kit import Form,Section,PathLabel,Heading
from .layout_items import clear_layout



class MetadataTexts(QObject):
    pass


def technical_labels():
    return {
        MetadataTexts.tr("Owner ID", "possessor"),
        MetadataTexts.tr("Owner ID", "owner"),
        MetadataTexts.tr("User ID"),
        MetadataTexts.tr("Group ID"),
        MetadataTexts.tr("Storage evidence"),
    }


def metadata_label(key):
    # NAS and PDF readers supply field identifiers rather than localized UI text.
    labels = {
        'Besitzer-ID': MetadataTexts.tr("Owner ID", "possessor"),
        'Eigentümer-ID': MetadataTexts.tr("Owner ID", "owner"),
        'Benutzer-ID': MetadataTexts.tr("User ID"),
        'Gruppen-ID': MetadataTexts.tr("Group ID"),
        'Speichernachweis': MetadataTexts.tr("Storage evidence"),
        'NAS-Ordner': MetadataTexts.tr("NAS folder"),
        'Windows-Ordner': MetadataTexts.tr("Windows folder"),
        'NAS-Pfad': MetadataTexts.tr("NAS path"),
        'Windows-Pfad': MetadataTexts.tr("Windows path"),
        'Titel': MetadataTexts.tr("Title"),
        'Autor': MetadataTexts.tr("Author"),
        'Betreff': MetadataTexts.tr("Subject"),
        'Stichwörter': MetadataTexts.tr("Keywords"),
        'Programm': MetadataTexts.tr("Application"),
        'PDF-Erzeuger': MetadataTexts.tr("PDF producer"),
        'Erstellt': MetadataTexts.tr("Created"),
        'Zuletzt verwendet': MetadataTexts.tr("Last used"),
        'Aufgenommen': MetadataTexts.tr("Taken"),
        'Breite': MetadataTexts.tr("Width"),
        'Höhe': MetadataTexts.tr("Height"),
        'Photos-Treffergrund': MetadataTexts.tr("Match reason in Photos"),
        'Besitzer': MetadataTexts.tr("Owner"),
        'Beschreibung': MetadataTexts.tr("Description"),
        'Bewertung': MetadataTexts.tr("Rating"),
        'Kamera': MetadataTexts.tr("Camera"),
        'Kameramodell': MetadataTexts.tr("Camera model"),
        'Objektiv': MetadataTexts.tr("Lens"),
        'Brennweite': MetadataTexts.tr("Focal length"),
        'Belichtungszeit': MetadataTexts.tr("Exposure time"),
        'Blende': MetadataTexts.tr("Aperture"),
        'Ort': MetadataTexts.tr("Place"),
        'Ort vermutet': MetadataTexts.tr("Place estimated"),
        'Personen': MetadataTexts.tr("People"),
        'In Alben': MetadataTexts.tr("In albums"),
        'Favorit': MetadataTexts.tr("Favorite"),
        'Aufgenommen (aus Name)': MetadataTexts.tr("Taken (from filename)"),
        'Jahr': MetadataTexts.tr("Year"),
        'Dauer (Sekunden)': MetadataTexts.tr("Duration (seconds)"),
        'Komponist': MetadataTexts.tr("Composer"),
        'Audio-Abtastrate': MetadataTexts.tr("Audio sample rate"),
        'Audiobitrate': MetadataTexts.tr("Audio bitrate"),
        'Videobitrate': MetadataTexts.tr("Video bitrate"),
    }
    return labels.get(key, key)


def metadata_value(key, value):
    """Display text of a value; the Photos search records its match reasons with German prefixes."""
    if key != 'Photos-Treffergrund':
        return value
    kinds = {
        'Tag': MetadataTexts.tr("Tag: %1"),
        'Person': MetadataTexts.tr("Person: %1"),
        'Thema': MetadataTexts.tr("Topic: %1"),
        'Album': MetadataTexts.tr("Album: %1"),
        'Ort': MetadataTexts.tr("Place: %1"),
    }
    return re.sub(r'(^|, )(Tag|Person|Thema|Album|Ort): ',
                  lambda match: match[1] + kinds[match[2]].replace('%1', ''), value)

class MetadataItem:
    """Small value adapter retained for metadata producers; no table/editor involved."""
    def __init__(self,text='',tooltip=''):
        self.value=str(text);self.tooltip=tooltip;self.widget=None;self._row=-1;self._column=0
    def text(self):return self.value
    def setText(self,text):
        self.value=str(text)
        if self.widget:self.widget.setText(self.value)
    def toolTip(self):return self.tooltip
    def setToolTip(self,text):
        self.tooltip=text
        if self.widget:self.widget.setToolTip(text)
    def row(self):return self._row
    def column(self):return self._column

class MetadataForm(QWidget):
    def __init__(self,parent=None,*,settings=None):
        super().__init__(parent=parent);self.settings=settings or legacy_layout();self.expanded=self.settings.value('preview/technical',False,type=bool);self.group_row=None;self.cells=[];self.forms=[];self.labels={}
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(12)
        self.reflow_timer = QTimer(self)
        self.reflow_timer.setSingleShot(True)
        self.reflow_timer.timeout.connect(self.reflow)
    def rowCount(self):return len(self.cells)
    def item(self,row,column):return self.cells[row][column] if 0<=row<len(self.cells) else None
    def setRowCount(self,count):
        clear_layout(self.column);self.cells=[[None,None] for _ in range(count)];self.group_row=None;self.forms=[];self.labels={}
    def setItem(self,row,column,item):
        self.cells[row][column]=MetadataItem(metadata_label(item.text()) if column == 0 else item.text(), item.toolTip())
        if self.cells and all(all(cells) for cells in self.cells):self.finish_rows()
    def finish_rows(self):
        technical_names = technical_labels()
        basic=[row for row in self.cells if row[0].text() not in technical_names];technical=[row for row in self.cells if row[0].text() in technical_names]
        self.cells=basic+([[MetadataItem(MetadataTexts.tr("Technical details")),MetadataItem()]] if technical else [])+technical;self.group_row=len(basic) if technical else None
        form=Form(label_width=80);self.column.addWidget(form);self.forms=[form];form.installEventFilter(self)
        if technical:
            self.technical=Section(MetadataTexts.tr("Technical details"),collapsible=True,expanded=self.expanded);self.column.addWidget(self.technical);self.technical.toggled.connect(self.technical_toggled);technical_form=Form(label_width=80);self.technical.add(technical_form);self.forms.append(technical_form);technical_form.installEventFilter(self)
        for row,cells in enumerate(self.cells):
            for column,item in enumerate(cells):item._row=row;item._column=column
            if row==self.group_row:continue
            label,value=cells;target=technical_form if self.group_row is not None and row>self.group_row else form
            widget=PathLabel(value.text(),wrap=True) if label.text() in {MetadataTexts.tr("NAS folder"),MetadataTexts.tr("Windows folder"),MetadataTexts.tr("NAS path"),MetadataTexts.tr("Windows path")} else QLabel(value.text())
            widget.setTextFormat(Qt.TextFormat.PlainText);widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse|Qt.TextInteractionFlag.TextSelectableByKeyboard);widget.setWordWrap(not isinstance(widget,PathLabel));widget.setMinimumWidth(0);widget.setCursor(Qt.CursorShape.IBeamCursor)
            if isinstance(widget,PathLabel):widget.customContextMenuRequested.disconnect(widget._menu)
            widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);widget.customContextMenuRequested.connect(lambda point,row=row:self.row_menu(row,point));value.widget=widget;widget.installEventFilter(self);widget.setToolTip(value.toolTip())
            self.labels[label.text()]=widget
            if label.text()==MetadataTexts.tr("Storage evidence"):self.technical.add(Heading(label.text(),level=2));self.technical.add(widget)
            else:target.add_row(label.text(),widget).label.setCursor(Qt.CursorShape.ArrowCursor)
        self.column.addStretch();self.fit_labels();self.reflow_timer.start(0)
    def technical_toggled(self,expanded):self.expanded=expanded;self.settings.setValue('preview/technical',expanded)
    def apply_group(self):
        if self.group_row is not None:self.technical.set_expanded(self.expanded)
    def toggle_group(self,item):
        if item.row()==self.group_row:self.expanded=not self.expanded;self.apply_group()
    def isRowHidden(self,row):return self.group_row is not None and row>self.group_row and not self.expanded
    def copied_rows(self,rows):return '\n'.join(self.cells[row][0].text()+': '+self.cells[row][1].text() for row in sorted(set(rows)) if row!=self.group_row)
    def copy_selection(self):
        for label in self.labels.values():
            if label.hasSelectedText():
                if isinstance(label,PathLabel):label.copy_selection()
                else:QApplication.clipboard().setText(label.selectedText())
                return
    def row_menu(self,row,point):
        value=self.cells[row][1];menu=QMenu(self);
        if self.cells[row][0].text() in {MetadataTexts.tr("NAS folder"),MetadataTexts.tr("Windows folder"),MetadataTexts.tr("NAS path"),MetadataTexts.tr("Windows path")}:
            menu.addAction(MetadataTexts.tr("Copy folder"),lambda:QApplication.clipboard().setText(value.text()))
            menu.addAction(MetadataTexts.tr("Copy full path"),lambda:QApplication.clipboard().setText(getattr(self,'full_paths',{}).get(self.cells[row][0].text(), value.text())))
        menu.addAction(MetadataTexts.tr("Copy value"),lambda:QApplication.clipboard().setText(value.text()));menu.addAction(MetadataTexts.tr("Copy row"),lambda:QApplication.clipboard().setText(self.copied_rows([row])));menu.addAction(MetadataTexts.tr("Copy all"),lambda:QApplication.clipboard().setText(self.copied_rows(range(self.rowCount()))));menu.exec(value.widget.mapToGlobal(point))
    def eventFilter(self,watched,event):
        if event.type() in (QEvent.Type.Resize,QEvent.Type.LayoutRequest,QEvent.Type.FontChange):self.reflow_timer.start(0)
        return super().eventFilter(watched,event)
    def reflow(self):
        if getattr(self,'_reflowing',False):return
        self._reflowing=True
        try:self._reflow()
        finally:self._reflowing=False
    def _reflow(self):
        from .kit import tokens
        self.fit_labels();changed=False
        for form in self.forms:
            for entry in form.rows:
                field = entry.field
                index = form.grid.indexOf(field)
                line = form.grid.getItemPosition(index)[0]
                natural = max(0, field.heightForWidth(max(1, field.width()))
                              if field.hasHeightForWidth() else field.sizeHint().height())
                if isinstance(field, PathLabel):
                    metrics = field.fontMetrics()
                    extra_height = max(0, metrics.height() - metrics.lineSpacing())
                    if extra_height:
                        natural += extra_height
                        # Fill the grid cell when the path's preferred height is
                        # smaller than its glyphs. QLabel still aligns its text at the top.
                        if form.grid.itemAt(index).alignment():
                            form.grid.setAlignment(field, Qt.AlignmentFlag(0))
                            changed = True
                height=max(tokens.HEIGHT_CONTROL+tokens.SPACE_S,entry.label.sizeHint().height(),natural)
                if field.minimumHeight()!=natural:field.setMinimumHeight(natural);changed=True
                if form.grid.rowMinimumHeight(line)!=height:form.grid.setRowMinimumHeight(line,height);changed=True
            if changed:form.grid.invalidate();form.grid.activate();form.updateGeometry()
        if changed:self.column.invalidate();self.column.activate()
    def fit_labels(self):
        longest=max((self.fontMetrics().horizontalAdvance(row[0].text()) for row in self.cells if row[0] and row[0].text() not in {MetadataTexts.tr("Storage evidence"),MetadataTexts.tr("Technical details")}),default=0);width=min(longest,max(20,int((self.width()-24)*.4)))
        for form in self.forms:
            if form.grid.columnMinimumWidth(0) != width:
                form.grid.setColumnMinimumWidth(0, width)
            for row in form.rows:
                if row.label.minimumWidth() != width or row.label.maximumWidth() != width:
                    row.label.setFixedWidth(width)
                caption = row.label.text()
                clipped = row.label.fontMetrics().horizontalAdvance(caption) > row.label.contentsRect().width()
                row.label.setToolTip(caption if clipped else "")
    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Teil P10: Pfade beim Ziehen der Trennleiste sofort umbrechen.
        if event.oldSize().width() != event.size().width():
            self.reflow()
            self.reflow_timer.start(0)
