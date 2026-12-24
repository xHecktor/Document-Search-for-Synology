"""Window-modal model management owned by its actual calling window."""
from .deferred_dialog import DeferredContents
from .kit import Button, SegmentedGroup
from .kit import Choice, ProgressBar, TextField, TextView

from .theme import set_enabled
from PySide6.QtCore import QObject,Qt,QTimer
from PySide6.QtWidgets import QDialog, QLabel, QAbstractItemView, QHeaderView
from document_search.ui.message_dialog import MessageBox
from .kit import Table, Section, Hint, Form, ButtonRow, Banner, EmptyState, PathLabel, ActionDelegate
from .kit.table import KitDelegate
from .dialog_kit import dialog_layout,section as content_section
from shiboken6 import isValid
from .ocr_model_list import LanguageModel,LanguageProxy
from ..config.legacy_names import LEGACY_COPIED_MODEL
from ..ocr.model_inventory import action_text
from ..tool_states import status_text


class OcrModelsTexts(QObject):
    pass


# Product names stay untranslated.
ENGINES = [('Tesseract', 'tesseract'), ('PaddleOCR', 'paddleocr')]


def danger_action(index):
    row=index.data(Qt.ItemDataRole.UserRole)
    return getattr(row,'action_key','') in {'remove','remove_package'}


class OcrModelsDialog(DeferredContents,QDialog):
    from .latency import measured_open

    @measured_open('ocr_models')
    def __init__(self,window,key,parent=None):
        super().__init__(parent or window);self.window=window
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setWindowTitle(OcrModelsTexts.tr("Manage OCR language models"))
        from .window_state import track_window
        track_window(self)
        fm=self.fontMetrics();screen=self.screen().availableGeometry()
        self.resize(min(fm.horizontalAdvance('M')*80,screen.width()-fm.height()*2),min(fm.lineSpacing()*30,screen.height()-fm.height()*3))
        self._pending=False;self._signature=None;self._generation=0;self._auto_checked=set()
        self.key=key
        dialog_layout(self)
        self.finished.connect(self.restore_focus)
        self.start_contents(self._build_contents(window,key,parent))

    _content_fields=frozenset(['action_delegate', 'close_button', 'empty', 'filter', 'foundations', 'install', 'loading', 'model', 'package_details', 'package_languages', 'plain_delegate', 'proxy', 'search', 'selection_details', 'status', 'status_banner', 'table', 'tabs'])

    def _build_contents(self,window,key,parent=None):
        fm=self.fontMetrics()
        layout = self.layout()
        hint = Hint(OcrModelsTexts.tr("Install, check and remove models here. Choose default languages under Settings › Document processing, and per job in the PDF check."))
        hint.setWordWrap(True)
        yield
        layout.addWidget(hint)
        self.tabs = SegmentedGroup(ENGINES)
        layout.addWidget(self.tabs)
        yield
        self.tabs.currentIndexChanged.connect(lambda index: self.set_engine('paddleocr' if index else 'tesseract'))
        section = content_section(layout, OcrModelsTexts.tr("Language models"), expand=True)
        model_layout = section.content
        yield
        filters = Form()
        model_layout.addWidget(filters)
        self.search = TextField()
        yield
        self.search.setPlaceholderText(OcrModelsTexts.tr("Search languages or models"))
        self.search.setAccessibleName(OcrModelsTexts.tr("Search language models"))
        self.filter = Choice()
        yield
        for caption, value in ((OcrModelsTexts.tr("All languages"), 'all'), (OcrModelsTexts.tr("Installed languages"), 'installed'),
                               (OcrModelsTexts.tr("Languages not installed"), 'missing')):
            self.filter.addItem(caption, value)
        filters.add_row(OcrModelsTexts.tr("Search"), self.search, self.filter)
        self.model = LanguageModel(self)
        yield
        self.proxy = LanguageProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table = Table(fill=0, key='ocr-models')
        yield
        self.table.setModel(self.proxy)
        model_layout.addWidget(self.table, 1)
        self.empty = EmptyState(OcrModelsTexts.tr("No language models"), OcrModelsTexts.tr("The selection contains no matching models."), icon='text-view')
        yield
        model_layout.addWidget(self.empty, 1)
        self.proxy.modelReset.connect(self.update_empty)
        self.proxy.layoutChanged.connect(self.update_empty)
        yield
        self.proxy.rowsInserted.connect(self.update_empty)
        self.proxy.rowsRemoved.connect(self.update_empty)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        yield
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.action_delegate = ActionDelegate(self.table, lambda index: (index.data() or '', 'danger' if danger_action(index) else 'plain' if not str(index.data() or '') or not self.table.property('modelActionsEnabled') else 'action'))
        yield
        self.action_delegate.triggered.connect(self.row_action)
        self.plain_delegate = KitDelegate(self.table)
        self.table.setItemDelegateForColumn(2, self.action_delegate)
        yield
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        details = Section(OcrModelsTexts.tr("Selected models"))
        yield
        layout.addWidget(details)
        self.selection_details = PathLabel('', wrap=True)
        details.add(self.selection_details)
        yield
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.show_selection())
        self.search.textChanged.connect(self.refilter)
        self.filter.currentIndexChanged.connect(self.refilter)
        yield
        self.package_languages = Button()
        self.package_languages.setText(OcrModelsTexts.tr("Show included languages"))
        self.package_languages.setCheckable(True)
        yield
        self.package_languages.hide()
        layout.addWidget(self.package_languages)
        self.package_details = TextView()
        yield
        self.package_details.setMaximumHeight(fm.lineSpacing() * 6)
        self.package_details.hide()
        layout.addWidget(self.package_details)
        yield
        self.package_languages.toggled.connect(self.package_details.setVisible)
        self.foundations = QLabel(OcrModelsTexts.tr("PaddleOCR building blocks: detector and orientation. They are only removed together with PaddleOCR."))
        self.foundations.setWordWrap(True)
        yield
        layout.addWidget(self.foundations)
        self.status_banner = Banner(kind='info', text='')
        self.status = self.status_banner.text
        yield
        layout.addWidget(self.status_banner)
        self.loading = ProgressBar()
        self.loading.setRange(0, 0)
        yield
        self.loading.hide()
        layout.addWidget(self.loading)
        self.install = Button(OcrModelsTexts.tr("Install selected"), primary=True)
        yield
        self.install.clicked.connect(self.install_selected)
        self.close_button = Button(OcrModelsTexts.tr("Close"))
        self.close_button.clicked.connect(self.reject)
        yield
        layout.addWidget(ButtonRow([self.close_button, self.install]))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.language_menu)
        yield
        window.tool_updates.changed.connect(self.refresh)
        self.set_engine(key)
        yield
        yield

    def restore_focus(self,*args):
        parent=self.parentWidget()
        if parent is not None and isValid(parent) and parent.isVisible():parent.raise_();parent.activateWindow();parent.setFocus()

    def signature(self):return repr(self.window.tool_updates.states[self.key])+repr(self.window.tool_updates.binding(self.key))
    def display_rows(self,rows):
        from ..ocr.model_inventory import packages
        return packages(rows) if self.key=='paddleocr' else rows
    def set_engine(self,key):
        if not self._build_complete and not self._building_contents:self.finish_contents()
        self._generation+=1;self._pending=False
        self.key='tesseract' if key=='ocrmypdf' else key
        self.tabs.blockSignals(True);self.tabs.setCurrentIndex(1 if self.key=='paddleocr' else 0);self.tabs.blockSignals(False)
        self.foundations.setVisible(self.key=='paddleocr')
        self.package_languages.setChecked(False);self.package_details.hide()
        self.model.set_engine(self.key)
        self.table.setItemDelegateForColumn(2,self.action_delegate if self.model.action_column==2 else self.plain_delegate)
        if self.model.action_column==3:self.table.setItemDelegateForColumn(3,self.action_delegate)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(self.model.action_column,QHeaderView.ResizeMode.Interactive)
        self.table.column_layout().fixed[self.model.action_column]=ActionDelegate.width_for(self.table,action_text('remove_package'))
        self._signature=None;self.model.set_rows(self.display_rows(self.window.tool_updates.model_inventories.get(self.key,())))
        self.show_selection();self.refresh()
    def update_empty(self,*args):
        loading=self._pending or self.key in self.window.tool_updates.active if hasattr(self,'key') else True
        populated=bool(self.proxy.rowCount());self.table.setVisible(populated or loading);self.empty.setVisible(not populated and not loading)

    def refresh(self):
        self.update_empty()
        active=self.key in self.window.tool_updates.active
        self.loading.setVisible(active or self._pending)
        self.table.setProperty('modelActionsEnabled',not active and not self._pending)
        self.table.viewport().update()
        set_enabled(self.install, not active and not self._pending, OcrModelsTexts.tr("The model inventory is being loaded or changed."))
        if active and not self._pending:self.status.setText(OcrModelsTexts.tr("%1 · The task continues after the window is closed.").replace('%1',status_text(self.window.tool_updates.states[self.key])))
        if self._pending or active or self._signature==self.signature():return
        self._pending=True;self.loading.show();self.status.setText(OcrModelsTexts.tr("Checking · Reading language files and their origin."))
        set_enabled(self.install,False,OcrModelsTexts.tr("The model inventory is being loaded."))
        generation=self._generation;key=self.key
        def ready(rows,error=''):
            if not isValid(self) or generation!=self._generation:return
            self.model.set_rows(self.display_rows(rows));self.refilter()
            self.schedule_proof(rows)
            summary=(OcrModelsTexts.tr("%n package(s) · %1 installed or recognized.","",len(self.model.rows)) if self.key=='paddleocr'
                     else OcrModelsTexts.tr("%n language(s) · %1 installed or recognized.","",len(self.model.rows)))
            self.status.setText(error or summary.replace('%1',str(sum(r.installed for r in self.model.rows))))
        def finished():
            if not isValid(self) or generation!=self._generation:return
            self._pending=False;self._signature=self.signature();self.refresh()
        identifier=self.window.tool_updates.inventory_models(key,ready)
        if identifier is not None:self.window.tool_updates.jobs[identifier].signals.finished.connect(lambda _:finished())
        else:self._pending=False;self._signature=self.signature();self.loading.hide();self.refresh()
    def show_selection(self):
        rows=self.selected()
        version=self.window.tool_updates.states[self.key].version or OcrModelsTexts.tr("Not confirmed")
        def describe(row):
            parts=[row.name+': '+row.origin,OcrModelsTexts.tr("Version: %1").replace('%1',version)]
            if row.version:parts.append(OcrModelsTexts.tr("Model commit: %1").replace('%1',row.version[:12]))
            return ' · '.join(parts+[value for value in (row.path,row.error) if value])
        self.selection_details.setText('\n'.join(describe(row) for row in rows[:3]))
        selected=rows[0] if len(rows)==1 else None
        expanded=bool(selected and selected.languages)
        self.package_languages.setVisible(expanded)
        self.package_details.setVisible(expanded and self.package_languages.isChecked())
        self.package_details.setPlainText(', '.join(name for code,name in selected.languages) if expanded else '')
    def refilter(self,*args):
        self.proxy.set_filter(self.search.text(),self.filter.currentData());self.update_empty()
    def reload_inventory(self):self._signature=None;self.refresh()
    def selected(self):return [self.model.rows[self.proxy.mapToSource(index).row()] for index in self.table.selectionModel().selectedRows()]
    def row_action(self,index):
        if index.column()!=self.model.action_column or self._pending or self.key in self.window.tool_updates.active:return
        item=self.model.rows[self.proxy.mapToSource(index).row()]
        if item.system_missing:self.window.tool_updates.install_languages('',import_system=True)
        elif item.action_key=='repair':self.install_rows([item],repair=True)
        elif (not item.installed and item.installable) or item.action_key=='setup':self.install_rows([item])
        elif item.installed and item.managed:self.remove_row(item)
        else:self.status.setText(OcrModelsTexts.tr("%1. No automatic removal or overwriting.").replace('%1',item.origin))
    def install_selected(self):self.install_rows([r for r in self.selected() if not r.installed and r.installable])
    def install_rows(self,rows,*,repair=False):
        if not rows:return
        text=OcrModelsTexts.tr("Install these models: %1. Default OCR languages stay unchanged. Existing foreign files are not overwritten.").replace('%1',', '.join(r.name for r in rows))
        if self.key=='paddleocr':
            text+=' '+OcrModelsTexts.tr("Affected model families: %1. The detector and orientation model are shared.").replace('%1',', '.join(dict.fromkeys(r.family for r in rows)))
        if MessageBox.question(self,OcrModelsTexts.tr("Install language models"),text,MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)!=MessageBox.StandardButton.Yes:return
        if self.key=='paddleocr':self.window.tool_updates.install_families(tuple(dict.fromkeys(r.family for r in rows)))
        else:self.window.tool_updates.install_languages('+'.join(r.code for r in rows),repair=repair)
    def remove_row(self,row):
        from ..ocr.paddle_families import FAMILIES
        from ..ocr.language_names import language_name
        affected=row.languages or tuple((code,language_name(code,code)) for code,_ in FAMILIES[row.family].languages) if row.shared else ((row.code,row.name),)
        names=', '.join(name for code,name in affected)
        text=(OcrModelsTexts.tr("Remove package %1? The building blocks and PaddleOCR are kept.").replace('%1',names) if row.shared else
              OcrModelsTexts.tr("Remove the model for %1?").replace('%1',row.name))
        chosen=set(self.window.config.ocr_languages.split('+'))
        if any(code in chosen for code,name in affected):
            text+=' '+OcrModelsTexts.tr("Contains currently selected OCR languages. They may not be available afterwards.")
        # Inventories of earlier releases mark a copied model only in its German origin text.
        if row.copied or LEGACY_COPIED_MODEL in row.origin:text+=' '+OcrModelsTexts.tr("The original file stays in the system folder.")
        if MessageBox.question(self,OcrModelsTexts.tr("Remove package") if row.shared else OcrModelsTexts.tr("Remove language model"),text,
                MessageBox.StandardButton.Yes|MessageBox.StandardButton.No,MessageBox.StandardButton.No)==MessageBox.StandardButton.Yes:
            self.window.tool_updates.remove_language(self.key,row.family if row.shared else row.code)
    def check_selected(self):
        rows=[r for r in self.selected() if r.installed]
        if not rows:return
        self.window.tool_updates.check_languages(self.key,list(dict.fromkeys(code for row in rows for code,name in (row.languages or ((row.code,row.name),)))))

    def schedule_proof(self,rows):
        if self.key!='tesseract':return
        chosen=set(self.window.config.ocr_languages.split('+'))
        codes=tuple(sorted(row.code for row in rows if row.code in chosen and row.installed and not row.ready))
        token=(repr(self.window.tool_updates.binding('tesseract')),self.window.tool_updates.states['tesseract'].version,tuple((row.code,row.path) for row in rows if row.code in codes),codes)
        if not codes or token in self._auto_checked:return
        self._auto_checked.add(token)
        QTimer.singleShot(0,lambda:self.window.tool_updates.check_languages('tesseract',list(codes)) if isValid(self) else None)

    def language_menu(self,position):
        index=self.table.indexAt(position)
        if not index.isValid() or self._pending or self.key in self.window.tool_updates.active:return
        item=self.model.rows[self.proxy.mapToSource(index).row()]
        if not item.installed:return
        from PySide6.QtWidgets import QMenu
        menu=QMenu(self);action=menu.addAction(OcrModelsTexts.tr("Check language"))
        action.triggered.connect(lambda:self.window.tool_updates.check_languages(self.key,[code for code,name in (item.languages or ((item.code,item.name),))]))
        menu.exec(self.table.viewport().mapToGlobal(position))
