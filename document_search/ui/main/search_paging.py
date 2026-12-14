"""Fetch pages, observe the result end and complete native counts."""
from dataclasses import dataclass, fields, replace
from math import ceil
from time import perf_counter
from typing import Any, Callable
from PySide6.QtCore import QTimer, Qt, SignalInstance, Slot, QObject
from ..theme import set_enabled
from ..workers import Task
from ... import diagnostics
from ...search import search_load
from ...photos.query import applicable_to
from .state import optional
from .search_context import SearchContext


class SearchPagingTexts(QObject):
    pass


PRESENT_MS = 100  # Runde S-b1: höchstens eine Darstellung der Liste je 100 ms beim Nachladen
COUNT_WAIT_MS = 10_000


class SpellingCountWait(QTimer):
    """Wait for the jobs of this search, with a deadline even if a job never replies."""

    def __init__(self, parent, jobs, ready):
        super().__init__(parent)
        self.jobs = jobs
        self.ready = ready
        self.setSingleShot(True)
        self.setTimerType(Qt.TimerType.PreciseTimer)
        self.timeout.connect(self.ready)
        for job in jobs:
            job.signals.finished.connect(self.job_finished, Qt.ConnectionType.QueuedConnection)

    @Slot(int)
    def job_finished(self, _identifier):
        if self.isActive() and all(job.finished_event.is_set() for job in self.jobs):
            self.ready()


@dataclass
class SearchPagingControls:
    cancel_button: Any
    dialog_parent: Any
    model: Any
    proxy: Any
    status: Any
    table: Any

    @classmethod
    def from_controls(cls, controls):
        return cls(**{field.name: getattr(controls, field.name) for field in fields(cls)})

@dataclass(frozen=True)
class SearchPagingActions:
    entry_show_results: Callable[..., object]
    entry_scheduled_fetch: Callable[..., object]
    entry_schedule_fetch: Callable[..., object]
    entry_resume_loading: Callable[..., object]
    entry_request_native_counts: Callable[..., object]
    entry_fetch_results: Callable[..., object]
    entry_continue_after_count: Callable[..., object]
    entry_advance_variant: Callable[..., object]
    busy: Callable[..., object]
    complete_related: Callable[..., object]
    connection_confirmed: SignalInstance
    refresh_facets: Callable[..., object]
    universal_count: Callable[..., object]
    update_load_controls: Callable[..., object]
    load_all: Callable[[], bool]


class SearchPaging:
    def __init__(self, controls, context: SearchContext, actions: SearchPagingActions, related):
        self.entry_advance_variant = actions.entry_advance_variant
        self.entry_continue_after_count = actions.entry_continue_after_count
        self.entry_fetch_results = actions.entry_fetch_results
        self.entry_request_native_counts = actions.entry_request_native_counts
        self.entry_resume_loading = actions.entry_resume_loading
        self.entry_schedule_fetch = actions.entry_schedule_fetch
        self.entry_scheduled_fetch = actions.entry_scheduled_fetch
        self.entry_show_results = actions.entry_show_results
        self.controls = controls
        self.related = related
        self.load_all = actions.load_all
        self.busy = actions.busy
        self.complete_related = actions.complete_related
        self.connection_confirmed = actions.connection_confirmed
        self.refresh_facets = actions.refresh_facets
        self.runtime = context.runtime
        self.search_progress = context.search_progress
        self.services = context.services
        self.tasks = context.tasks
        self.universal_count = actions.universal_count
        self.update_load_controls = actions.update_load_controls
        self.photos_generations = {}
        self._count_wait = None
        self._count_load = None

    def continue_after_count(self):
        pending, self.search_progress.count_resume = (self.search_progress.count_resume, None)
        if pending:
            generation, offset = pending
            self.entry_scheduled_fetch(generation, offset)


    def wait_for_native_counts(self, first_page_at, spelling_jobs):
        if self.search_progress.count_state != 'not_requested' or not self.search_progress.first_search_request:
            return
        service = getattr(self.runtime, 'search_service', self.runtime.service)
        if not hasattr(service, 'indicate'):
            self.search_progress.count_state = 'unavailable'
            return
        self._count_load = search_load.current()
        if self._count_load is not None:
            self._count_load.expect_count(first_page_at)
        if all(job.finished_event.is_set() for job in spelling_jobs):
            self.entry_request_native_counts()
            return
        self.search_progress.count_state = 'pending'
        self._count_wait = SpellingCountWait(self.controls.dialog_parent, spelling_jobs, self.start_waiting_count)
        self._count_wait.start(max(0, COUNT_WAIT_MS - ceil((perf_counter() - first_page_at) * 1000)))
        self._count_wait.job_finished(0)

    def discard_native_count_wait(self):
        wait, self._count_wait = self._count_wait, None
        if wait is not None:
            wait.stop()
            wait.deleteLater()

    def cancel_native_count(self):
        self.discard_native_count_wait()
        if self._count_load is not None:
            self._count_load.cancel_count()
            self._count_load = None

    def start_waiting_count(self):
        self.discard_native_count_wait()
        if self.tasks.closing:
            self.cancel_native_count()
        elif self.search_progress.count_state == 'pending':
            self.search_progress.count_state = 'not_requested'
            self.entry_request_native_counts()

    def request_native_counts(self):
        if self.search_progress.count_state != 'not_requested' or not self.search_progress.first_search_request:
            return
        service = getattr(self.runtime, 'search_service', self.runtime.service)
        if not hasattr(service, 'indicate'):
            self.cancel_native_count()
            self.search_progress.count_state = 'unavailable'
            return
        self.search_progress.count_state = 'pending'
        self.tasks.request_id += 1
        self.search_progress.count_id = self.tasks.request_id
        query = self.search_progress.first_search_request['query']
        # Abnahme S-e, Punkt 9: Indicate ohne Feldangabe; die Schreibweisen zählt die Fußzeile dazu.
        operation = search_load.bound('Zählung', lambda event: service.indicate(query, event))
        task = Task(self.search_progress.count_id, 'native_counts', operation)
        task.signals.completed.connect(self.tasks.completed.emit)
        task.signals.failed.connect(self.tasks.failed.emit)
        task.signals.finished.connect(self.tasks.finished.emit)
        self.tasks.jobs[self.search_progress.count_id] = task
        self.tasks.pool.start(task)


    def fetch_results(self, offset):
        if self.tasks.closing or self.search_progress.loading or self.search_progress.paused:
            return
        request=self.related.request_page(offset,self.load_all())
        if request is None:
            self.update_load_controls();return
        keyword,mode=getattr(request.query,'search_text',request.query.text),request.query.mode
        service = getattr(self.runtime, 'search_service', self.runtime.service)
        self.tasks.request_id += 1
        identifier = self.tasks.request_id
        self.search_progress.fetch_id = identifier
        self.search_progress.search_aborted = False
        self.search_progress.universal_error = ''
        self.search_progress.fetch_offset = offset
        filters,query_id,serial=request.query,request.query_id,request.serial
        task = Task(identifier, 'fetch', search_load.bound('Seite', lambda event: service.search(keyword, mode, offset, event, size=request.size, filters=filters, query_id=query_id, query_serial=serial)))
        task.signals.completed.connect(self.tasks.completed.emit)
        task.signals.failed.connect(self.tasks.failed.emit)
        task.signals.finished.connect(self.tasks.finished.emit)
        self.tasks.jobs[identifier] = task
        self.search_progress.loading = True
        set_enabled(self.controls.cancel_button, True, SearchPagingTexts.tr("No cancellable job is running."))
        self.update_load_controls()
        # Entwurf 0453b (S-b, 7): keine eigene Zeile unter der Suchleiste mehr; der Stand des
        # Nachladens steht nur in der Fußzeile („Weitere Treffer werden geladen …“).
        self.search_progress.load_halted = False
        self.tasks.pool.start(task)

    def set_photos_outcome(self, code, message=""):
        self.search_progress.photos_outcome = code
        if not message:
            message = {
                "": "",
                "running": SearchPagingTexts.tr("in progress"),
                "unavailable": SearchPagingTexts.tr("not available"),
                "canceled": SearchPagingTexts.tr("canceled"),
                "complete": SearchPagingTexts.tr("complete"),
                "empty": SearchPagingTexts.tr("No matching photos in accessible areas."),
                "failed": SearchPagingTexts.tr("Loading failed"),
            }[code]
        self.search_progress.photos_status = message

    def photos_result_outcome(self, result):
        from ...photos.api import photo_notice_code

        if result.complete:
            self.set_photos_outcome("complete" if result.rows else "empty")
            return

        notices = {
            "unavailable": SearchPagingTexts.tr("Synology Photos is unavailable here. Check the installation and Photos version."),
            "permission": SearchPagingTexts.tr("This account lacks read permission for the Photos area."),
            "session": SearchPagingTexts.tr("Sign in to DSM again for Synology Photos."),
            "failed": SearchPagingTexts.tr("Could not read Synology Photos."),
        }
        details = " ".join(dict.fromkeys(notices[photo_notice_code(error)] for error in result.errors))
        self.set_photos_outcome("incomplete", SearchPagingTexts.tr("incomplete · %1").replace(
            "%1", details or SearchPagingTexts.tr("Result limit reached.")))

    def start_photos(self, query):
        if not applicable_to(query):
            return
        scopes = getattr(self.runtime, 'photos_accounts', None)
        accounts = scopes() if scopes is not None else ()
        if not accounts:
            if query.photos:
                self.set_photos_outcome('unavailable')
            return
        self.tasks.request_id += 1
        self.search_progress.photos_id = self.tasks.request_id
        self.set_photos_outcome('running')
        # Teil N1: Generation je Auftrag merken; ein Ergebnis der laufenden Suche
        # wird auch übernommen, wenn die Auftragsnummer unterwegs verloren ging.
        self.photos_generations[self.tasks.request_id] = self.search_progress.query_generation
        def search(event):
            from ...photos.search import photos_across_accounts
            return photos_across_accounts(accounts, query, event)

        task = Task(self.tasks.request_id, 'photos_search', search)
        self.tasks.start_photos_task(task)

    def photos_current(self, identifier):
        """Teil N1: gehört ein Photos-Ergebnis zur angezeigten Suche?"""
        generation = self.photos_generations.pop(identifier, None)
        if identifier == self.search_progress.photos_id:
            return True
        running = self.tasks.jobs.get(self.search_progress.photos_id)
        return (self.search_progress.photos_id is None or running is None or running.cancelled.is_set()) and (
            generation is not None and generation == self.search_progress.query_generation)

    def settle_photos_status(self):
        """Teil N1: „läuft“ nur, solange ein Photos-Auftrag der Suche läuft."""
        progress = self.search_progress
        running = self.tasks.jobs.get(progress.photos_id) if progress.photos_id is not None else None
        if progress.photos_outcome == 'running' and (running is None or running.cancelled.is_set()):
            progress.photos_id = None
            self.set_photos_outcome('canceled')

    def refresh_photo_indexes(self, *, existing_only=False):
        from ...errors import SearchError, UserCancelled

        if self.tasks.closing or any(task.kind == 'photos_index' for task in self.tasks.jobs.values()):
            return
        scope = getattr(self.runtime, 'photos_accounts', None)
        accounts = scope() if scope is not None else ()
        if existing_only:
            accounts = tuple((account, service) for account, service in accounts
                             if getattr(service, 'has_photo_indexes', lambda: False)())
        if not accounts:
            return

        def run(event):
            for _, service in accounts:
                if event.is_set():
                    return
                refresh = getattr(service, 'refresh_photo_indexes', None)
                if refresh is not None:
                    try:
                        refresh(event)
                    except UserCancelled:
                        return
                    except (SearchError, OSError):
                        continue

        self.tasks.request_id += 1
        task = Task(self.tasks.request_id, 'photos_index', run)
        self.tasks.connect_task(task)
        self.tasks.photos_pool.start(task, -1)


    def advance_variant(self,force=False):
        return self.related.advance_variant(force,load_all=self.load_all())


    def resume_loading(self):
        if self.search_progress.expansion_waiting:
            self.entry_advance_variant(force=True)
            return
        if self.search_progress.stalled_offset is not None or (self.search_progress.last_results and self.search_progress.last_results.page.next_offset is not None):
            offset = self.search_progress.stalled_offset if self.search_progress.stalled_offset is not None else self.search_progress.last_results.page.next_offset
            if self.search_progress.search_variants[self.search_progress.variant_index].limit and self.search_progress.variant_count >= self.search_progress.search_variants[self.search_progress.variant_index].limit:
                self.entry_advance_variant()
                return
            self.search_progress.stalled_offset = None
            self.search_progress.paused = False
            self.search_progress.search_aborted = False
            self.search_progress.load_halted = False
            self.entry_fetch_results(offset)


    def scheduled_fetch(self, generation, offset):
        if not self.tasks.closing and generation == self.search_progress.query_generation:
            self.search_progress.prefetch_pending = False
            self.entry_fetch_results(offset)


    def schedule_fetch(self, generation, offset):
        QTimer.singleShot(0, self.controls.dialog_parent, lambda: self.entry_scheduled_fetch(generation, offset))


    # Abnahme L, Punkt 4: kein Laden beim Scrollen mehr; weiter nur über „Nächste N“ oder „Alle laden“.


    def show_results(self, results, *, update_controls=True):
        self.search_progress.last_successful_at=__import__("time").time()
        self.related.record_success(results)
        self.controls.model.append(results)
        self.present_page(update_controls=update_controls)
        if update_controls:
            set_enabled(self.controls.cancel_button, self.search_progress.loading or self.tasks.action_id is not None, SearchPagingTexts.tr("No cancellable job is running."))
        if self.tasks.action_id is None:
            self.controls.status.setText(SearchPagingTexts.tr("Double-click to open a result. Sorting applies to loaded results within search groups."))

    # Runde S-b1 (2): Seiten, die schnell nacheinander kommen, gebündelt zeigen ------------------
    def present_page(self, *, update_controls=True):
        """Zähler und Liste höchstens einmal je ``PRESENT_MS`` aktualisieren.

        Jede eingefügte Seite löst in Qt ``doItemsLayout`` aus, das den ganzen sichtbaren Bereich der
        Liste neu zeichnet, auch wenn die neuen Zeilen unterhalb liegen; dazu zählen Trefferfilter und
        Zähler alle geladenen Treffer. Kommt eine Seite innerhalb von ``PRESENT_MS`` nach der letzten
        Darstellung, wartet die Liste (``setUpdatesEnabled(False)``) und alles wird einmal nachgeholt."""
        from time import perf_counter

        since = (perf_counter() - getattr(self, '_presented_at', 0.0)) * 1000
        timer = getattr(self, '_present_timer', None)
        if since >= PRESENT_MS and (timer is None or not timer.isActive()):
            self.flush_presentation(update_controls=update_controls)
            return
        viewport = self.controls.table.viewport()
        if viewport.updatesEnabled():
            viewport.setUpdatesEnabled(False)
            self._held_viewport = viewport
        if timer is None:
            timer = self._present_timer = QTimer(self.controls.dialog_parent)
            timer.setSingleShot(True)
            timer.timeout.connect(self.flush_presentation)
        if not timer.isActive():
            timer.start(max(1, round(PRESENT_MS - since)))
        self.presentation_held = getattr(self, 'presentation_held', 0) + 1

    def finish_result_presentation(self):
        timer = getattr(self, '_present_timer', None)
        if timer is not None and timer.isActive():
            self.flush_presentation(final=True)
        else:
            self.refresh_facets(flush_pending=True)

    def flush_presentation(self, *, final=False, update_controls=True):
        from time import perf_counter

        timer = getattr(self, '_present_timer', None)
        if timer is not None:
            timer.stop()
        viewport = getattr(self, '_held_viewport', None)
        self._held_viewport = None
        if viewport is not None:
            from shiboken6 import isValid
            if isValid(viewport):
                viewport.setUpdatesEnabled(True)
        self.refresh_facets(coalesce=not final)
        if update_controls:
            self.update_load_controls()
        self._presented_at = perf_counter()


    def completed(self, identifier, kind, value):
        if kind == 'photos_search':
            current = self.photos_current(identifier)
            diagnostics.event('photos_result', count=len(value.rows), complete=bool(value.complete),
                              errors=len(value.errors), outcome='applied' if current else 'stale')
            if not current:
                self.settle_photos_status()
                self.update_load_controls()
                return True
            if current:
                self.search_progress.photos_id = None
                self.photos_result_outcome(value)
                from ...photos.api import PhotosUnavailable
                query = self.search_progress.query_filters
                if (not value.rows and value.errors and all(isinstance(error, PhotosUnavailable) for error in value.errors)
                        and query is not None and not query.photos):
                    self.set_photos_outcome('')
                if value.complete:
                    self.refresh_photo_indexes()
                if value.rows:
                    self.controls.model.append_rows(value.rows)
                    self.refresh_facets(coalesce=True)
                self.update_load_controls()
            return True
        if kind in {'related_single','dictionary_download'}:
            self.complete_related(identifier,kind,value);return True
        if kind == 'native_counts':
            # Der Auftrag bleibt beim Abbruch von S-d/S-e gültig, auch wenn die Seitengeneration wechselt.
            if identifier == self.search_progress.count_id:
                self.search_progress.native_counts = value
                self.search_progress.count_state = 'confirmed'
                self.search_progress.count_id = None
                self.entry_continue_after_count()
                self.update_load_controls()
            return True
        if kind == 'fetch':
            if identifier != self.search_progress.fetch_id:
                return True
            self.search_progress.fetch_id = None
            self.search_progress.fetched_variants.add(self.search_progress.variant_index)
            self.search_progress.loading = False
            if self.search_progress.variant_index == 0 and value.page.offset == 0:
                first_page_at = perf_counter()
                if hasattr(self.related, 'first_page_arrived'):
                    self.related.first_page_arrived()  # Teil S-c: Proben „Wie getippt nehmen“
                spelling_jobs = ()
                if hasattr(self.related, 'name_spellings_first_page'):
                    spelling_jobs = self.related.name_spellings_first_page() or ()
                self.wait_for_native_counts(first_page_at, spelling_jobs)
            self.search_progress.server_warning |= value.page.server_has_error or bool(value.page.unavailable_count)
            if not value.page.hits and (not self.search_progress.server_warning):
                self.search_progress.reported_total = value.page.total
                self.search_progress.last_results = value
                probe = (self.search_progress.variant_index, value.page.offset)
                if value.page.offset < value.page.total and self.search_progress.empty_probe != probe:
                    self.search_progress.empty_probe = probe
                    self.search_progress.end_state = 'checking'
                    diagnostics.event('search_end_probe', offset=value.page.offset, total=value.page.total)
                    self.search_progress.prefetch_pending = True
                    generation = self.search_progress.query_generation
                    self.entry_schedule_fetch(generation, value.page.offset)
                else:
                    self.search_progress.end_state = 'observed'
                    self.search_progress.empty_probe = None
                    diagnostics.event('search_end_observed', offset=value.page.offset, total=value.page.total, cache_count=self.controls.model.rowCount())
                    if not self.search_progress.memory_full:
                        self.entry_advance_variant()
                self.update_load_controls()
                return True
            if not value.page.hits and self.search_progress.server_warning:
                if self.search_progress.last_results is None:
                    self.search_progress.last_results = value
                else:
                    self.search_progress.last_results = replace(self.search_progress.last_results, page=replace(self.search_progress.last_results.page, total=value.page.total))
                self.search_progress.stalled_offset = value.page.offset
                self.search_progress.paused = True
                diagnostics.event('cache_stalled', offset=value.page.offset, total=value.page.total, cache_count=self.controls.model.rowCount(), has_error=value.page.server_has_error, unavailable=value.page.unavailable_count)
                self.busy(self.tasks.action_id is not None)
                self.controls.status.setText(SearchPagingTexts.tr("DSM returned an empty results page before the reported end. Loaded results are retained. Choose “Resume loading” to retry at the same position; open the diagnostic log in Settings."))
                return True
            self.search_progress.empty_probe = None
            self.search_progress.end_state = 'not_observed'
            self.search_progress.step_loaded += len(value.page.hits)  # Abnahme L, Punkt 1
            prepared=self.related.prepare_page(value)
            if prepared.message:
                self.search_progress.stalled_offset=value.page.offset;self.search_progress.paused=True
                self.controls.status.setText(prepared.message);self.update_load_controls();return True
            value=prepared.complete
            self.connection_confirmed.emit();self.search_progress.last_results=value
            # Refresh the footer after deciding what follows this page. In the
            # middle of the callback, neither loading nor prefetch is active.
            self.entry_show_results(prepared.visible, update_controls=False)
            if self.search_progress.variant_index == 0 and value.page.offset == 0:
                import time
                self.search_progress.first_visible_page_at = time.monotonic()
            diagnostics.event('cache_append', cache_count=self.controls.model.rowCount(), total=value.page.total, offset=value.page.offset)
            generation = self.search_progress.query_generation
            limited=self.related.limit_reached(value.page)
            memory = self.search_progress.memory
            if memory is not None and memory.reached:
                # Abnahme L, Punkt 6: nach jeder Seite geprüft; das Laden hört auf, keine Knöpfe.
                self.search_progress.memory_full = True
                diagnostics.event('result_memory_full', used_bytes=memory.used, limit_bytes=memory.limit_bytes,
                                  cache_count=self.controls.model.rowCount())
            elif (value.page.next_offset is None or limited) and (not self.search_progress.server_warning):
                if self.entry_advance_variant():
                    return True
            elif value.page.next_offset is not None and self.related.can_continue(self.load_all()):
                self.search_progress.prefetch_pending = True
                self.entry_schedule_fetch(generation, value.page.next_offset)
                set_enabled(self.controls.cancel_button, True, SearchPagingTexts.tr("No cancellable job is running."))
            elif value.page.next_offset is not None:
                self.search_progress.step_done = True  # Abnahme L, Punkt 2: „Ladeschritt fertig“

            self.update_load_controls()
            return True
        return False


    def failed(self, identifier, kind, text, expired):
        if kind == 'photos_search':
            current = self.photos_current(identifier)
            diagnostics.event('photos_result', count=0, complete=False, errors=1,
                              outcome='applied' if current else 'stale')
            if current:
                self.search_progress.photos_id = None
                self.set_photos_outcome('failed')
            else:
                self.settle_photos_status()
            self.update_load_controls()
            return True
        if self.related.failed(kind,text):return True
        if kind == 'native_counts':
            if identifier == self.search_progress.count_id:
                self.search_progress.count_id = None
                self.search_progress.count_state = 'unavailable'
                self.search_progress.count_error = text
                self.entry_continue_after_count()
                self.update_load_controls()
            return True
        return False
