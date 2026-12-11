"""Incremental construction of the PDF workspace; the dialog owns its state."""
from .pdf_audit_dialog import (
    AuditCache, AuditModel, AuditProxy, Button, ButtonRow, CheckBox, Choice, FILE_COLUMN, KitButtonRow, KitForm, ListWidget, MARK_COLUMN, OcrStack, PROTECTION_COLUMN, ProgressBar, QAbstractItemView, QHBoxLayout, QLabel, QMenuBar, QSizePolicy, QTableView, QTimer, QVBoxLayout, QWidget, Qt, Reason, Segmented, Splitter, StepCard, Table, set_enabled, set_margins, tokens
)


def build(self,cache_path,settings,parent,config):
    # AuditState already exists when the shell is returned. Keep the same
    # object if a caller assigns an operation before requesting a control.
    self.setWindowTitle("PDF-Prüfung und OCR")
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
    for index,title in enumerate(('PDF-Dateien auswählen und prüfen','Prüfergebnisse auswählen','OCR')):
        section=StepCard(index+1,title,collapsible=True,expanded=True)
        self.sections.append(section);pages.append(section.content)
        if index==1:
            # Existing kit grip, confined to step 2; no splitter between steps.
            self.result_height_splitter=Splitter('audit/result-height-handle',orientation=Qt.Orientation.Vertical,settings=self.settings)
            self.result_height_splitter.addWidget(section)
            rest=QWidget();rest.setFixedHeight(0);self.result_height_splitter.addWidget(rest)
            self.result_height_splitter.setChildrenCollapsible(False)
            content.addWidget(self.result_height_splitter)
        else:content.addWidget(section)
    yield
    content.addStretch()
    yield
    self.workspace_scroll.setWidget(self.workspace);outer.addWidget(self.workspace_scroll,1)
    yield
    self._results_presented = False
    yield
    files, results, ocr = pages
    yield
    from .flow_layout import FlowLayout
    hint = QLabel("Ordner für die PDF-Prüfung auswählen. Online-Platzhalter und Verknüpfungsordner werden nicht automatisch gelesen.")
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
    self.add = Button("Ordner hinzufügen")
    yield
    self.remove = Button("Ordner entfernen")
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
    self.smb = CheckBox("SMB-Dateien ausdrücklich mitprüfen")
    yield
    self.smb.setToolTip("Liest Netzwerkdateien nacheinander; kann vollständige PDF-Dateien übertragen.")
    yield
    files.addWidget(self.smb)
    yield
    cache_hint = QLabel("Prüfergebnisse werden lokal gespeichert, ohne Dokumenttext oder Kennwörter. "
                        "Eine neue Prüfung verwendet unveränderte Einzelprüfungen erneut. "
                        "Der letzte gespeicherte Stand lässt sich auch ohne erneutes Lesen der PDFs öffnen. "
                        "Es werden bis zu 25.000 Ergebnisse / 32 MiB gespeichert; CSV exportiert die gesamte Liste.")
    yield
    cache_hint.setWordWrap(True)
    yield
    cache_hint.setText("Prüfstände werden lokal gespeichert · bis zu 25.000 Ergebnisse")
    yield
    cache_hint.setToolTip("Ohne Dokumenttext oder Kennwörter. Letzte Prüfung laden liest keine PDF-Dateien. Gespeicherte Ergebnisse können veraltet sein; CSV exportiert die gesamte aktuelle Liste.")
    yield
    files.addWidget(cache_hint)
    yield
    row = FlowLayout(spacing=6)
    yield
    from .kit import SplitButton
    from PySide6.QtWidgets import QMenu
    options = QMenu(self)
    options.addAction('PDFs prüfen', self.begin)
    options.addAction('Gründlich prüfen (langsamer)', lambda: self.auditScan.begin_thorough())
    self.start = SplitButton('search', 'PDFs prüfen', options, primary=True)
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
    self.result_count = self.sections[1].summary_label
    yield
    self.result_count.setText("Noch keine Prüfergebnisse")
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
    self.mark_all=Button('Alle angezeigten markieren')
    self.mark_all.clicked.connect(lambda:self.mark_visible(True))
    self.mark_selected=Button('Gewählte markieren')
    self.mark_selected.clicked.connect(lambda:self.mark_selection(True))
    self.unmark=Button('Markierung entfernen')
    self.unmark.clicked.connect(lambda:self.mark_selection(False))
    from .pdf_audit_run_results import RunResults
    self.run_results=RunResults(self)
    self.mark_row=self.run_results.tabs
    self.mark_scroller = ScrollPane(self.mark_row, horizontal=True)
    self.mark_scroller.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    self.mark_scroller.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    self.mark_scroller.horizontalScrollBar().rangeChanged.connect(self.fit_mark_row)
    self.fit_mark_row()
    results.addWidget(self.run_results.banner)
    results.addWidget(self.mark_scroller)
    yield
    self.result_splitter=Splitter('pdf_audit_dialog/PdfAuditDialog/__init__/result_splitter', orientation=Qt.Orientation.Horizontal,parent=results.parentWidget())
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
    view_menu = self.preview_menu_bar.addMenu('Ansicht')
    self.view_menu = view_menu
    self.preview_action = view_menu.addAction('Vorschau')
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
    # Attach the large OCR branch to its final stack before adding fields.
    from .theme import Section
    self.ocr_stack=OcrStack(ocr.parentWidget());ocr.addWidget(self.ocr_stack)
    yield
    self.internal_ocr=QWidget(self.ocr_stack);self.ocr_stack.addWidget(self.internal_ocr)
    internal=QVBoxLayout(self.internal_ocr);set_margins(internal,'flat')
    controls_row=QHBoxLayout();internal.addLayout(controls_row)
    self.ocr_controls=QWidget(self.internal_ocr);controls_row.addWidget(self.ocr_controls,1)
    card=Section('Ablage',parent=self.internal_ocr);controls_row.addWidget(card,1)
    yield
    controls_layout=QVBoxLayout(self.ocr_controls);controls_layout.setContentsMargins(0,0,0,0);form=KitForm();controls_layout.addWidget(form)
    yield
    from .ocr_languages import OcrLanguages
    self.ocr_language=OcrLanguages(self.config.ocr_languages,parent=form,engine=self.config.ocr_engine)
    self.ocr_language.setAccessibleName('OCR-Sprachen')
    yield
    from ..ocr.engines import CHOICES
    self.ocr_engine=Choice()
    yield
    self.ocr_engine.addItem("Voreinstellung verwenden",None)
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
    form.add_row("OCR-Engine",self.ocr_engine)
    yield
    self.ocr_mode = Choice()
    yield
    for label,value in (("Markierte Seiten ergänzen","auto"),("Vorhandene OCR neu erkennen","redo")):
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
    self.ocr_destination.addItem("OCR-Kopie", False)
    yield
    self.ocr_destination.addItem("Original ersetzen", True)
    yield
    form.add_row("OCR-Sprachen", self.ocr_language)
    yield
    # hidden-adapter: Boolescher Zieladapter fuer vorhandene Auftragssignale; sichtbar ist das gemeinsame Ablageformular.
    self.ocr_destination.setParent(self);self.ocr_destination.hide()
    yield
    self.ocr_mode.setToolTip('Vorhandene OCR neu erkennen: Die Textebene wird erneuert. Beim Ersetzen bleibt das Original im Papierkorb oder als .bak-Sicherung neben der Datei erhalten.')
    yield
    self.recycle_original=QLabel('Sicherung: Papierkorb')
    yield
    self.recycle_reason=QLabel();self.recycle_reason.setWordWrap(True)
    yield
    # hidden-adapter: Bestehende Ergebnisaktualisierungen schreiben diese Labels; den Sicherungssatz zeigt das Ablageformular.
    self.recycle_original.setParent(self);self.recycle_original.hide();self.recycle_reason.setParent(self);self.recycle_reason.hide()
    yield
    self.ocr_mode._form_help=form.add_row("Textebene",self.ocr_mode,help_text=mode_help(self.ocr_mode.currentData())).help
    yield
    self.ocr_rotate=CheckBox('Seitenausrichtung');self.ocr_rotate.setChecked(self.config.ocr_rotate_pages)
    yield
    self.ocr_deskew=CheckBox('Schräglage');self.ocr_deskew.setChecked(self.config.ocr_deskew)
    yield
    self.ocr_pdfa=CheckBox('PDF/A');self.ocr_pdfa.setChecked(self.config.ocr_pdfa)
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
    self.ghostscript_link=Button('Ghostscript einrichten');self.ghostscript_link.clicked.connect(self.setup_ghostscript)
    yield
    help_row.addWidget(self.ghostscript_link)
    yield
    form.add_row('Verarbeitung',options)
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

    self.ocr_button = Button("Markierte PDFs mit OCR verarbeiten …")
    yield
    self.ocr_button.set_primary(True);self.ocr_button.setProperty("workflowPrimary",True)
    yield
    self.ocr_button.clicked.connect(self.begin_ocr)
    yield
    self.ocr_start_row = KitButtonRow([self.ocr_button])
    ocr.addWidget(self.ocr_start_row)
    yield
    self.ocr_probe = Button("Programme prüfen")
    yield
    self.ocr_probe.clicked.connect(lambda: self.begin_ocr(probe_only=True))
    yield
    self.ocr_setup = Button("Einrichtung …")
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

    self.clear = Button("Gespeicherte Prüfungen löschen")
    yield
    self.csv = Button("CSV exportieren")
    yield
    self.open_file = Button("Datei öffnen")
    yield
    self.open_folder = Button("Ordner öffnen")
    yield
    self.ocr_output = Button("OCR-Datei öffnen")
    yield
    for button in (self.clear, self.csv, self.open_file, self.open_folder, self.ocr_output):
        # hidden-adapter: Aktionen werden in Abschnittsköpfe und Kontextmenüs einsortiert; frühe Elternzuordnung verhindert elternlose Fenster.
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
    row=FlowLayout(spacing=6)
    yield
    self.cancel = Button("Auftrag abbrechen")
    yield
    set_enabled(self.cancel, False, 'Es läuft kein abbrechbarer Auftrag.')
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
    self.status = QLabel("Ordner wählen und prüfen oder die letzte Prüfung laden.")
    yield
    self.status.setWordWrap(True)
    yield
    outer.addWidget(self.status)
    yield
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
    self.ocr_route=Segmented((('In dieser App','internal'),('Externes Programm','external')))
    yield
    ocr.insertWidget(0,self.ocr_route,0,Qt.AlignmentFlag.AlignLeft)
    yield
    ocr.removeWidget(self.ocr_start_row)
    internal.addWidget(self.ocr_start_row)
    yield

    from .theme import Section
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
    self.result_height_handle.setToolTip('Höhe von Schritt 2 ziehen · Doppelklick: Standard')
    yield
    self._height_drag=None;self.height_scroll_timer=QTimer(self);self.height_scroll_timer.setInterval(30);self.height_scroll_timer.timeout.connect(self.scroll_height_drag)
    yield
    self.workspace_scroll.viewport().installEventFilter(self)
    yield
    self.cancel.hide()
    yield
    self.placement.changed.connect(lambda:QTimer.singleShot(0,self,self.fit_steps))
    yield
    self.exchange.placement.changed.connect(lambda:QTimer.singleShot(0,self,self.fit_steps))
    yield
    self.exchange.method.currentIndexChanged.connect(lambda:QTimer.singleShot(0,self,self.fit_steps))
    yield
    self.show_details()
    yield
