"""Counts, loading state, notices and buttons of the running search."""
from ..result_merging import projected_photo_rows
from ..result_filter_labels import fill, filter_labels
from ..theme import set_enabled
from PySide6.QtCore import QObject
from ...errors import SearchError
from ...formatting import number
from ... import diagnostics
from dataclasses import dataclass
from ...search.result_filters import ResultFilters
from typing import Any, Callable, NamedTuple
from .search_context import SearchContext
from .state import optional, defined
from .workspace_view import aborted_text


class SearchPresentationTexts(QObject):
    pass


def update_label(label, text):
    """Only on a change; every ``setText`` repaints the label."""
    if label.text() != text:
        label.setText(text)


def of_results(count):
    """All results after "of": German needs the dative ("von 5 Treffern")."""
    #: Used in "Result filters apply to 3 of 5 results." and "3 of 5 results are sorted."
    return SearchPresentationTexts.tr("%Ln result(s)", "after of", count)


def drive_scope(query):
    if query.labels:
        return SearchPresentationTexts.tr("Synology Drive (all areas)")
    if query.where == 'mydrive':
        return SearchPresentationTexts.tr("Synology Drive (My Files)")
    return SearchPresentationTexts.tr("Shared with me")


def source_count(hits, source, *, directory):
    return sum(hit.source == source and bool(hit.is_dir) == directory for hit in hits)


class NativeCount(NamedTuple):
    """File count of the NAS as shown: ``files`` is ``None`` while unknown."""
    files: int | None
    state: str
    lower_bound: int | None
    minimum: bool = False


RELEVANCE_COLUMN = 5  # "Relevance" column (``sort_menu.py``)


@dataclass
class SearchPresentationControls:
    cancel_button: Any
    connection_notice: Any
    empty_notice: Any
    filter_scope_notice: Any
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
    saved_store: Any
    search_bar: Any
    search_button: Any
    search_history: Any
    search_state: Any
    status: Any
    total: Any

    @classmethod
    def from_controls(cls, controls):
        from dataclasses import fields
        return cls(**{field.name: getattr(controls, field.name) for field in fields(cls)})



@dataclass(frozen=True)
class SearchPresentationActions:
    entry_update_results_heading: Callable[..., object]
    entry_universal_count: Callable[..., object]
    entry_filter_scope_sentence: Callable[..., object]
    entry_count_presentation: Callable[..., object]
    maybe_probe_related: Callable[..., object]
    restore_results_workspace: Callable[..., object]
    search_running: Callable[..., object]
    show_offline: Callable[..., object]
    is_offline: Callable[..., object]


class SearchPresentation:
    def __init__(self, controls, context: SearchContext, actions: SearchPresentationActions, related):
        self.entry_count_presentation = actions.entry_count_presentation
        self.entry_filter_scope_sentence = actions.entry_filter_scope_sentence
        self.entry_universal_count = actions.entry_universal_count
        self.entry_update_results_heading = actions.entry_update_results_heading
        self.controls = controls
        self.maybe_probe_related = actions.maybe_probe_related
        self.query_state = context.query_state
        self.related = related
        self.restore_results_workspace = actions.restore_results_workspace
        self.runtime = context.runtime
        self.search_progress = context.search_progress
        self.search_running = actions.search_running
        self.services = context.services
        self.show_offline = actions.show_offline
        self.tasks = context.tasks
        self.is_offline = actions.is_offline
        self.controls.search_bar.syntax_blocked_changed.connect(self.update_results_heading)


    def loaded_completely(self):
        """Condition 1 of the fast path: the whole result set is in RAM."""
        return bool(self.controls.search_state.active is not None and self.search_progress.last_results is not None and (self.search_progress.end_state == 'observed') and (not self.search_progress.search_aborted) and (not self.search_progress.server_warning) and (self.search_progress.stalled_offset is None) and (not self.search_progress.loading) and (not self.search_progress.prefetch_pending) and (self.tasks.action_id is None) and (self.search_progress.variant_index == 0) and (len(self.search_progress.search_variants) == 1) and (not self.search_progress.memory_full))

    def count_presentation(self):
        """All numbers and states of the search for the footer and the details."""
        from ...search.count_presentation import CountPresentation
        progress = self.search_progress
        active = self.controls.search_state.active
        query = active.query if active else self.controls.nas_filters.base
        drive = optional(self.services, 'drive', None)
        only_drive = bool(query.labels or query.where in {'shared', 'mydrive'})
        universal = not (only_drive or query.photos and not query.text)
        hits = [hit for hit, _ in projected_photo_rows(self.controls.model)]
        native = self.native_count(hits, universal)
        account_failures = getattr(progress.last_results, 'account_failures', ())
        count_error = progress.count_error
        if account_failures:
            count_error = SearchPresentationTexts.tr("Search incomplete for %1").replace("%1", ", ".join(account_failures))
        loading = self.counts_loading(drive, native.state)
        incomplete = self.counts_incomplete(drive, account_failures)
        universal_state, universal_open = self.universal_state(account_failures)
        photos_status = progress.photos_status
        return CountPresentation(
            files=source_count(hits, 'universal', directory=False),
            folders=source_count(hits, 'universal', directory=True),
            drive_files=source_count(hits, 'drive', directory=False),
            drive_folders=source_count(hits, 'drive', directory=True),
            visible=self.controls.proxy.visible_hits,
            native_file=native.files,
            native_minimum=native.minimum,
            native_lower_bound=native.lower_bound,
            count_state=native.state,
            count_error=count_error,
            count_canceled=progress.count_canceled,
            drive_enabled=bool(drive and drive.enabled),
            drive_scope=drive_scope(query),
            drive_status=drive.status if drive else '',
            drive_complete=bool(drive and drive.complete and not drive.running),
            drive_state=drive.outcome_caption() if drive else '',
            universal_applicable=universal,
            universal_state=universal_state,
            universal_open=universal_open,
            variants=max(1, len(progress.search_variants), progress.variant_index + 1),
            loading=loading,
            incomplete=incomplete,
            completed=not loading and not incomplete and self.end_reached(only_drive),
            searched=active is not None,
            local_filters=tuple(self.active_filter_names()),
            related_hidden=self.related_hidden(),
            photos_status=photos_status,
            photos_files=sum(hit.source == 'photos' for hit in hits) if photos_status else 0,
            photos_matches=sum(hit.from_photos for hit in hits) if photos_status else 0,
        )

    def native_count(self, hits, universal):
        """Files counted by the NAS; files that the list shows as one result count once."""
        progress = self.search_progress
        state = progress.count_state
        lower_bound = None
        if state == 'pending' and progress.count_id is None:
            lower_bound = sum(hit.source == 'universal' and not hit.is_dir and hit.variant_index == 0 for hit in hits)
        if progress.native_counts is None or not universal:
            return NativeCount(None, state, lower_bound)
        files = progress.native_counts.file
        model = self.controls.model
        if getattr(self.runtime, 'account_search', None) is not None:
            files = max(0, files - sum(max(0, len(hit.universal_accounts) - 1) for hit, _ in model.rows if not hit.is_dir))
        files = max(0, files - sum(
            model.rows[raw][0].source == 'universal' and model.rows[primary][0].source == 'universal'
            for raw, primary in model.photo_primary.items()))
        # Normal Indicate plus the new files from the filename and content spellings; "at least" if a
        # variant search delivered 100 results. While these searches are running, the number is not final
        # yet ("counting …").
        if self.related.spellings_pending():
            return NativeCount(None, 'pending', lower_bound)
        return NativeCount(files + self.related.spelling_extra_files(), state, lower_bound,
                           self.related.spelling_minimum())

    def counts_loading(self, drive, count_state):
        progress = self.search_progress
        return (progress.loading or progress.prefetch_pending or count_state == 'pending'
                or bool(drive and drive.running) or progress.photos_id is not None)

    def end_reached(self, only_drive):
        progress = self.search_progress
        return ((only_drive or progress.end_state == 'observed')
                and not progress.expansion_waiting and not progress.expansion_limited)

    def counts_incomplete(self, drive, account_failures):
        progress = self.search_progress
        return (progress.search_aborted or progress.memory_full or progress.nas_end is not None
                or progress.stalled_offset is not None or progress.server_warning or bool(account_failures)
                or (progress.paused and progress.end_state != 'observed')
                or bool(drive and drive.incomplete) or progress.photos_outcome in {'incomplete', 'failed'})

    def universal_state(self, account_failures):
        """(Loading status of Universal Search, whether more results are possible)."""
        progress = self.search_progress
        if progress.universal_error:
            return SearchPresentationTexts.tr("failed"), True
        if progress.loading or progress.prefetch_pending:
            return SearchPresentationTexts.tr("in progress"), True
        if progress.search_aborted and progress.end_state != 'observed':
            return SearchPresentationTexts.tr("canceled"), True
        if (progress.stalled_offset is not None or progress.server_warning or progress.expansion_limited
                or account_failures or progress.memory_full or progress.nas_end is not None or progress.step_done):
            return SearchPresentationTexts.tr("limited"), True
        if progress.end_state == 'observed':
            return SearchPresentationTexts.tr("complete"), False
        if progress.paused:
            return SearchPresentationTexts.tr("limited"), True
        return SearchPresentationTexts.tr("not yet confirmed"), True

    def active_filter_names(self):
        filters = self.controls.proxy.filters
        defaults = ResultFilters().to_dict()
        labels = filter_labels()
        fallback = SearchPresentationTexts.tr("Recycle bin")
        names = [labels.get(key, fallback) for key, value in filters.to_dict(save=False).items()
                 if key != 'exclude_recycle' and value != defaults.get(key, '')]
        if filters.exclude_recycle:
            names.append(SearchPresentationTexts.tr("Hide recycle bin"))
        if self.controls.proxy.nas_predicate is not None:
            names.append(SearchPresentationTexts.tr("changed search filters on loaded results"))
        return names

    def related_hidden(self):
        """Results that only hidden related terms found."""
        excluded = self.controls.proxy.inner.excluded_variants
        if not excluded:
            return 0
        return sum(hit.source == 'universal' and set(hit.variant_matches or (hit.variant_index,)) <= excluded
                   for hit, _ in self.controls.model.rows)

    def update_results_heading(self):
        self.controls.results_heading.setText(SearchPresentationTexts.tr("Search results"))
        header=getattr(self.controls.results_heading,'pane_header',None)
        if header:
            detail = (SearchPresentationTexts.tr("not searched") if self.controls.search_bar.syntax_blocked is True
                      else SearchPresentationTexts.tr("%Ln result(s)", "", self.controls.model.logical_count))
            header.set_detail(detail)
        header=getattr(self.controls.filters,'pane_header',None)
        if header:
            #: Results shown after the result filters, of all loaded results.
            header.set_detail(fill(SearchPresentationTexts.tr("%1 of %2"), self.controls.proxy.visible_hits,
                                   self.controls.model.logical_count))
        self.controls.results_heading.setToolTip('')
        self.controls.results_heading.show()
        self.controls.total.setToolTip('')

    def universal_count(self):
        return sum((hit.source == 'universal' for hit, path in self.controls.model.rows))

    def filter_scope_sentence(self):
        from ...storage_status import availability_text
        selection=self.controls.proxy.filters.availability
        if selection=='all':return SearchPresentationTexts.tr("Applies to loaded results.")
        hidden=max(0,self.controls.model.logical_count-self.controls.proxy.visible_hits)
        return (SearchPresentationTexts.tr("Availability: %1. %Ln loaded entries hidden by active result filters.", "", hidden)
                .replace("%1", availability_text(selection)))

    # Loading state and buttons in the footer -----------------------------------------------------------
    def end_text(self):
        """End caused by memory or the NAS; then there are no buttons."""

        progress = self.search_progress
        if progress.memory_full:
            return SearchPresentationTexts.tr("incomplete: memory limit reached, narrow the search")
        if progress.nas_end is not None:
            return SearchPresentationTexts.tr("incomplete: the NAS returns no more results after %Ln, narrow the search", "", progress.nas_end)
        drive = optional(self.services, 'drive', None)
        return drive.end_message if drive else ""

    def retry_needed(self):
        """Temporary error, or the NAS stopped in the middle of the list: "Retry"."""
        progress = self.search_progress
        return bool(progress.universal_error) or progress.stalled_offset is not None or progress.server_warning

    def load_state_text(self, more, counting):
        """(State for details and footer, visible state on the right of the footer, its key)."""
        progress = self.search_progress
        running = progress.loading or progress.prefetch_pending or progress.photos_id is not None
        ended = self.end_text()
        visible = ''
        visible_key = ''
        if running:
            # From the first page on, the rest loads in the background (only the footer says so).
            # This takes priority over the count, which the summary shows ("counting …").
            state = SearchPresentationTexts.tr("Loading more results …") if self.controls.model.rows else SearchPresentationTexts.tr("loading …")
        elif ended:
            state = visible = ended
            visible_key = 'memory' if progress.memory_full else 'nas_end'
        elif counting:
            state = SearchPresentationTexts.tr("counting native results …")
        elif more and self.retry_needed():
            state = SearchPresentationTexts.tr("Loading incomplete. Retry from the same position.")
        elif more and getattr(progress, 'load_halted', False):
            visible_key = "stopped"
            state = visible = SearchPresentationTexts.tr("Loading stopped")
        elif more and progress.step_done:
            visible_key = "step_complete"
            state = visible = SearchPresentationTexts.tr("Loading step complete")
        elif more:
            state = SearchPresentationTexts.tr("Loading paused")
        elif progress.end_state == 'observed':
            state = SearchPresentationTexts.tr("End of results observed")
        else:
            state = SearchPresentationTexts.tr("End of results not yet confirmed")
        if progress.end_state == 'checking' and not running:
            state = SearchPresentationTexts.tr("Empty page; checking for end of results")
        return state, visible, visible_key

    def present_load_buttons(self, more, visible_state, visible_key):

        progress = self.search_progress
        running = progress.loading or progress.prefetch_pending
        label = self.controls.load_state
        if label.text() != visible_state:
            label.setText(visible_state)
        label.setVisible(bool(visible_state))
        label.setProperty("loadState", visible_key)
        offer = bool(more and not running and not self.end_text() and self.tasks.action_id is None)
        retry = offer and self.retry_needed()
        step = self.related.load_step()
        next_button = self.controls.next_button
        caption = SearchPresentationTexts.tr("Next %1").replace("%1", number(step))
        if next_button.text() != caption:
            next_button.setText(caption)
        next_button.setProperty("loadCommand", "next")
        next_button.setVisible(bool(offer and not retry and step))
        more_button = self.controls.more_button
        # After a temporary error the same button continues at the same position.
        caption = SearchPresentationTexts.tr("Retry") if retry else SearchPresentationTexts.tr("Load all")
        if more_button.text() != caption:
            more_button.setText(caption)
        more_button.setToolTip(SearchPresentationTexts.tr("Retry Universal Search from the same position") if retry
                               else SearchPresentationTexts.tr("Load all remaining results"))
        more_button.setProperty("loadCommand", "retry" if retry else "all")
        more_button.setVisible(offer)
        set_enabled(more_button, offer, SearchPresentationTexts.tr("More results can be loaded once the current request finishes, if another page is available."))

    def update_load_controls(self):
        """Refresh footer, notices and details after every change of the search."""
        progress = self.search_progress
        more = self.more_available()
        self.present_running_search()
        state, visible_state, visible_key = self.load_state_text(more, progress.count_state == 'pending')
        self.present_load_buttons(more, visible_state, visible_key)
        total = progress.last_results.page.total if progress.last_results else 0
        total, _ = self.related.summary_total(self.universal_count(), total, more)
        presentation = self.entry_count_presentation()
        self.store_finished_counts(presentation)
        self.present_filter_scope(presentation)
        self.present_scope_notice(presentation)
        update_label(self.controls.total, presentation.heading() + ' · ' + state)
        self.entry_update_results_heading()
        reason, text = self.empty_state(presentation)
        self.controls.empty_notice.setProperty("emptyReason", reason)
        update_label(self.controls.empty_notice, text)
        original_files = sum(not hit.is_dir and hit.variant_index == 0 and hit.source == 'universal'
                             for hit, _ in self.controls.model.rows)
        self.present_progress(presentation, original_files)
        self.present_details(presentation, original_files, total)
        self.present_drive(presentation, waiting=reason == 'spellings')
        self.present_end(presentation)
        self.controls.result_status.extra += self.related.status_details(presentation.universal_applicable)
        self.present_empty_area(presentation, reason)
        self.related.update_notices(presentation.loading, presentation.loaded)
        self.controls.filters.present_empty(presentation.loaded, searched=self.controls.search_state.active is not None
                                            or progress.last_results is not None)
        if not presentation.loading and progress.end_state == 'observed':
            self.maybe_probe_related()
        if self.is_offline():
            self.show_offline()
        elif self.controls.connection_notice.blocked:
            self.restore_results_workspace()

    def more_available(self):
        progress = self.search_progress
        if progress.stalled_offset is not None:
            return True
        return progress.last_results is not None and (
            progress.last_results.page.next_offset is not None or progress.expansion_waiting)

    def present_running_search(self):
        progress = self.search_progress
        running = self.search_running()
        self.controls.search_bar.set_searching(running)
        self.related.update_meant_notice()  # "Did you mean" in the empty area
        if running:
            set_enabled(self.controls.search_button, True, SearchPresentationTexts.tr("Enter a search term or filter."))
        cancellable = (self.tasks.action_id is not None or progress.loading or progress.prefetch_pending
                       or progress.photos_id is not None or progress.count_state == 'pending')
        set_enabled(self.controls.cancel_button, cancellable, SearchPresentationTexts.tr("No cancellable job is running."))

    def store_finished_counts(self, presentation):
        """Write the final count once to the history entry and the saved search."""
        if not presentation.completed:
            return
        pending = optional(self.query_state, '_history_pending_identity', None)
        if pending and (not presentation.drive_enabled or presentation.drive_complete):
            try:
                self.controls.search_history.set_count(pending, presentation.loaded)
            except OSError:
                diagnostics.event('history_count_unavailable')
            self.query_state._history_pending_identity = None
        if self.search_progress.saved_count_recorded:
            return
        self.search_progress.saved_count_recorded = True
        name = optional(self.query_state, 'active_saved_name', '')
        if name:
            try:
                self.controls.saved_store.record_use(name, presentation.loaded, increment=False)
            except (OSError, SearchError):
                pass

    def present_filter_scope(self, presentation):
        try:
            sentence = self.entry_filter_scope_sentence()
        except Exception as error:
            from ..exceptions import report
            report(error)
            sentence = ''
        update_label(self.controls.filters.scope, sentence)
        self.controls.filters.set_photos_present(presentation.photos_status or presentation.loaded,
                                                 presentation.photos_matches)

    def present_scope_notice(self, presentation):
        """Notice that result filters or sorting apply only to a part of the results."""
        label = self.controls.filter_scope_notice
        scope, notice = self.partial_scope(presentation)
        label.setProperty("scopeState", scope)
        if not notice:
            label.hide()
            return
        progress = self.search_progress
        if not progress.memory_full and progress.nas_end is None:
            notice += SearchPresentationTexts.tr(" <a href=\"all\">Load all</a>")
        if label.property('scope_text') != notice:
            from ..theme import rich_text
            label.setProperty('scope_text', notice)
            rich_text(label, notice)
        label.show()

    def partial_scope(self, presentation):
        """((kind, loaded, overall), notice), or (None, '') while everything is loaded."""
        loaded = presentation.loaded
        overall = presentation.native_file if presentation.native_file is not None else self.search_progress.original_total
        if overall <= loaded:
            return None, ''
        if self.result_filters_active():
            #: %2 is a text such as "5 results".
            notice = SearchPresentationTexts.tr("Result filters apply to %1 of %2.").replace("%2", of_results(overall)).replace("%1", number(loaded))
            return ('filtered', loaded, overall), notice
        # When sorting by date, name, size or type, the app sorts only the loaded results and says so in the
        # same place as the notice about the result filters. Changing the sorting loads nothing more; no
        # notice for relevance.
        if self.controls.proxy.inner.sortColumn() not in (-1, RELEVANCE_COLUMN):
            #: %1 is a text such as "5 results".
            notice = SearchPresentationTexts.tr("%Ln of %1 are sorted.", "", loaded).replace("%1", of_results(overall))
            return ('sorted', loaded, overall), notice
        return None, ''

    def result_filters_active(self):
        defaults = ResultFilters().to_dict()
        current = self.controls.proxy.filters.to_dict(save=False)
        return (any(value != defaults.get(key, '') for key, value in current.items())
                or bool(self.search_progress.excluded_variants))

    def empty_state(self, presentation):
        """(Reason, text) for the area without results; both empty while results are visible."""
        progress = self.search_progress
        if presentation.loaded:
            if self.controls.proxy.visible_hits:
                return '', ''
            return 'filtered', SearchPresentationTexts.tr("No results match the current result filters. Reset the result filters.")
        if progress.last_results is not None and self.related.spellings_pending():
            return 'spellings', self.related.spelling_wait_text()
        if progress.search_aborted and progress.end_state != 'observed' and not progress.loading:
            return 'aborted', aborted_text()
        if progress.last_results:
            return 'no_results', SearchPresentationTexts.tr("No documents found. Change the search text or broaden the filters.")
        return 'loading' if presentation.loading else '', ''

    def present_progress(self, presentation, original_files):
        progress = self.controls.progress
        active = presentation.loading
        percentage = presentation.percentage_allowed(original_files)
        if active and not percentage:
            maximum = 0
            text = SearchPresentationTexts.tr("Loading in progress")
            tip = SearchPresentationTexts.tr("Loading in progress. See Details for counts by source.")
        else:
            maximum = max(1, presentation.native_file if percentage else presentation.files)
            #: %v is the progress so far; the progress bar fills it in, like %p.
            text = (SearchPresentationTexts.tr("%v / %n file(s) (%p%)", "", maximum) if active
                    else SearchPresentationTexts.tr("%n file(s) loaded", "", original_files))
            tip = SearchPresentationTexts.tr("Universal Search: cached files from the original search, excluding folders and Drive.")
        if progress.format() != text:
            progress.setFormat(text)
        if progress.toolTip() != tip:
            progress.setToolTip(tip)
        if not active and not progress.isHidden():
            progress.hide()
        if progress.maximum() != maximum:
            progress.setRange(0, maximum)
        if maximum and progress.value() != original_files:
            # QProgressBar.setValue can repaint the backing store synchronously.
            # Queue the next paint instead, after the rest of the footer is updated.
            defer_repaint = progress.isVisible() and progress.updatesEnabled()
            if defer_repaint:
                progress.setUpdatesEnabled(False)
            try:
                progress.setValue(original_files)
            finally:
                if defer_repaint:
                    progress.setUpdatesEnabled(True)
        if active and progress.isHidden():
            progress.show()

    def present_details(self, presentation, original_files, total):
        progress = self.search_progress
        details = self.controls.result_status
        native_file = presentation.native_file
        details.present(
            files=presentation.files,
            folders=presentation.folders,
            visible=self.controls.proxy.visible_hits,
            total=progress.original_total if progress.variant_index else total,
            variants=presentation.variants,
            native_counts=progress.native_counts if presentation.universal_applicable else None,
            count_state=progress.count_state,
            count_error=progress.count_error,
            end_state=progress.end_state,
            loading=presentation.loading,
            incomplete=presentation.incomplete,
            mismatch=native_file is not None and progress.end_state == 'observed' and original_files != native_file,
            presentation=presentation,
        )
        if progress.universal_error and presentation.universal_applicable:
            details.extra += SearchPresentationTexts.tr("\nUniversal Search, error: %1").replace("%1", progress.universal_error)
        if getattr(progress.last_results, 'account_failures', ()):
            details.extra += '\n' + presentation.count_error

    def present_drive(self, presentation, *, waiting):
        if not defined(self.services, 'drive'):
            return
        drive = self.services.drive
        drive.update_sections(presentation=presentation)
        if not drive.running:
            return
        set_enabled(self.controls.cancel_button, True, SearchPresentationTexts.tr("No cancellable job is running."))
        if presentation.drive_enabled and not waiting:
            self.controls.empty_notice.setText('')

    def present_end(self, presentation):
        """Status line once the end is confirmed or related results are hidden."""
        progress = self.search_progress
        if (not presentation.loading and progress.end_state == 'observed'
                and not progress.server_warning and progress.stalled_offset is None):
            self.controls.status.setText(SearchPresentationTexts.tr("Search complete."))
            if presentation.universal_applicable:
                self.controls.result_status.extra += SearchPresentationTexts.tr("\nEnd of results observed from an empty page; native result count is evaluated independently.")
        hidden = presentation.related_hidden
        if hidden:
            self.controls.status.setText(SearchPresentationTexts.tr("%Ln result(s), including %1 hidden by Related terms", "", self.controls.model.logical_count).replace("%1", number(hidden)))

    def present_empty_area(self, presentation, reason):
        text = self.controls.empty_notice.text()
        self.controls.empty_notice.setVisible(bool(text))
        self.controls.connection_notice.present(
            text,
            initial=self.controls.search_state.active is None and self.search_progress.last_results is None,
            loading=presentation.loading or reason == 'spellings',
            aborted=reason == 'aborted',
        )
