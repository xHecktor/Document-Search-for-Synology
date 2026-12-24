from dataclasses import replace
"""Search generations, paging, counts and task lifecycle orchestration."""
from ..theme import set_enabled
from PySide6.QtCore import QTimer, QLocale, QObject, Signal
from PySide6.QtWidgets import QWidget
from ...errors import SearchError
from ... import diagnostics
from ...config.accounts import account_id
from dataclasses import dataclass, replace
from ..workers import Task
from ...search.result_filters import ResultFilters
from typing import Any
from .runtime import Runtime
from .search_context import SearchContext
from .tasks import TaskBus
from .dialogs import Dialogs
from .state import FilterState, QueryState, PreviewState, SearchProgress, LegacyServices, optional, defined
from .requests import invoke
from .exports import forward, callback
from .related_flow import RelatedFlow,RelatedControls


class SearchFlowTexts(QObject):
    pass


@dataclass
class SearchFlowControls:
    filter_scope_notice: Any
    spelling_notice: Any
    saved_store: Any
    dialog_parent: QWidget
    cancel_button: Any
    empty_notice: Any
    few_notice: Any
    filters: Any
    model: Any
    more_button: Any
    next_button: Any
    load_state: Any
    nas_filters: Any
    progress: Any
    proxy: Any
    result_status: Any
    results_heading: Any
    search_bar: Any
    search_button: Any
    search_history: Any
    search_input: Any
    search_state: Any
    start_panel: Any
    status: Any
    table: Any
    total: Any
    preview: Any
    reconnect_button: Any
    connection_notice: Any

class SearchFlow(QObject):
    dictionary_changed=Signal()
    login_requested=Signal()
    reconnect_requested=Signal()
    connection_confirmed=Signal()
    connection_checked=Signal()
    session_expired_requested=Signal(object)
    cancel_requested=Signal(object)
    clear_preview_requested=Signal(object)
    interpretation_requested=Signal(object)
    prepared_query_requested=Signal(object)
    refresh_facets_requested=Signal(object)
    show_query_summary_requested=Signal(object)
    update_interpretation_requested=Signal(object)
    update_slow_query_notice_requested=Signal(object)

    busy_requested=Signal(object)

    set_connection_status_requested=Signal(object)

    start_requested=Signal(object)

    cancel_full_preview_requested=Signal(object)

    def __init__(self, context: SearchContext, controls: SearchFlowControls):
        super().__init__()
        self.controls = controls
        runtime, tasks, search_progress = context.runtime, context.tasks, context.search_progress
        self.runtime = context.runtime
        self.tasks = context.tasks
        self.dialogs = context.dialogs
        self.services = context.services
        self.filter_state = context.filter_state
        self.query_state = context.query_state
        self.search_progress = context.search_progress
        self.last_search_scope = None
        self.preview_state = context.preview_state
        self.tool_state = context.tool_state
        self.offline=True;self.offline_reason="";self.needs_login=True;self.force_load_all=False
        self.controls.reconnect_button.clicked.connect(lambda:self.login_requested.emit() if self.needs_login else self.reconnect_requested.emit())
        self.controls.filter_scope_notice.linkActivated.connect(self.load_all_results)
        # Abnahme L, Punkt 5: Hinweis „Sortiert sind … von …“ beim Umsortieren nachführen.
        self.controls.table.horizontalHeader().sortIndicatorChanged.connect(lambda *_: self.update_load_controls())
        controls.connection_notice.bind_summary(controls.result_status.summary)
        self.related=RelatedFlow(runtime,tasks,RelatedControls(
            panel=controls.filters.related_panel,search_bar=controls.search_bar,few_notice=controls.few_notice,
            model=controls.model,proxy=controls.proxy,search_state=controls.search_state,
            search_input=controls.search_input,spelling_notice=controls.spelling_notice),search_progress)
        self.related.dictionary_changed.connect(self.dictionary_changed)
        if hasattr(controls.filters, 'spelling_choice_changed'):  # Abnahme S-d, Punkt 7
            controls.filters.spelling_choice_changed.connect(self.related.spelling_choice_changed)
        self.related.results_ready.connect(self.show_results)
        self.related.refresh_requested.connect(self.update_load_controls)
        self.related.interpretation_changed.connect(self.update_interpretation)
        self.related.schedule_requested.connect(self.schedule_fetch)
        from .search_presentation import SearchPresentation, SearchPresentationControls, SearchPresentationActions
        self.search_presentation = SearchPresentation(SearchPresentationControls.from_controls(controls), context,
            SearchPresentationActions(entry_count_presentation=callback(self, 'count_presentation'), entry_filter_scope_sentence=callback(self, 'filter_scope_sentence'), entry_universal_count=callback(self, 'universal_count'), entry_update_results_heading=callback(self, 'update_results_heading'), maybe_probe_related=callback(self, 'maybe_probe_related'), restore_results_workspace=callback(self, 'restore_results_workspace'), search_running=callback(self, 'search_running'), show_offline=callback(self, 'show_offline'), is_offline=lambda: self.offline), related=self.related)
        from .search_actions import SearchActions, SearchActionsControls, SearchActionsActions
        self.search_actions = SearchActions(SearchActionsControls.from_controls(controls), context,
            SearchActionsActions(busy=callback(self, 'busy'), clear_preview=callback(self, 'clear_preview'), connection_checked=self.connection_checked, observe_connection_error=callback(self, 'observe_connection_error'), resume_loading=callback(self, 'resume_loading'), session_expired=callback(self, 'session_expired'), set_connection_status=callback(self, 'set_connection_status'), show_offline=callback(self, 'show_offline'), start=callback(self, 'start'), is_offline=lambda: self.offline))

        from .search_paging import SearchPaging, SearchPagingControls, SearchPagingActions
        self.related.spelling_search_requested.connect(self.start_search)
        self.paging = SearchPaging(SearchPagingControls.from_controls(controls), context,
            SearchPagingActions(entry_advance_variant=callback(self, 'advance_variant'), entry_continue_after_count=callback(self, 'continue_after_count'), entry_fetch_results=callback(self, 'fetch_results'), entry_request_native_counts=callback(self, 'request_native_counts'), entry_resume_loading=callback(self, 'resume_loading'), entry_schedule_fetch=callback(self, 'schedule_fetch'), entry_scheduled_fetch=callback(self, 'scheduled_fetch'), entry_show_results=callback(self, 'show_results'), busy=callback(self, 'busy'), complete_related=callback(self, 'complete_related'), connection_confirmed=self.connection_confirmed, refresh_facets=callback(self, 'refresh_facets'), universal_count=callback(self, 'universal_count'), update_load_controls=callback(self, 'update_load_controls'), load_all=lambda: self.force_load_all), self.related)

    loaded_completely = forward('search_presentation', 'loaded_completely')
    count_presentation = forward('search_presentation', 'count_presentation')
    update_results_heading = forward('search_presentation', 'update_results_heading')
    universal_count = forward('search_presentation', 'universal_count')
    filter_scope_sentence = forward('search_presentation', 'filter_scope_sentence')
    update_load_controls = forward('search_presentation', 'update_load_controls')

    def connection_changed(self,state,text,code):
        previous=self.offline
        if state=='checking':return
        if state not in {'connected','error','signed_out','demo'}:return
        self.offline=state in {'error','signed_out'}
        self.related.set_online(not self.offline)
        self.needs_login=state=='signed_out' or code=='expired'
        self.controls.reconnect_button.setText(SearchFlowTexts.tr("Sign in") if self.needs_login else SearchFlowTexts.tr("Reconnect"))
        self.offline_reason=text.strip()
        self.controls.reconnect_button.setVisible(self.offline)
        if self.offline:
            if self.search_running():self.cancel_search()
            self.show_offline()
        else:
            self.restore_results_workspace()
            self.update_load_controls();self.update_slow_query_notice()
            if state == 'connected' and previous != self.offline:
                self.paging.refresh_photo_indexes(existing_only=True)

    def show_connection_notice(self,text,*,action=True):
        self.controls.connection_notice.show_message(text,action=action)

    def restore_results_workspace(self):
        self.controls.connection_notice.restore()

    def show_offline(self):
        self.controls.search_bar.set_searching(False)
        set_enabled(self.controls.search_button,False,self.offline_reason)
        self.show_connection_notice(self.offline_reason or SearchFlowTexts.tr("Cannot reach DSM. Check the connection and the NAS."))
        self.controls.status.setText(self.offline_reason)

    def observe_connection_error(self,text):
        manager=self.runtime.service.sessions() if hasattr(self.runtime.service,'sessions') else None
        from .connection import session_code
        if (session_code(manager)=='offline'
                or any(value in text.casefold() for value in ('nicht erreichbar','verbindungsfehler','netzwerkfehler','not reachable','cannot reach','connection error','network error'))):
            self.set_connection_status('offline', detail=text)
            return True
        return False

    continue_after_count = forward('paging', 'continue_after_count')

    request_native_counts = forward('paging', 'request_native_counts')

    def stop_loading(self, *, cancel_batches=True, keep_waiting_count=False):
        preserve_count = keep_waiting_count and (self.search_progress.count_id is None or self.related.spellings_pending())
        self.controls.model.clear_cell_values()
        self.controls.proxy.clear_splitter_cache()
        self.related.cancel_search_work()
        self.filter_state.facet_revision += 1
        self.filter_state.facet_id = None
        for pending in self.tasks.jobs.values():
            if pending.kind == 'facets':
                pending.cancelled.set()
        if defined(self.services, 'drive'):
            self.services.drive.cancel()
        photos = self.tasks.jobs.get(self.search_progress.photos_id)
        if photos:
            photos.cancelled.set()
        if photos or self.search_progress.photos_outcome == 'running':
            # Teil N1: auch ohne Auftrag in tasks.jobs nie bei „läuft“ stehen bleiben.
            self.paging.set_photos_outcome('canceled')
        self.search_progress.photos_id = None
        if cancel_batches and defined(self.services, 'batch'):
            self.services.batch.cancel()
        self.search_progress.count_resume = None
        self.search_progress.query_generation += 1
        if not preserve_count:
            counting = self.tasks.jobs.get(self.search_progress.count_id)
            if counting:
                counting.cancelled.set()
            self.search_progress.count_id = None
            self.paging.cancel_native_count()
            if self.search_progress.count_state == 'pending':
                self.search_progress.count_state = 'unavailable'
                self.search_progress.count_canceled = True
                self.search_progress.count_error = SearchFlowTexts.tr("Count request canceled.")
        task = self.tasks.jobs.get(self.search_progress.fetch_id)
        if task:
            task.cancelled.set()
        self.search_progress.fetch_id = None
        self.search_progress.loading = False
        self.search_progress.prefetch_pending = False
        self.search_progress.paused = True

    def search_running(self):
        drive = optional(self.services, 'drive', None)
        return bool(getattr(self.related, '_pending_expansions', None) is not None or self.search_progress.loading or self.search_progress.prefetch_pending or self.search_progress.count_state == 'pending' or self.search_progress.photos_id is not None or (drive and drive.running))

    def enter_search(self, *, finish_words=True):
        """Submit the search after spelling has had its 400 ms budget."""
        self.related.enter_search(self.start_search, finish_words=finish_words)

    def search_clicked(self):
        # Runde nach 0461b (1): „Abbrechen“ nur bei unverändertem Text; sonst neue Suche wie Enter.
        if self.search_running() and not self.query_changed():
            self.cancel_search(keep_waiting_count=True)
        else:
            self.enter_search(finish_words=False)

    def query_changed(self):
        """Weicht die Anfrage aus Feld und Filtern von der laufenden Suche ab? Frisch berechnet, nicht
        aus dem Zustand ``dirty``, der erst 250 ms nach dem Tippen nachgeführt wird."""
        from ...search.interpretation import blocking_errors
        active = getattr(self.controls.search_state, 'active', None)
        if active is None:
            return True
        # Leerer oder unvollständiger Text kann keine neue Suche starten; der Knopf bleibt „Abbrechen“.
        if not self.controls.search_input.text().strip():
            return False
        try:
            if blocking_errors(self.interpretation()):
                return False
            return self.prepared_query() != active.query
        except (SearchError, ValueError, OverflowError, OSError):
            return False

    def cancel_current(self):
        self.related.cancel_pending_search()
        if self.search_running():
            self.cancel_search(keep_waiting_count=True)
        else:
            self.cancel()

    def cancel_search(self, *, keep_waiting_count=False):
        self.related.cancel_pending_search()
        if not self.search_running():
            return
        batch = self.services.batch
        previous_generation = self.search_progress.query_generation
        self.stop_loading(cancel_batches=False, keep_waiting_count=keep_waiting_count)
        if batch.active and batch.generation == previous_generation:
            batch.generation = self.search_progress.query_generation
        self.search_progress.search_aborted = True
        self.search_progress.expansion_waiting = False
        confirming = self.tasks.jobs.get(optional(self.search_progress, 'confirm_id', None))
        if confirming is not None:
            confirming.cancelled.set()
        self.search_progress.confirm_id = None
        # Entwurf 0453b C (S-b, 7): mit geladenen Treffern ist nichts verloren: „Laden angehalten“ und
        # „Fortsetzen“ in der Fußzeile. Vor der ersten Seite bleibt „Suche abgebrochen“.
        self.search_progress.load_halted = bool(self.controls.model.rows)
        self.update_load_controls()
        self.update_slow_query_notice()
        if self.search_progress.load_halted:
            self.controls.status.hide()
            return
        self.controls.status.setText(SearchFlowTexts.tr("Search canceled. Downloads and OCR will continue. Any active request ends at the network timeout at the latest."))
        self.controls.status.show()

    def start_search(self):
        self.related.cancel_pending_search()
        if self.offline:
            self.show_offline();return
        self.controls.status.hide()
        if self.tasks.action_id is not None:
            return
        # Teil S-b: beim Suchen auch das letzte Wort ersetzen, wenn seine Prüfung eindeutig ist.
        self.related.offer_replacements(final=True)
        if getattr(self.runtime.config, 'account_disabled', False) is True:
            self.controls.status.setText(SearchFlowTexts.tr("Activate a NAS account before searching."))
            self.controls.status.show()
            return
        self.force_load_all=False
        keyword = self.controls.search_input.text().strip()
        if len(keyword) > 1024:
            self.controls.status.setText(SearchFlowTexts.tr("Enter between 1 and 1024 characters of search text."))
            self.controls.status.show()
            return
        from ...search.interpretation import blocking_errors
        base = self.controls.nas_filters.base
        if not keyword and not (base.labels or base.has_photo_filters):
            self.controls.status.setText(SearchFlowTexts.tr("Enter a search term to narrow the search. Exclusions without a search term can take especially long."))
            self.controls.status.show()
            return
        errors = blocking_errors(self.interpretation())
        if errors:
            self.show_blocked(errors)
            return
        try:
            query = self.prepared_query()
            query.criteria()
        except (SearchError, ValueError, OverflowError, OSError) as error:
            self.controls.status.setText(SearchFlowTexts.tr("Check NAS search conditions: ") + str(error))
            self.controls.status.show()
            return
        if hasattr(self.controls.search_bar, 'mark_placeholders_searched'):
            self.controls.search_bar.mark_placeholders_searched()
        self.execute_query(query)

    def show_blocked(self, errors):
        """Auftrag 44 Nacharbeit (3, Entwurf 0500d Bild 7, 8): Abschicken mit Syntaxfehler sucht nicht.
        Meldung in „Gesucht wird“, Stelle im Feld; die Trefferliste ist leer („nicht gesucht“), auch ohne
        Treffer der vorigen Suche."""
        if self.search_running():
            self.cancel_search()
        self.stop_loading()
        self.search_progress.load_halted = False
        self.search_progress.search_aborted = False
        self.controls.status.hide()
        self.controls.proxy.collapsed.clear()
        self.controls.model.clear()
        self.clear_preview()
        self.controls.search_bar.submit_errors(errors)
        self.update_load_controls()
        self.update_results_heading()

    def execute_query(self, query, *, record_history=True):
        """Run an already prepared search using the normal result pipeline."""
        self.controls.status.hide()
        self.force_load_all = False
        shared = self.query_state.history_drive_shared
        if shared is None:
            shared = self.runtime.config.include_drive_shared
        config = self.runtime.config
        connection = account_id(config.dsm_url, config.username) if config.dsm_url and config.username else ""
        self.last_search_scope = (config.account_id, connection, self.runtime.search_all_accounts, shared)
        self.controls.search_state.prepare(query)
        if optional(self.query_state, 'history_filters_pending', False):
            self.controls.proxy.set_filters(self.filter_state.pending_filters)
            self.controls.search_state.set_filters(self.filter_state.pending_filters)
            self.query_state.history_filters_pending = False
        if self.controls.filters.current.map_group:
            filters = replace(self.controls.filters.current, map_group=())
            self.controls.filters.restore(filters)
            self.controls.proxy.set_filters(filters)
            self.controls.search_state.set_filters(filters)
        active = self.controls.search_state.execute()
        self.search_progress.search_aborted = False
        self.search_progress.saved_count_recorded=False
        name=optional(self.query_state,'active_saved_name','')
        if record_history and name and optional(self.query_state,'active_saved_snapshot',None)==(query,self.controls.filters.values()):
            try:self.controls.saved_store.record_use(name)
            except (OSError,SearchError):pass
        self.search_progress.universal_error = ''
        confirming = self.tasks.jobs.get(optional(self.search_progress, 'confirm_id', None))
        if confirming:
            confirming.cancelled.set()
        self.search_progress.confirm_id = None
        self.controls.nas_filters.instant = set()
        self.controls.proxy.set_nas_predicate(None)
        self.query_state._history_pending_identity = None
        if record_history:
            try:
                self.query_state._history_pending_identity = self.controls.search_history.add_query(
                    query, self.controls.filters.values(), include_drive_shared=shared)
            except OSError:
                self.controls.status.setText(SearchFlowTexts.tr("Could not save search history; search is still available."))
        self.controls.model.cache = self.controls.search_state.cache
        self.controls.search_bar.set_dirty(False)
        self.update_slow_query_notice()
        self.update_interpretation()
        self.show_query_summary(query)
        self.stop_loading()
        self.related.prepare(query)
        self.search_progress.stalled_offset = None
        self.search_progress.server_warning = False
        self.search_progress.reported_total = None
        self.search_progress.native_counts = None
        self.search_progress.count_id = None
        self.search_progress.count_state = 'not_requested'
        self.search_progress.count_error = ''
        self.search_progress.count_canceled = False
        self.search_progress.count_resume = None
        self.search_progress.end_state = 'not_observed'
        self.search_progress.empty_probe = None
        self.search_progress.last_results = None
        self.search_progress.first_visible_page_at = None
        self.controls.start_panel.hide()
        self.restore_results_workspace()
        self.controls.proxy.collapsed.clear()
        self.controls.model.clear()
        self.controls.filters.availability.set_stale_counts({})
        self.controls.filters.reset_facets()
        self.clear_preview()
        self.controls.total.setToolTip('')
        self.search_progress.keyword, self.search_progress.search_mode = (query.text, query.mode)
        self.search_progress.query_filters = query
        self.search_progress.query_context_id = active.context_id
        self.search_progress.query_context_serial = 0
        self.search_progress.paused = False
        self.paging.set_photos_outcome('')
        if hasattr(self.runtime, 'prepare_account_search'):
            self.runtime.prepare_account_search(photos=query.photos)
            self.controls.filters.set_search_accounts(self.runtime.search_account_ids)
        self.services.drive.start(query)
        if query.labels or query.where in {'shared', 'mydrive'} or not query.text:
            self.search_progress.end_state = 'observed'
        else:
            self.fetch_results(0)
        self.paging.start_photos(query)
        if self.search_progress.photos_id is not None or self.search_progress.end_state == 'observed':
            self.update_load_controls()
        # Teil M2: keine zusätzlichen Suchen je ähnlichem Begriff mehr; die Begriffe
        # stehen im Menü des Wortes und werden als ODER in derselben Suche gesucht.
        if hasattr(self.controls.search_bar, 'word_line'):
            # Teil R5: beim Suchen immer prüfen (oder das gemerkte Ergebnis nutzen),
            # unabhängig davon, ob „Ähnliche Begriffe“ gerade lädt.
            self.related.start_spelling(query)
        if query.expand and query.text:
            self.related.preview_words = None
            QTimer.singleShot(0, self, self.related.preview_related)

    fetch_results = forward('paging', 'fetch_results')

    advance_variant = forward('paging', 'advance_variant')

    resume_loading = forward('paging', 'resume_loading')

    scheduled_fetch = forward('paging', 'scheduled_fetch')

    schedule_fetch = forward('paging', 'schedule_fetch')


    show_results = forward('paging', 'show_results')

    def clear_preview(self,*args,**kwargs):
        return invoke(self.clear_preview_requested,*args,**kwargs)

    def interpretation(self,*args,**kwargs):
        return invoke(self.interpretation_requested,*args,**kwargs)

    def prepared_query(self,*args,**kwargs):
        return invoke(self.prepared_query_requested,*args,**kwargs)

    def refresh_facets(self,*args,**kwargs):
        return invoke(self.refresh_facets_requested,*args,**kwargs)

    def show_query_summary(self,*args,**kwargs):
        return invoke(self.show_query_summary_requested,*args,**kwargs)

    def update_interpretation(self,*args,**kwargs):
        return invoke(self.update_interpretation_requested,*args,**kwargs)

    def update_slow_query_notice(self,*args,**kwargs):
        return invoke(self.update_slow_query_notice_requested,*args,**kwargs)

    def busy(self,*args,**kwargs):
        return invoke(self.busy_requested,*args,**kwargs)

    def set_connection_status(self,*args,**kwargs):
        return invoke(self.set_connection_status_requested,*args,**kwargs)

    completed = forward('paging', 'completed')

    failed = forward('paging', 'failed')

    def cancel_full_preview(self,*args,**kwargs):
        return invoke(self.cancel_full_preview_requested,*args,**kwargs)

    def session_expired(self,kind):
        return invoke(self.session_expired_requested,kind)

    def start(self, kind, operation):
        if kind == 'logout':
            self.services.transfers.cancel()
        background=kind in {'session_check','session_evidence','account_keepalive'}
        if not background and kind not in {'open', 'logs', 'shortcut'}:
            self.stop_loading()
        self.tasks.request_id += 1
        identifier = self.tasks.request_id
        if not background:self.tasks.action_id = identifier
        task = Task(identifier, kind, operation)
        task.signals.completed.connect(self.tasks.completed.emit)
        task.signals.failed.connect(self.tasks.failed.emit)
        task.signals.finished.connect(self.tasks.finished.emit)
        self.tasks.jobs[identifier] = task
        if background:
            if kind=='session_check':self.set_connection_status('checking')
            self.tasks.pool.start(task);return
        self.busy(True)
        set_enabled(self.controls.cancel_button, kind in {'login', 'connection', 'office_install', 'installer_download'} or self.search_progress.loading or self.search_progress.prefetch_pending, SearchFlowTexts.tr("No cancellable job is running."))
        if kind == 'session_check':
            self.set_connection_status('checking')
        self.controls.status.setText(SearchFlowTexts.tr("Action in progress …"))
        self.tasks.pool.start(task)

    def cancel(self):
        self.services.batch.cancel()
        self.services.open_preview.stop()
        self.stop_loading()
        if self.controls.preview.online and self.preview_state.preview_id is not None:
            self.cancel_full_preview()
        for task in self.tasks.jobs.values():
            task.cancelled.set()
        self.preview_state.preview_id = None
        self.preview_state.highlight_id = None
        self.filter_state.directory_id = None
        self.tool_state.ocr_probe_id = None
        self.filter_state.facet_id = None
        self.tool_state.update_id = None
        if self.dialogs.settings_dialog:
            set_enabled(self.dialogs.settings_dialog.update_check_button, True, SearchFlowTexts.tr("Check for updates first; wait while checking or installing."))
        if optional(self.dialogs, 'update_dialog', None):
            self.dialogs.update_dialog.refresh()
        self.tasks.action_id = None
        if self.dialogs.settings_dialog:
            button=self.dialogs.settings_dialog.__dict__.get('office_install_button')
            if button is not None:set_enabled(button, True, SearchFlowTexts.tr("LibreOffice is being checked or set up."))
        self.busy(self.tasks.action_id is not None)
        self.controls.status.show()
        self.controls.status.setText(SearchFlowTexts.tr("Canceled. Loaded results remain cached. Any active HTTPS request ends at the network timeout at the latest."))

    complete_action = forward('search_actions', 'complete_action')
    fail_action = forward('search_actions', 'fail_action')
    def finished(self, identifier):
        task = self.tasks.jobs.get(identifier)
        self.search_actions.finished(identifier)
        if (task is not None and task.kind in {'fetch', 'native_counts', 'photos_search', 'drive'}
                and not self.tasks.closing and not self.search_running()):
            self.paging.finish_result_presentation()

    # Existing signal bindings keep their explicit names; the child has fixed ports.
    refresh_related_panel=forward('related','refresh_related_panel')
    related_switch_changed=forward('related','related_switch_changed')
    download_dictionary=forward('related','download_dictionary')
    maybe_probe_related=forward('related','maybe_probe_related')
    complete_related=forward('related','complete_related')
    toggle_related_term=forward('related','toggle_related_term')
    add_related_term=forward('related','add_related_term')

    def load_all_results(self,*args):
        """Abnahme L: „Alle laden“ (Fußzeile, Hinweise über der Liste) lädt ohne Ladeschritt bis zum Ende."""
        if self.search_progress.memory_full or self.search_progress.nas_end is not None:
            return
        self.force_load_all=True
        self.search_progress.step_done=False
        self.resume_loading()

    def load_next_step(self):
        """Abnahme L, Punkt 2: „Nächste N“ setzt an derselben Stelle fort (gleiche ``query_id``)."""
        if self.search_progress.memory_full or self.search_progress.nas_end is not None:
            return
        self.force_load_all=False
        self.search_progress.step_loaded=0
        self.search_progress.step_done=False
        self.resume_loading()

    def more_clicked(self):
        """Nach einem vorübergehenden Fehler „Erneut versuchen“ an derselben Stelle, sonst „Alle laden“."""
        if self.search_progress.universal_error:
            self.search_progress.step_done=False
            self.resume_loading()
        else:
            self.load_all_results()
