"""Incremental construction of the PDF workspace; the dialog owns its state."""
from PySide6.QtCore import QObject

from .pdf_audit_dialog import (
    AuditCache, AuditModel, AuditProxy, Button, CheckBox, Choice, FILE_COLUMN, KitButtonRow, KitForm, ListWidget, MARK_COLUMN, OcrStack, PROTECTION_COLUMN, ProgressBar, QAbstractItemView, QHBoxLayout, QLabel, QMenuBar, QSizePolicy, QTableView, QTimer, QVBoxLayout, QWidget, Qt, Reason, Segmented, Splitter, StepCard, Table, set_enabled, set_margins, tokens
)


# Keys of stored splitter sizes and the start button icon, not display texts.
RESULT_HEIGHT_KEY = 'audit/result-height-handle'
RESULT_SPLIT_KEY = 'pdf_audit_dialog/PdfAuditDialog/__init__/result_splitter'
CHECK_ICON = 'search'


class AuditBuildTexts(QObject):
    pass


def build_sources(self, settings, files):
    """Step 1: folders to check."""
    from .flow_layout import FlowLayout
    hint = QLabel(AuditBuildTexts.tr("Choose folders for the PDF check. Online placeholders and linked folders are not read automatically."))
    yield
    hint.setWordWrap(True)
    yield
    files.addWidget(hint)
    yield
    self.roots = ListWidget()
    yield
    self.roots.setMinimumHeight(70)
    yield
    self.roots.setMaximumHeight(180)
    yield
    for root in settings.value("pdf_roots", [], type=list):
        self.roots.addItem(root)
    yield
    files.addWidget(self.roots)
    yield
    row = FlowLayout(spacing=6)
    yield
    self.add = Button(AuditBuildTexts.tr("Add folder"))
    yield
    self.remove = Button(AuditBuildTexts.tr("Remove folder"))
    yield
    self.add.clicked.connect(self.choose_root)
    yield
    self.remove.clicked.connect(lambda: self.roots.takeItem(self.roots.currentRow()))
    yield
    row.addWidget(self.add)
    yield
    row.addWidget(self.remove)
    yield
    files.addLayout(row);source_buttons=row
    yield
    self.smb = CheckBox(AuditBuildTexts.tr("Explicitly include SMB files in the check"))
    yield
    self.smb.setToolTip(AuditBuildTexts.tr("Reads network files one after the other; can transfer complete PDF files."))
    yield
    files.addWidget(self.smb)
    yield
    cache_hint = QLabel(AuditBuildTexts.tr(
        "Check results are saved locally, without document text or passwords. A new check reuses unchanged single checks. The last saved state can also be opened without reading the PDFs again. Up to 25,000 results / 32 MiB are saved; CSV exports the whole list."))
    yield
    cache_hint.setWordWrap(True)
    yield
    cache_hint.setText(AuditBuildTexts.tr("Check states are saved locally · up to 25,000 results"))
    yield
    cache_hint.setToolTip(AuditBuildTexts.tr("Without document text or passwords. Loading the last check reads no PDF files. Saved results can be outdated; CSV exports the whole current list."))
    yield
    files.addWidget(cache_hint)
    yield
    row = FlowLayout(spacing=6)
    yield
    from .kit import SplitButton
    from PySide6.QtWidgets import QMenu
    options = QMenu(self)
    options.addAction(AuditBuildTexts.tr("Check PDFs"), self.begin)
    options.addAction(AuditBuildTexts.tr("Check thoroughly (slower)"), lambda: self.auditScan.begin_thorough())
    self.start = SplitButton(CHECK_ICON, AuditBuildTexts.tr("Check PDFs"), options, primary=True)
    yield
    row.addWidget(self.start)
    yield
    files.addLayout(row)
    yield

    source_buttons.removeWidget(self.add);source_buttons.removeWidget(self.remove)
    yield
    files.removeItem(source_buttons);source_buttons.deleteLater()
    yield
    files.removeWidget(self.smb);files.removeWidget(cache_hint)
    yield
    row.removeWidget(self.start);files.removeItem(row);row.deleteLater()
    yield
    row=FlowLayout(spacing=6)
    yield
    for widget in (self.add,self.remove,self.smb,cache_hint,self.start):row.addWidget(widget)
    yield
    files.addLayout(row)
    yield


def build_results(self, results):
    """Step 2: list of the checked files with its preview."""
    from .kit import ScrollPane
    self.result_count = self.sections[1].summary_label
    yield
    self.result_count.setText(AuditBuildTexts.tr("No check results yet"))
    yield
    self.model = AuditModel(self)
    yield
    self.proxy = AuditProxy(self)
    yield
    self.proxy.setSourceModel(self.model)
    yield
    from .deferred import submit
    def read_preferences(cancelled):
        cache=AuditCache(self.cache_path)
        try:return cache.load_marks(),cache.load_ocr()
        finally:cache.close()
    def preferences(result):
        marks,ocr=result
        self.model.marks={**marks,**self.model.marks}
        self.model.ocr_results={**ocr,**self.model.ocr_results}
        if self._build_complete:self.show_details()
    submit(self,'audit_preferences',read_preferences,preferences)
    yield
    self.model.page_mode=self.config.ocr_default_mode
    yield
    self.model.marks_changed.connect(self.save_marks)
    yield
    self.table = Table(fill=FILE_COLUMN,key='pdf-audit');self.table.setProperty('ownHeaderMenu',True);self.table.setProperty('fillColumn',FILE_COLUMN)
    yield
    self.table.setModel(self.proxy)
    yield
    self.table.setWordWrap(False)
    yield
    self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    yield
    from .pdf_audit_marks import MarkHeader,MarkInput
    self.table.setHorizontalHeader(MarkHeader(self.table))
    yield
    self.mark_input=MarkInput(self)
    yield
    self.table.setSortingEnabled(True)
    yield
    self.table.sortByColumn(FILE_COLUMN,Qt.SortOrder.AscendingOrder)
    yield
    self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    yield
    self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
    yield
    self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    yield
    self.mark_all=Button(AuditBuildTexts.tr("Mark all shown"))
    self.mark_all.clicked.connect(lambda:self.mark_visible(True))
    self.mark_selected=Button(AuditBuildTexts.tr("Mark selected"))
    self.mark_selected.clicked.connect(lambda:self.mark_selection(True))
    self.unmark=Button(AuditBuildTexts.tr("Remove mark"))
    self.unmark.clicked.connect(lambda:self.mark_selection(False))
    yield
    from .pdf_audit_run_results import RunResults
    self.run_results=RunResults(self,deferred=True)
    yield from self.run_results.build_steps()
    yield
    self.mark_row=self.run_results.tabs
    self.mark_scroller = ScrollPane(self.mark_row, horizontal=True)
    self.mark_scroller.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    self.mark_scroller.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    self.mark_scroller.horizontalScrollBar().rangeChanged.connect(self.fit_mark_row)
    yield
    self.fit_mark_row()
    yield
    results.addWidget(self.run_results.banner)
    results.addWidget(self.mark_scroller)
    yield
    self.result_splitter=Splitter(RESULT_SPLIT_KEY, orientation=Qt.Orientation.Horizontal,parent=results.parentWidget())
    yield
    self.result_splitter.setProperty('ownState',True)
    yield
    self.result_splitter.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Ignored)
    yield
    self.result_splitter.addWidget(self.mark_row.stack)
    yield
    from .pdf_audit_preview import AuditPreview
    self.page_preview=AuditPreview(self,deferred=True,parent=self.result_splitter)
    yield from self.page_preview.build_steps()
    yield
    view_menu = self.preview_menu_bar.addMenu(AuditBuildTexts.tr("View"))
    self.view_menu = view_menu
    self.preview_action = view_menu.addAction(AuditBuildTexts.tr("Preview"))
    self.preview_action.setCheckable(True)
    view_menu.addSeparator()
    toolbar_menu = view_menu.addMenu(self.page_preview.preview.tools.groups_menu)
    self.preview_action.toggled.connect(toolbar_menu.setEnabled)
    yield
    pane = self.page_preview.preview
    for table in (self.table, self.run_results.table, self.page_preview.pages):
        table.horizontalHeader().setFixedHeight(pane.pane_header.height() + pane.layout().spacing() - table.frameWidth())
    self.table.setMinimumHeight(self.result_table_minimum_height())
    self.result_splitter.addWidget(self.page_preview)
    yield
    self.result_splitter.setStretchFactor(0,3);self.result_splitter.setStretchFactor(1,2)
    yield
    from .splitter_migration import migrate_splitter
    self.result_splitter.settings=self.settings
    yield
    migrate_splitter(self.settings,'pdf_preview_splitter',self.result_splitter)
    yield
    self.result_splitter.set_default_sizes([640,440])
    self.page_preview.configure_visibility(self.result_splitter, self.preview_action)
    toolbar_menu.setEnabled(self.preview_action.isChecked())
    yield
    results.addWidget(self.result_splitter,1)
    yield


def build_ocr(self, ocr):
    """Step 3: options and start of the recognition; returns the layout of its fields and the filing card."""
    from .flow_layout import FlowLayout
    # Attach the large OCR branch to its final stack before adding fields.
    from .theme import Section
    self.ocr_stack=OcrStack(ocr.parentWidget());ocr.addWidget(self.ocr_stack)
    yield
    self.internal_ocr=QWidget(self.ocr_stack);self.ocr_stack.addWidget(self.internal_ocr)
    internal=QVBoxLayout(self.internal_ocr);set_margins(internal,'flat')
    controls_row=QHBoxLayout();internal.addLayout(controls_row)
    self.ocr_controls=QWidget(self.internal_ocr);controls_row.addWidget(self.ocr_controls,1)
    card=Section(AuditBuildTexts.tr("Filing"),parent=self.internal_ocr);controls_row.addWidget(card,1)
    yield
    controls_layout=QVBoxLayout(self.ocr_controls);controls_layout.setContentsMargins(0,0,0,0);form=KitForm();controls_layout.addWidget(form)
    yield
    from .ocr_languages import OcrLanguages
    self.ocr_language=OcrLanguages(self.config.ocr_languages,parent=form,engine=self.config.ocr_engine)
    self.ocr_language.setAccessibleName(AuditBuildTexts.tr("OCR languages"))
    yield
    from ..ocr.engines import CHOICES
    self.ocr_engine=Choice()
    yield
    self.ocr_engine.addItem(AuditBuildTexts.tr("Use default"),None)
    yield
    for label,value in CHOICES:self.ocr_engine.addItem(label,value)
    yield
    self.ocr_engine.currentIndexChanged.connect(self.refresh_ocr_languages)
    yield
    if self.tool_updates is not None:
        self.tool_updates.changed.connect(self.refresh_ocr_languages)
    yield
    self.refresh_ocr_languages()
    yield
    if hasattr(self.parentWidget(),'tool_updates'):
        self.ocr_language.proof_requested.connect(lambda code:self.parentWidget().tool_updates.language_selected(self.ocr_engine.currentData() or self.config.ocr_engine,code))
    yield
    form.add_row(AuditBuildTexts.tr("OCR engine"),self.ocr_engine)
    yield
    self.ocr_mode = Choice()
    yield
    for label,value in ((AuditBuildTexts.tr("Add to marked pages"),"auto"),(AuditBuildTexts.tr("Recognize existing OCR again"),"redo")):
        self.ocr_mode.addItem(label, value)
    yield
    self.ocr_mode.setCurrentIndex(self.ocr_mode.findData('redo' if self.config.ocr_default_mode=='redo' else 'auto'))
    yield
    from ..ocr.options import mode_help
    self.ocr_mode.currentIndexChanged.connect(lambda unused:self.ocr_mode.setToolTip(mode_help(self.ocr_mode.currentData())))
    yield
    self.ocr_mode.setToolTip(mode_help(self.ocr_mode.currentData()))
    yield
    self.ocr_destination = Choice()
    yield
    self.ocr_destination.addItem(AuditBuildTexts.tr("OCR copy"), False)
    yield
    self.ocr_destination.addItem(AuditBuildTexts.tr("Replace original"), True)
    yield
    form.add_row(AuditBuildTexts.tr("OCR languages"), self.ocr_language)
    yield
    # hidden-adapter: Boolean target adapter for existing job signals; the shared filing form is what is visible.
    self.ocr_destination.setParent(self);self.ocr_destination.hide()
    yield
    self.ocr_mode.setToolTip(AuditBuildTexts.tr("Recognize existing OCR again: the text layer is renewed. When replacing, the original is kept in the recycle bin or as a .bak backup next to the file."))
    yield
    self.recycle_original=QLabel(AuditBuildTexts.tr("Backup: recycle bin"))
    yield
    self.recycle_reason=QLabel();self.recycle_reason.setWordWrap(True)
    yield
    # hidden-adapter: Existing result updates write these labels; the filing form shows the backup sentence.
    self.recycle_original.setParent(self);self.recycle_original.hide();self.recycle_reason.setParent(self);self.recycle_reason.hide()
    yield
    self.ocr_mode._form_help=form.add_row(AuditBuildTexts.tr("Text layer"),self.ocr_mode,help_text=mode_help(self.ocr_mode.currentData())).help
    yield
    self.ocr_rotate=CheckBox(AuditBuildTexts.tr("Page orientation"));self.ocr_rotate.setChecked(self.config.ocr_rotate_pages)
    yield
    self.ocr_deskew=CheckBox(AuditBuildTexts.tr("Skew"));self.ocr_deskew.setChecked(self.config.ocr_deskew)
    yield
    self.ocr_pdfa=CheckBox(AuditBuildTexts.tr("PDF/A"));self.ocr_pdfa.setChecked(self.config.ocr_pdfa)
    yield
    options=QWidget();option_layout=QVBoxLayout(options);set_margins(option_layout,'flat')
    yield
    option_row=FlowLayout()
    yield
    for control in (self.ocr_rotate,self.ocr_deskew,self.ocr_pdfa):option_row.addWidget(control)
    yield
    option_layout.addLayout(option_row)
    yield
    help_row=QHBoxLayout();option_layout.addLayout(help_row)
    yield
    self.pdfa_reason=Reason((self.ocr_pdfa,));help_row.addWidget(self.pdfa_reason,1)
    yield
    self.ghostscript_link=Button(AuditBuildTexts.tr("Set up Ghostscript"));self.ghostscript_link.clicked.connect(self.setup_ghostscript)
    yield
    help_row.addWidget(self.ghostscript_link)
    yield
    form.add_row(AuditBuildTexts.tr("Processing"),options)
    yield
    for control in (self.ocr_rotate,self.ocr_deskew,self.ocr_pdfa):control.toggled.connect(self.refresh_option_summary)
    yield
    yield
    self.ocr_options=QLabel();self.ocr_options.setWordWrap(True);internal.addWidget(self.ocr_options)
    yield
    self.ocr_options.setTextFormat(Qt.TextFormat.RichText);self.ocr_options.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse|Qt.TextInteractionFlag.TextSelectableByMouse)
    yield
    self.ocr_options.linkActivated.connect(lambda unused:self.open_processing_settings())
    yield
    self.ocr_engine.currentIndexChanged.connect(self.refresh_option_summary)
    yield
    self.refresh_option_summary()
    yield

    self.ocr_button = Button(AuditBuildTexts.tr("Process marked PDFs with OCR …"))
    yield
    self.ocr_button.set_primary(True);self.ocr_button.setProperty("workflowPrimary",True)
    yield
    self.ocr_button.clicked.connect(self.begin_ocr)
    yield
    self.ocr_start_row = KitButtonRow([self.ocr_button])
    ocr.addWidget(self.ocr_start_row)
    yield
    self.ocr_probe = Button(AuditBuildTexts.tr("Check programs"))
    yield
    self.ocr_probe.clicked.connect(lambda: self.begin_ocr(probe_only=True))
    yield
    self.ocr_setup = Button(AuditBuildTexts.tr("Setup …"))
    yield
    self.ocr_setup.clicked.connect(self.setup_ocr)
    yield
    row = FlowLayout(spacing=6)
    yield
    row.addWidget(self.ocr_probe)
    yield
    row.addWidget(self.ocr_setup)
    yield
    ocr.addLayout(row)
    yield
    return internal, card


def build_file_actions(self):
    """Actions that section headers and context menus show."""
    self.clear = Button(AuditBuildTexts.tr("Delete saved checks"))
    yield
    self.csv = Button(AuditBuildTexts.tr("Export CSV"))
    yield
    self.open_file = Button(AuditBuildTexts.tr("Open file"))
    yield
    self.open_folder = Button(AuditBuildTexts.tr("Open folder"))
    yield
    self.ocr_output = Button(AuditBuildTexts.tr("Open OCR file"))
    yield
    for button in (self.clear, self.csv, self.open_file, self.open_folder, self.ocr_output):
        # hidden-adapter: Actions move into section headers and context menus; an early parent avoids stray windows.
        button.setParent(self)
        button.hide()
    yield
    self.clear.clicked.connect(self.clear_cache)
    yield
    self.csv.clicked.connect(self.export)
    yield
    self.open_file.clicked.connect(lambda: self.open_selected(False))
    yield
    self.open_folder.clicked.connect(lambda: self.open_selected(True))
    yield
    self.ocr_output.clicked.connect(self.open_ocr)
    yield


def build_progress(self, outer):
    """Progress of the running job below all steps."""
    from .flow_layout import FlowLayout
    row=FlowLayout(spacing=6)
    yield
    self.cancel = Button(AuditBuildTexts.tr("Cancel job"))
    yield
    set_enabled(self.cancel, False, AuditBuildTexts.tr("No job that can be canceled is running."))
    yield
    self.cancel.clicked.connect(self.pause)
    yield
    row.addWidget(self.cancel)
    yield
    outer.addLayout(row)
    yield
    self.progress = ProgressBar(text=True)
    yield
    self.progress.setRange(0, 1)
    yield
    self.progress.setValue(0)
    yield
    self.progress.hide()
    yield
    outer.addWidget(self.progress)
    yield
    self.status = QLabel(AuditBuildTexts.tr("Choose folders and check them, or load the last check."))
    yield
    self.status.setWordWrap(True)
    yield
    outer.addWidget(self.status)
    yield


def build_columns(self):
    """Columns of the list; a saved arrangement wins."""
    header = self.table.horizontalHeader()
    yield
    header.setSectionsMovable(True)
    yield
    for column in range(self.model.columnCount()):self.table.setColumnHidden(column,column>PROTECTION_COLUMN)
    yield
    self.table.verticalHeader().hide()
    yield
    self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    yield
    columns = self.settings.value("pdf_columns_0370")
    yield
    if columns:
        header.restoreState(columns)
    from .pdf_audit_marks import NOTE_COLUMN, OCR_RESULT_COLUMN
    from .kit import ChipDelegate
    self.table.setItemDelegateForColumn(NOTE_COLUMN, ChipDelegate(self.table))
    if not self.settings.value('ocr-result-column-0420', False, type=bool):
        self.table.setColumnHidden(OCR_RESULT_COLUMN, False)
        self.table.setColumnHidden(NOTE_COLUMN, False)
    yield
    from .pdf_audit_marks import AuditColumns
    self.audit_columns=AuditColumns(self,saved=bool(columns))
    self.table.setMinimumWidth(self.audit_columns.readable_width())
    self.page_preview.discard_narrow_result_sizes(self.table.minimumWidth())
    yield
    header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    yield
    header.customContextMenuRequested.connect(lambda point: self.column_menu().exec(header.mapToGlobal(point)))
    yield


def build(self,cache_path,settings,parent,config):
    # AuditState already exists when the shell is returned. Keep the same
    # object if a caller assigns an operation before requesting a control.
    self.setWindowTitle(AuditBuildTexts.tr("PDF check and OCR"))
    yield
    available = self.screen().availableGeometry()
    yield
    self.resize(min(1100, int(available.width() * .95)), min(780, int(available.height() * .95)))
    yield
    outer = QVBoxLayout(self)
    yield
    self.preview_menu_bar=QMenuBar(self);outer.setMenuBar(self.preview_menu_bar)
    yield
    from .kit import ScrollPane
    self.workspace_scroll = ScrollPane()
    # Keep the workspace width stable while showing and docking the preview.
    self.workspace_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
    yield
    self.workspace_scroll.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Ignored)
    yield
    self.workspace = QWidget();content=QVBoxLayout(self.workspace)
    yield
    set_margins(content,'flat');content.setSpacing(tokens.SPACE_M)
    yield
    self.sections=[];pages=[];self._steps_initialized=False
    yield
    for index,title in enumerate((AuditBuildTexts.tr("Select and check PDF files"),AuditBuildTexts.tr("Select check results"),'OCR')):
        section=StepCard(index+1,title,collapsible=True,expanded=True)
        yield
        self.sections.append(section);pages.append(section.content)
        if index==1:
            # Existing kit grip, confined to step 2; no splitter between steps.
            self.result_height_splitter=Splitter(RESULT_HEIGHT_KEY,orientation=Qt.Orientation.Vertical,settings=self.settings)
            self.result_height_splitter.addWidget(section)
            rest=QWidget();rest.setFixedHeight(0);self.result_height_splitter.addWidget(rest)
            self.result_height_splitter.setChildrenCollapsible(False)
            yield
            content.addWidget(self.result_height_splitter)
        else:content.addWidget(section)
        yield
    yield
    content.addStretch()
    yield
    self.workspace_scroll.setWidget(self.workspace);outer.addWidget(self.workspace_scroll,1)
    yield
    self._results_presented = False
    yield
    files, results, ocr = pages
    yield
    yield from build_sources(self, settings, files)
    yield from build_results(self, results)
    internal, card = yield from build_ocr(self, ocr)
    yield from build_file_actions(self)
    yield from build_progress(self, outer)
    self.start.triggered.connect(self.begin)
    yield
    self.table.selectionModel().selectionChanged.connect(self.show_details)
    yield
    self.table.doubleClicked.connect(lambda index: self.open_selected(False) if index.column()!=MARK_COLUMN else None)
    yield
    self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    yield
    self.table.customContextMenuRequested.connect(self.context_menu)
    yield
    yield from build_columns(self)
    from .pdf_audit_filters import AuditFilters
    self.filters=AuditFilters(self);results.insertWidget(0,self.filters)
    yield
    self.filters.rebuild()
    yield
    for button in (self.csv,):
        self.sections[1].actions.addWidget(button);button.show()
    yield
    self.ocr_probe.hide();self.ocr_setup.hide()
    yield
    self.ocr_mode.currentIndexChanged.connect(self.page_mode_changed)
    yield
    self.ocr_mode_explanation=self.ocr_mode._form_help
    yield
    self.ocr_language.manage_requested.connect(lambda key:self.parentWidget().tool_updates.manage_languages(key,parent=self) if hasattr(self.parentWidget(),'tool_updates') else None)
    yield
    self.whole_file_hint=QLabel();self.whole_file_hint.setWordWrap(True);internal.addWidget(self.whole_file_hint)
    yield
    self.ocr_engine.currentIndexChanged.connect(self.show_details)
    yield
    self.ocr_destination.currentIndexChanged.connect(self.show_details)
    yield
    self.ocr_route=Segmented(((AuditBuildTexts.tr("In this app"),'internal'),(AuditBuildTexts.tr("External program"),'external')))
    yield
    ocr.insertWidget(0,self.ocr_route,0,Qt.AlignmentFlag.AlignLeft)
    yield
    ocr.removeWidget(self.ocr_start_row)
    internal.addWidget(self.ocr_start_row)
    yield

    from .ocr_placement import PlacementForm
    self.placement=PlacementForm(self.config,parent=card.body,job=True,deferred=True)
    card.add(self.placement)
    yield from self.placement.build_steps()
    yield
    self.recycle_original.deleteLater();self.recycle_original=self.placement.backup
    yield
    self.placement.changed.connect(self.placement_changed)
    yield
    self.ocr_destination.currentIndexChanged.connect(lambda:self.placement.buttons['replace' if self.ocr_destination.currentData() else 'adjacent'].setChecked(True))
    yield
    self.placement_changed()
    yield
    from .pdf_audit_exchange import ExchangePanel
    self.exchange=ExchangePanel(self,deferred=True,parent=self.ocr_stack)
    self.ocr_stack.addWidget(self.exchange)
    yield from self.exchange.build_steps()
    yield
    self._syncing_placement=False
    yield
    self.placement.changed.connect(lambda:self.sync_placement(self.placement,self.exchange.placement))
    yield
    self.exchange.placement.changed.connect(lambda:self.sync_placement(self.exchange.placement,self.placement))
    yield
    self.ocr_route.currentIndexChanged.connect(self.change_ocr_route)
    yield
    from .pdf_audit_ocr import AuditOcr, AuditOcrControls
    self.current_config = lambda: getattr(self.parent(), 'config', self.config)
    yield
    self.setup_ocr_requested = getattr(self.parent(), 'open_ocr_setup', None)
    yield
    self.tool_updates = getattr(self.parent(), 'tool_updates', None)
    yield
    self.auditOcr = AuditOcr(self._controls(AuditOcrControls), audit_state=self.audit_state)
    from .ocr_recovery import OcrRecovery
    self.ocr_recovery = OcrRecovery(self, self.auditOcr.queue)
    content.insertWidget(0, self.ocr_recovery)
    yield
    from .pdf_audit_scan import AuditScan, AuditScanControls
    self.auditScan = AuditScan(self._controls(AuditScanControls), audit_state=self.audit_state)
    yield
    from .pdf_audit_results import AuditResults, AuditResultsControls
    self.auditResults = AuditResults(self._controls(AuditResultsControls), audit_state=self.audit_state)
    yield
    self.page_mode_changed()
    yield
    self.roots.model().rowsInserted.connect(self.fit_roots);self.roots.model().rowsRemoved.connect(self.fit_roots)
    yield
    self.fit_roots()
    yield
    for index,section in enumerate(self.sections):section.toggled.connect(lambda expanded,index=index:self.step_toggled(index,expanded))
    yield
    self.result_height_handle=self.result_height_splitter.handle(1);self.result_height_handle.installEventFilter(self)
    yield
    self.result_height_handle.setToolTip(AuditBuildTexts.tr("Drag the height of step 2 · Double-click: default"))
    yield
    self._height_drag=None;self.height_scroll_timer=QTimer(self);self.height_scroll_timer.setInterval(30);self.height_scroll_timer.timeout.connect(self.scroll_height_drag)
    yield
    self.workspace_scroll.viewport().installEventFilter(self)
    yield
    self.cancel.hide()
    yield
    self.placement.changed.connect(lambda:QTimer.singleShot(0,self,self.fit_visible_steps))
    yield
    self.exchange.placement.changed.connect(lambda:QTimer.singleShot(0,self,self.fit_visible_steps))
    yield
    self.exchange.method.currentIndexChanged.connect(lambda:QTimer.singleShot(0,self,self.fit_visible_steps))
    yield
    self.show_details()
    yield
    # Measure the texts of each part here, one part per step; opening then finds the sizes ready.
    width=max(1,self.width()-tokens.SPACE_XL*4)
    for part in (*self.ocr_stack.findChildren(StepCard),self.placement,self.exchange,self.internal_ocr,*self.sections):
        part.layout().activate()
        yield
        if part.hasHeightForWidth():part.heightForWidth(width)
        yield
