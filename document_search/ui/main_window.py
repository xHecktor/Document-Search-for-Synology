from .main.window_exports import window_exports
from .main.exports import forward
from .main.search_preload import schedule_initial_window_tasks

from .theme import apply_theme, set_margins, set_spacing
from .kit import PaneHeader, StatusDot

from .activity import timed_ui
from .latency import record_first_paint
from PySide6.QtCore import Qt, QThreadPool, QTimer, QSettings, QModelIndex, QObject
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMainWindow, QVBoxLayout, QWidget, QStyle, QSizePolicy

from ..errors import SearchError
from ..search.service import DocumentService
from .. import updates
from .. import __version__, diagnostics
from .dialogs import SettingsDialog
from .results_model import ResultsModel, SORT_ROLE, ResultsProxy
from ..search.result_filters import ResultFilters
from ..search.coordinator import SearchCoordinator
from ..config.saved_searches import SavedSearches


class MainWindowTexts(QObject):
    pass


@window_exports
class MainWindow(QMainWindow):

    def __init__(
        self,
        config,
        settings_store,
        *,
        service=None,
        service_factory=DocumentService,
        demo=False,
        auto_check_updates=False,
        auto_check_tools=False,
        check_session_on_start=False,
        update_checker=updates.check_update_details,
        tool_catalog=None,
        layout_settings=None,
        initial_screen_area=None,
    ):
        super().__init__()
        self._filters_scheduled=False
        from .theme import apply_colors
        apply_colors(self)
        self.started_language_preference = config.ui_language
        from .main.state import FilterState,QueryState,PreviewState,SearchProgress,ResultState,LegacyServices
        self._filter_state=FilterState()
        self._query_state=QueryState()
        self._preview_state=PreviewState()
        self._search_progress=SearchProgress()
        self._result_state=ResultState()
        self._legacy_services=LegacyServices()
        from .main.runtime import Runtime
        from .main.tasks import TaskBus
        from .main.dialogs import Dialogs
        from .main.tools import ToolState
        self._tasks=TaskBus(QThreadPool(self))
        self._dialogs=Dialogs()
        self._tool_state=ToolState(update_checker)
        self._tasks.completed.connect(self.completed)
        self._tasks.failed.connect(self.failed)
        self._tasks.finished.connect(self.finished)
        self._runtime=Runtime(config,settings_store,service or service_factory(config),service_factory,demo)
        from .main.window_status import WindowStatus, WindowStatusControls
        self.windowStatus = WindowStatus(self._controls(WindowStatusControls), progress=self._search_progress, runtime=self._runtime, tasks=self._tasks, tool_state=self._tool_state, dialogs=self._dialogs)
        from ..search.related_terms import TermsStore,Thesaurus
        self._runtime.related=TermsStore(settings_store.path.with_name('related-terms.json'),config)
        self._runtime.dictionary=Thesaurus.for_installation(settings_store.path.with_name('OpenThesaurus.txt'), config, background=True)
        self.search_state = SearchCoordinator()
        self.pending_filters = ResultFilters()
        self.setWindowTitle(
            ((MainWindowTexts.tr("Document Search for Synology %1 · Demo")
             if demo else MainWindowTexts.tr("Document Search for Synology %1")).replace("%1", __version__))
        )
        screen = QApplication.primaryScreen()
        available = initial_screen_area if initial_screen_area is not None else (screen.availableGeometry() if screen else None)
        wide_screen = bool(available and available.width() >= 1500)
        self.resize(
            min(1440, int(available.width() * 0.9)) if available else 1440,
            min(900, int(available.height() * 0.9)) if available else 900,
        )
        self._default_window_size = self.size()
        self.preview_position_actions = {}
        self.pool.setMaxThreadCount(4)
        self.reauth_pending = False
        self.layout_settings = layout_settings if layout_settings is not None else QSettings(
            str(settings_store.path.with_name("layout.ini")), QSettings.Format.IniFormat
        )
        from .layout_migration import initialize_layout
        initialize_layout(self.layout_settings)
        from dataclasses import replace
        self.config=replace(self.config,directories_first=self.layout_settings.value('directories_first',config.directories_first,type=bool))
        self.service.config=self.config
        geometry = self.layout_settings.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        default_position, default_visible = self.initial_preview_layout(self.width(), self.height())
        self.preview_position = self.layout_settings.value("preview_position", config.preview_default if config.preview_default != "auto" else default_position)
        if self.preview_position not in {"bottom", "right"}:
            self.preview_position = default_position
        preview_visible = self.layout_settings.value("preview_visible", default_visible, type=bool)
        self._initial_preview_pending = True
        self._initial_preview_position_auto = config.preview_default == "auto" and not self.layout_settings.contains("preview_position")
        self._initial_preview_visibility_auto = not self.layout_settings.contains("preview_visible")
        self._initial_preview_position = self.preview_position
        self._initial_preview_visible = preview_visible
        self.compact_controls = self.width() < 1100
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        set_spacing(layout, compact=False)
        set_margins(layout, 'row')
        from .main.header_view import header_widgets,HeaderActions,HeaderWidgets
        header=header_widgets(self,self._runtime,self.preview_position,preview_visible,self.compact_controls,demo,HeaderActions(
            edit_settings=self.edit_settings,
            login=self.login,
            open_nas_check=self.open_nas_check,
            manage_related_terms=self.manage_related_terms,
            open_pdf_audit=self.open_pdf_audit,
            open_update_dialog=self.open_update_dialog,
            refresh_connection_information=self.refresh_connection_information,
            start=self.start,
        ))
        for name in HeaderWidgets.__dataclass_fields__:
            setattr(self,name,getattr(header,name))
        from .main.connection import ConnectionController,ConnectionControls
        self.connection=ConnectionController(self._runtime,ConnectionControls(self.connection_button,tuple(self.connection_information),self))
        self.connection.request_started.connect(self.start)
        self.connection.status_changed.connect(lambda text:self.status.setText(text))
        self.connection.reauthentication_changed.connect(lambda value:setattr(self,'reauth_pending',value))
        self.connection.presentation_changed.connect(self.refresh_connection_settings)
        self.set_connection_status('signed_out')
        self.connection_button.hide()
        self._help_popup = None
        from .main.query_view import query_widgets,QueryActions,QueryWidgets
        query_view=query_widgets(self,config,self.layout_settings,QueryActions(
            add_filter=self.add_filter,
            apply_correction=self.apply_correction,
            edit_all_filters=self.edit_all_filters,
            edit_chip=self.edit_chip,
            expand_search=self.expand_search,
            fill_saved_menu=self.fill_saved_menu,
            focus_storage=self.focus_storage,
            group_chips=self.group_chips,
            manage_saved_searches=self.manage_saved_searches,
            remove_chip=self.remove_chip,
            save_current_search=self.save_current_search,
            search_help=self.search_help,
            prepare_query=self.prepare_query,
            update_saved_search=self.update_saved_search,
        ))
        for name in QueryWidgets.__dataclass_fields__:
            setattr(self,name,getattr(query_view,name))
        layout.addWidget(self.search_area)
        layout.addWidget(self.update_notice)
        self.status = QLabel(
            MainWindowTexts.tr("Configure settings, sign in and search for a known indexed term.")
        )
        self.status.setWordWrap(True)
        self.status.hide()
        self.model = ResultsModel(self)
        self.model.pair_photos = config.photos_pair_raw
        self._runtime.office_warm_requested=False
        self.model.rowsInserted.connect(self.warm_office_results)
        self.proxy = ResultsProxy(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(SORT_ROLE)
        from .main.view import result_table
        self.table,self.result_columns=result_table(self,self.model,self.proxy,self.layout_settings,self.column_menu)
        from ..search.suggestions import SearchHistory
        from .suggestion_popup import SuggestionCompleter

        account_data = settings_store.account_data(config)
        self.search_history = SearchHistory(
            account_data / "search-history.json", config.history_enabled, limit=config.history_limit, days=config.history_days
        )
        self.completer = SuggestionCompleter(self.search_input)
        self.search_input.setCompleter(self.completer)
        self.completer.activated[QModelIndex].connect(self.accept_suggestion)
        self.search_input.history_requested.connect(self.open_search_history)
        self.completer.remove_requested.connect(self.remove_history_entry)
        self.completer.clear_requested.connect(self.clear_history)
        self.completer.all_requested.connect(lambda:self.manage_saved_searches("history"))
        self.suggestion_timer = QTimer(self)
        self.suggestion_timer.setSingleShot(True)
        self.suggestion_timer.setInterval(300)
        self.suggestion_timer.timeout.connect(self.refresh_suggestions)
        # Teil R7 (0452c, G): frühere Suchen nur auf Wunsch; Tippen öffnet keine Liste und schließt eine offene.
        self.search_input.textEdited.connect(self.close_suggestions_on_typing)
        self.saved_store = SavedSearches(account_data / "saved-searches.json")
        from .scrolling import install_wheel_routing

        install_wheel_routing()
        from .main.workspace_view import workspace_widgets,WorkspaceWidgets
        workspace_view=workspace_widgets(self,config,wide_screen,
            detach_preview=self.detach_preview,
            fill_example=self.fill_example,
            layout_settings=self.layout_settings,
            preview_button=self.preview_button,
            preview_position=self.preview_position,
            preview_position_combo=self.preview_position_combo,
            saved_store=self.saved_store,
            set_preview_position=self.set_preview_position,
            table=self.table,
        )
        for name in WorkspaceWidgets.__dataclass_fields__:
            setattr(self,name,getattr(workspace_view,name))
        layout.addWidget(self.splitter,1)
        from .main.view import status_footer
        self.total,self.result_status,self.progress,self.load_state,self.next_button,self.more_button,self.status_bottom=status_footer(self,self.compact_controls)
        layout.addWidget(self.status)
        self.search_input.cancel_requested.connect(self.escape)
        self.search_button.clicked.connect(self.search_clicked)
        self.search_input.returnPressed.connect(lambda: self.search_flow_part.enter_search())
        self.cancel_button.triggered.connect(self.cancel_current)
        self.settings_button.clicked.connect(self.edit_settings)
        self.login_button.clicked.connect(self.login)
        self.logout_button.clicked.connect(
            lambda: self.start("logout", lambda event: self.service.logout())
        )
        # Abnahme L, Punkt 2 und 3: „Nächste N“ setzt an derselben Stelle fort; „Alle laden“ lädt bis zum
        # Ende (nach einem vorübergehenden Fehler heißt derselbe Knopf „Erneut versuchen“).
        self.next_button.clicked.connect(lambda: self.search_flow_part.load_next_step())
        self.more_button.clicked.connect(lambda: self.search_flow_part.more_clicked())
        self.table.doubleClicked.connect(lambda index: self.activate_selected())
        self.table.customContextMenuRequested.connect(self.context_menu)
        self.filters.changed.connect(self.apply_filters)
        self.filters.nas_requested.connect(self.adopt_nas_filter)
        self.nas_filters.directory_requested.connect(self.load_directory)
        self.nas_filters.changed.connect(self.filters_changed)
        self.mode.currentIndexChanged.connect(self.prepare_query)
        # Teil R7 (Entwurf 0452c): Knopf „Ähnliche Begriffe“ ausgeblendet und dauerhaft an; Auswahl der
        # Suchart ausgeblendet (Menü Suche › „Suchen in“). Versteckte Einstellungen holen beides zurück.
        self.expand_check.setChecked(self.layout_settings.value('search/related',config.expand_default,type=bool) if config.related_button_visible else True)
        self.expand_check.setVisible(config.related_button_visible);self.mode.setVisible(config.mode_selector_visible)
        self.expand_check.toggled.connect(lambda checked:self.layout_settings.setValue('search/related',checked))
        self.expand_check.toggled.connect(self.prepare_query)
        self.preview_button.toggled.connect(self.toggle_preview)
        self.table.selectionModel().currentRowChanged.connect(self.queue_preview)
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(180)
        self.preview_timer.timeout.connect(self.start_preview)
        self.preview.snippet_requested.connect(self.start_highlight)
        self.preview.open_requested.connect(self.open_selected)
        self.preview.full_requested.connect(self.start_full_preview)
        self.preview.full_cancelled.connect(self.cancel_full_preview)
        self.preview.mapping_requested.connect(lambda: self.edit_storage_settings(getattr(self.selected()[0], 'account_id', None)))
        self.filter_timer = QTimer(self)
        self.filter_timer.setSingleShot(True)
        self.filter_timer.setInterval(120)
        self.filter_timer.timeout.connect(self.commit_filters)
        self.shortcuts = []
        from .main.filters import FiltersController,FiltersControls
        self.filters_part=FiltersController(
            self._runtime, self._tasks, self._controls(FiltersControls),
            self._dialogs, self._legacy_services, filter_state=self._filter_state,
        )
        from .main.query_bar import QueryBarController,QueryBarControls
        self.query_bar_part=QueryBarController(
            self._runtime, self._tasks, self._controls(QueryBarControls),
            self._dialogs, self._legacy_services, filter_state=self._filter_state, query_state=self._query_state,
        )
        from .main.preview_control import PreviewController,PreviewControls
        self.preview_control_part=PreviewController(
            self._runtime, self._tasks, self._controls(PreviewControls),
            self._dialogs, self._legacy_services, preview_state=self._preview_state, search_progress=self._search_progress,
        )
        from .main.results import ResultsController,ResultsControls
        self.results_part=ResultsController(
            self._runtime, self._tasks, self._controls(ResultsControls),
            self._dialogs, self._legacy_services, result_state=self._result_state,
        )
        self.proxy.photoProjectionChanged.connect(self.preview_control_part.refresh_photo_companions)
        from .main.search_flow import SearchFlow,SearchFlowControls
        from .main.search_context import SearchContext
        self.search_flow_part=SearchFlow(SearchContext(self._runtime,self._tasks,self._dialogs,self._legacy_services,self._filter_state,self._query_state,self._search_progress,self._preview_state,self._tool_state),self._controls(SearchFlowControls))
        QTimer.singleShot(0,self,lambda:self.search_flow_part.related_switch_changed(self.expand_check.isChecked()))
        self.search_flow_part.related.bind_term_actions()
        self.search_flow_part.related.spelling_suggestions_ready.connect(self.query_bar_part.set_spelling_suggestions)
        self.filters.related_panel.restore_requested.connect(self.search_flow_part.related.restore_term)
        self.filters.related_panel.term_toggled.connect(self.search_flow_part.toggle_related_term)
        self.filters.related_panel.add_requested.connect(self.search_flow_part.add_related_term)
        self.filters.related_panel.download_requested.connect(self.search_flow_part.download_dictionary)
        self.expand_check.toggled.connect(self.search_flow_part.related_switch_changed)
        self.expand_check.toggled.connect(lambda checked:self.result_columns.set_visible(self.model.VARIANT_COLUMN,checked))
        self.result_columns.set_visible(self.model.VARIANT_COLUMN,self.expand_check.isChecked())
        self.filters_part.prepare_query_requested.connect(lambda request:request.evaluate(lambda:self.prepare_query(*request.args,**request.kwargs)))
        self.filters_part.prepared_query_requested.connect(lambda request:request.evaluate(lambda:self.prepared_query(*request.args,**request.kwargs)))
        self.filters_part.queue_preview_requested.connect(lambda request:request.evaluate(lambda:self.queue_preview(*request.args,**request.kwargs)))
        self.filters_part.refresh_saved_state_requested.connect(lambda request:request.evaluate(lambda:self.refresh_saved_state(*request.args,**request.kwargs)))
        self.filters_part.selected_requested.connect(lambda request:request.evaluate(lambda:self.selected(*request.args,**request.kwargs)))
        self.filters_part.update_load_controls_requested.connect(lambda request:request.evaluate(lambda:self.update_load_controls(*request.args,**request.kwargs)))
        self.query_bar_part.add_filter_requested.connect(lambda request:request.evaluate(lambda:self.add_filter(*request.args,**request.kwargs)))
        self.query_bar_part.commit_filters_requested.connect(lambda request:request.evaluate(lambda:self.commit_filters(*request.args,**request.kwargs)))
        self.query_bar_part.edit_settings_requested.connect(lambda request:request.evaluate(lambda:self.edit_settings(*request.args,**request.kwargs)))
        self.query_bar_part.search_running_requested.connect(lambda request:request.evaluate(lambda:self.search_running(*request.args,**request.kwargs)))
        self.query_bar_part.show_query_summary_requested.connect(lambda request:request.evaluate(lambda:self.show_query_summary(*request.args,**request.kwargs)))
        self.query_bar_part.start_search_requested.connect(lambda request:request.evaluate(lambda:self.start_search(*request.args,**request.kwargs)))
        self.preview_control_part.selected_requested.connect(lambda request:request.evaluate(lambda:self.selected(*request.args,**request.kwargs)))
        self.preview_control_part.selected_rows_requested.connect(lambda request:request.evaluate(lambda:self.selected_rows(*request.args,**request.kwargs)))
        self.results_part.edit_storage_settings_requested.connect(lambda request:request.evaluate(lambda:self.edit_storage_settings(*request.args,**request.kwargs)))
        self.results_part.open_pdf_audit_requested.connect(lambda request:request.evaluate(lambda:self.open_pdf_audit(*request.args,**request.kwargs)))
        self.results_part.request_full_preview_from_menu_requested.connect(lambda request:request.evaluate(lambda:self.request_full_preview_from_menu(*request.args,**request.kwargs)))
        self.search_flow_part.cancel_requested.connect(lambda request:request.evaluate(lambda:self.cancel(*request.args,**request.kwargs)))
        self.search_flow_part.clear_preview_requested.connect(lambda request:request.evaluate(lambda:self.clear_preview(*request.args,**request.kwargs)))
        self.search_flow_part.interpretation_requested.connect(lambda request:request.evaluate(lambda:self.interpretation(*request.args,**request.kwargs)))
        self.search_flow_part.prepared_query_requested.connect(lambda request:request.evaluate(lambda:self.prepared_query(*request.args,**request.kwargs)))
        self.search_flow_part.refresh_facets_requested.connect(lambda request:request.evaluate(lambda:self.refresh_facets(*request.args,**request.kwargs)))
        self.search_flow_part.show_query_summary_requested.connect(lambda request:request.evaluate(lambda:self.show_query_summary(*request.args,**request.kwargs)))
        self.search_flow_part.update_interpretation_requested.connect(lambda request:request.evaluate(lambda:self.update_interpretation(*request.args,**request.kwargs)))
        self.search_flow_part.update_slow_query_notice_requested.connect(lambda request:request.evaluate(lambda:self.update_slow_query_notice(*request.args,**request.kwargs)))
        self.results_part.show_details_requested.connect(lambda request:request.evaluate(lambda:self.show_preview_details()))
        self.search_flow_part.busy_requested.connect(lambda request:request.evaluate(lambda:self.busy(*request.args,**request.kwargs)))
        self.search_flow_part.set_connection_status_requested.connect(lambda request:request.evaluate(lambda:self.set_connection_status(*request.args,**request.kwargs)))
        self.search_flow_part.start_requested.connect(lambda request:request.evaluate(lambda:self.start(*request.args,**request.kwargs)))
        self.search_flow_part.connection_confirmed.connect(self.connection.confirm_success)
        self.search_flow_part.connection_checked.connect(self.connection.record_check)
        self.search_flow_part.session_expired_requested.connect(lambda request:request.evaluate(lambda:self.connection.session_expired(request.args[0],blocked=getattr(self,"testlauf_active",False))))
        self.search_flow_part.cancel_full_preview_requested.connect(lambda request:request.evaluate(lambda:self.cancel_full_preview(*request.args,**request.kwargs)))
        self.connection.state_changed.connect(
            lambda state, text: self.search_flow_part.connection_changed(state, text, self.connection.presentation.code))
        self.search_flow_part.reconnect_requested.connect(self.connection.reconnect)
        self.search_flow_part.login_requested.connect(self.connection.login)
        self.query_bar_part.search_available_requested.connect(lambda request:request.evaluate(lambda:not self.search_flow_part.offline))
        presentation = self.connection.presentation
        self.search_flow_part.connection_changed(presentation.state, presentation.text, presentation.code)
        from .navigation import build_menus
        build_menus(self)
        from .shortcut_catalog import keys as shortcut_keys
        for name,callback in (('open',self.activate_selected),('folder',lambda:self.open_selected(True)),('copy',self.copy_path)):
            for sequence in shortcut_keys(name):
                shortcut=QShortcut(sequence,self.table)
                shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                shortcut.activated.connect(callback);self.shortcuts.append(shortcut)
        for button, icon in (
            (self.search_button, QStyle.StandardPixmap.SP_FileDialogContentsView),
            (self.settings_button, QStyle.StandardPixmap.SP_FileDialogDetailedView),
            (self.preview_button, QStyle.StandardPixmap.SP_FileDialogInfoView),
            (self.tools_button, QStyle.StandardPixmap.SP_FileDialogDetailedView),
            (self.saved_button, QStyle.StandardPixmap.SP_DialogSaveButton),
            (self.filter_button, QStyle.StandardPixmap.SP_FileDialogListView),
            (self.cancel_button, QStyle.StandardPixmap.SP_BrowserStop),
        ):
            button.setIcon(self.style().standardIcon(icon))
        if self.compact_controls:
            for button, name in (
                (self.settings_button, MainWindowTexts.tr("Settings")),
                (self.tools_button, MainWindowTexts.tr("Tools")),
            ):
                button.setToolTip(name)
                button.setAccessibleName(name)
                button.setText("")
            self.search_area.set_title("")
            self.search_area.setObjectName("searchAreaCompact")  # no title gap
            from .kit import tokens
            self.search_area.layout().setContentsMargins(tokens.SPACE_S, tokens.SPACE_XL,
                                                        tokens.SPACE_S, tokens.SPACE_XL)
        apply_theme(self)
        self.ensurePolished();self.centralWidget().layout().activate();self.layout().activate()
        self.table.setAlternatingRowColors(True)
        self.settings_dialog = None
        from .storage_controller import StorageController

        self.storage = StorageController(self)
        from .open_preview import OpenPreviewRefresh

        self.open_preview = OpenPreviewRefresh(self)
        from .batch_actions import BatchActions

        self.batch = BatchActions(self, self.results_layout, self.table_head)
        from .drive_controller import DriveController
        self.drive = DriveController(self)
        from .file_actions import FileActions
        from .activity import UiActivity
        self.activity = UiActivity(self)
        self.table.selectionModel().selectionChanged.connect(self.trace_selection)
        self.preview.state_changed.connect(lambda state:self.activity.record('preview_state',state=state,widget=type(self.preview.stack.currentWidget()).__name__))
        self.files = FileActions(self)
        from .transfers import Downloads
        self.transfers = Downloads(self)
        # One responsive footer keeps count text readable on narrow screens.
        from .results_status import ResultsFooter
        from .network_location import NetworkLocation
        self.network_location = NetworkLocation(self)
        # Auftrag 44 Nacharbeit (12): Zustandstext und Ladeknöpfe stehen in ``result_status`` um „Details“.
        controls = (self.files.show_folder, self.transfers.button, self.network_location.button,
                    self.account_controls.button)
        hidden = [widget.isHidden() for widget in controls]
        for widget in controls:
            self.statusBar().removeWidget(widget)
        self.status_bottom.layout().removeWidget(self.result_status)
        self.status_footer = ResultsFooter(self.result_status, controls, self)
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().setFixedHeight(32)
        self.statusBar().setContentsMargins(0,0,0,0)
        self.statusBar().layout().setContentsMargins(0,0,0,0)
        self.statusBar().addPermanentWidget(self.status_footer, 1)
        for widget, was_hidden in zip(controls, hidden):
            widget.setVisible(not was_hidden)
        self.status_bottom.deleteLater()
        from .tool_updates import ToolUpdates
        self.tool_updates = ToolUpdates(self,tool_catalog)
        self.search_flow_part.dictionary_changed.connect(self.tool_updates.changed.emit)
        from .main.tools import ToolsController,ToolControls
        self.tools=ToolsController(self._runtime,self._tasks,self._tool_state,
                                   ToolControls(self.status,self.update_notice,self,self.layout_settings),self._dialogs,self.tool_updates)
        self.tools.request_started.connect(self.start)
        self.tools.programs_requested.connect(lambda reply:reply.resolve(self.programs_window()))
        self.tools.update_requested.connect(self.open_update_dialog)
        self.tools.close_requested.connect(self.close)
        self.tools.cancel_requested.connect(self.cancel)
        self.tools.busy_requested.connect(self.busy)
        self.tool_updates.changed.connect(self.update_tool_controls)
        from .selection_keeper import SelectionKeeper
        self.selection_keeper = SelectionKeeper(self)
        from .tiles import TileController
        self.tiles = TileController(self,self.results_layout)
        self.tiles.stack.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Ignored)
        from .tooltip_policy import ResultTooltipPolicy
        self.result_tooltips=ResultTooltipPolicy(self)
        from .storage_refresh import StorageRefresh
        self.storage_refresh=StorageRefresh(self)
        if not demo:
            def cleanup(event):
                self.service.storage().cleanup()
            QTimer.singleShot(0,self,lambda:None if self.closing else self.drive.action('ablage_aufraeumen',cleanup,lambda _:None))
        from .main.settings_flow import SettingsFlow, SettingsFlowControls
        self.settingsFlow = SettingsFlow(self._controls(SettingsFlowControls), dialogs=self._dialogs, preview_state=self._preview_state, progress=self._search_progress, query_state=self._query_state, runtime=self._runtime, services=self._legacy_services, tool_state=self._tool_state)
        from .main.auxiliary_windows import AuxiliaryWindows, AuxiliaryWindowsControls
        self.auxiliaryWindows = AuxiliaryWindows(self._controls(AuxiliaryWindowsControls), dialogs=self._dialogs, runtime=self._runtime, tasks=self._tasks)
        from .main.workspace_actions import WorkspaceActions, WorkspaceActionsControls
        self.workspaceActions = WorkspaceActions(self._controls(WorkspaceActionsControls), preview_state=self._preview_state)
        self.windowStatus.controls = self._controls(WindowStatusControls)
        self.prepare_query()
        self.set_result_view(self.layout_settings.value('result_view',config.result_view),save=False)
        self.load_operator_status()
        self.keepalive_timer = QTimer(self)
        self.keepalive_timer.setInterval(1000)
        self.keepalive_timer.timeout.connect(self.poll_session)
        self.keepalive_last = 0
        from .main.shutdown import Shutdown, ShutdownControls
        self.shutdown = Shutdown(self._controls(ShutdownControls), preview_state=self._preview_state, services=self._legacy_services, tasks=self._tasks, dialogs=self._dialogs)
        if not demo:
            self.keepalive_timer.start()
        if check_session_on_start and not demo:
            if config.dsm_url:
                QTimer.singleShot(0, self, self.account_controls.startup)
            else:
                QTimer.singleShot(0,self,lambda:self.open_setup_assistant() if not self.closing else None)
        self.tool_updates.changed.connect(self.refresh_update_banner)
        self._startup_checks=(auto_check_updates and config.check_updates_on_start and not demo,auto_check_tools and not demo)
        if geometry:
            from .window_geometry import repair_restored_geometry
            repair_restored_geometry(self, self._default_window_size)

    def search_help_popup(self):
        popup = self._help_popup
        if popup is None:
            from .search_help import SearchHelpPopup
            popup = self._help_popup = SearchHelpPopup(self)
            popup.insert_requested.connect(self.search_input.insert_pattern)
            popup.keys_requested.connect(self.keyboard_help)
            popup.filters_requested.connect(self.edit_filters_from_help)
        return popup

    def edit_filters_from_help(self):
        if self._help_popup is not None:
            self._help_popup.hide()
        self.edit_all_filters()

    def _controls(self,control_type):
        from .main.window_exports import window_controls
        return window_controls(self, control_type)

    @staticmethod
    def _state_value(state,name):
        from .main.state import UNSET
        value=getattr(state,name)
        if value is UNSET:raise AttributeError(name)
        return value

    def resizeEvent(self,event):
        super().resizeEvent(event)
        from .theme import responsive_layouts
        responsive_layouts(self)

    def changeEvent(self,event):
        super().changeEvent(event)
        from PySide6.QtCore import QEvent
        refresh=getattr(self,'storage_refresh',None)
        if event.type()==QEvent.Type.ActivationChange and refresh:refresh.timer.setInterval(2000 if self.isActiveWindow() else 30000)
        manager=getattr(self,'tool_updates',None)
        if event.type()==QEvent.Type.ActivationChange and self.isActiveWindow() and manager and getattr(manager,'manual_pending',None):
            QTimer.singleShot(0,self,manager.recheck_manual)

    def paintEvent(self,event):
        super().paintEvent(event)
        if not self.filters.built and not self._filters_scheduled:
            self._filters_scheduled=True
            QTimer.singleShot(0,self.filters,self.filters.schedule_build)
        if record_first_paint(self):
            self.search_flow_part.related.schedule_sources()
            QTimer.singleShot(11000, self, self.prepare_pdf_audit_in_idle)
            from .share_autostart import schedule;schedule(self, demo=self._runtime.demo)  # Runde nach 0460g (5c)
        updates,tools=getattr(self,'_startup_checks',(False,False))
        if updates or tools:
            self._startup_checks=(False,False)
            # Paint the usable window before discovery changes any list state.
            QTimer.singleShot(0,self,self.check_updates if updates else lambda:self.tool_updates.check_all(updates=False))

    def showEvent(self, event):
        super().showEvent(event)
        if self._initial_preview_pending:
            self._initial_preview_pending = False
            self._first_mapped_size = self.size()
            # Windows can constrain the geometry while mapping the native
            # window. Decide once after that first show, never on user resize.
            schedule_initial_window_tasks(self)

    def finish_initial_preview_layout(self):
        screen=QApplication.primaryScreen();available=screen.availableGeometry() if screen else None
        constrained=(available is not None and (self.width()>available.width() or self.height()>available.height())
                     and self.width()<=max(self._default_window_size.width(),self.minimumSizeHint().width()))
        if (not self.layout_settings.contains('geometry')
                and (self.size() == getattr(self,'_first_mapped_size',None) or constrained)):
            self.status_footer.arrange()
            self.layout().activate()
            self.resize(self._default_window_size)
        position, visible = self.initial_preview_layout(self.width(), self.height())
        if (self._initial_preview_position_auto
                and not self.layout_settings.contains("preview_position")
                and self.preview_position == self._initial_preview_position):
            self.set_preview_position(position)
        if (self._initial_preview_visibility_auto
                and self.preview_button.isChecked() == self._initial_preview_visible):
            self.preview_button.setChecked(visible)
        if not self.layout_settings.contains('splitters/workspace_view/workspace_widgets/view.splitter'):
            self.splitter.setSizes([240,max(240,self.splitter.width()-246)])
        if not self.layout_settings.contains('splitters/workspace_view/workspace_widgets/view.right_splitter') and self.preview_position=='right':
            self.right_splitter.setSizes([max(120,self.right_splitter.width()-646),640])

    @staticmethod
    def initial_preview_layout(width, height):
        """The three-column workspace exists before the first result arrives."""
        return 'right',width>=1100

    @property
    def file_commands(self):
        return self.results_part.file_commands

    def eventFilter(self, watched, event):
        from PySide6.QtCore import QEvent

        if watched in (getattr(self,'filters',None),getattr(self,'splitter',None)) and event.type() in (QEvent.Type.LayoutRequest,QEvent.Type.Resize,QEvent.Type.Show):
            QTimer.singleShot(0,self,self.fit_filter_pane)
        panel = getattr(self, "start_panel", None)
        if (
            panel is not None
            and (watched is self.table.viewport() or hasattr(self,"tiles") and watched is self.tiles.view.viewport())
            and event.type() in (QEvent.Type.Resize, QEvent.Type.Show)
        ):
            self.place_start_panel()
        return super().eventFilter(watched, event)

    @timed_ui
    def completed(self,identifier,kind,value):
        if self.closing:return
        if self.tools.completed(identifier,kind,value):return
        if self.filters_part.completed(identifier,kind,value):return
        if self.preview_control_part.completed(identifier,kind,value):return
        if self.search_flow_part.completed(identifier,kind,value):return
        self.search_flow_part.complete_action(identifier,kind,value)

    def failed(self,identifier,kind,text,expired):
        if self.closing:return
        if self.tools.failed(identifier,kind,text,expired):return
        if self.filters_part.failed(identifier,kind,text,expired):return
        if self.preview_control_part.failed(identifier,kind,text,expired):return
        if self.search_flow_part.failed(identifier,kind,text,expired):return
        self.search_flow_part.fail_action(identifier,kind,text,expired)

    def closeEvent(self,event):
        from .close_coordinator import handle_window_close
        handle_window_close(self, event)
