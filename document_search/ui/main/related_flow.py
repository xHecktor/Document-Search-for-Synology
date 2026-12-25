"""Bounded related searches with declared widgets, shared data and output signals."""
from __future__ import annotations
from dataclasses import dataclass,replace
from typing import Any, TYPE_CHECKING


from PySide6.QtCore import QObject, Signal, QTimer, Qt


class RelatedFlowTexts(QObject):
    pass


if TYPE_CHECKING:
    pass
from ..workers import Task
from .runtime import Runtime
from .spelling_flow import SpellingFlow
from .spelling_warmup import SpellingWarmup
from .spelling_setup import SpellingSetupFlow
from .search_meant import MeantWords
from .load_steps import LoadStepFlow
from .search_typed import TypedOffers
from .search_name_spellings import NameSpellings
from .search_content_spellings import ContentSpellings
from .tasks import TaskBus
from .state import SearchProgress
from ...formatting import number
from ...search.nas_query import NasQuery
from ...search.expansion import variant_counts, variant_language_labels


@dataclass(frozen=True)
class RelatedControls:
    panel: Any
    search_bar: Any
    few_notice: Any
    model: Any
    proxy: Any
    search_state: Any
    search_input: Any
    spelling_notice: Any


@dataclass(frozen=True)
class VariantRequest:
    query: NasQuery
    size: int
    query_id: str
    serial: int


@dataclass(frozen=True)
class PreparedPage:
    complete: Any
    visible: Any
    message: str=''


from .search_words import SearchWords


def from_dictionary(variant):
    """Terms from dictionaries and word forms; the others were added by hand."""
    return bool(variant.category or variant.is_word_form)


def planned_words(text):
    """Words of the search text that are long enough for related terms."""
    from ...search.expansion import expansion_words

    return tuple(word for word in expansion_words(NasQuery(text=text, expand=True))
                 if sum(char.isalpha() for char in word) >= 3)


def plan_with_dictionary(planner, query, words, cancelled):
    """In the background: (word data that was read, variants, language labels)."""
    from ...search.expansion import dictionary_spellings

    dictionary = planner.dictionary
    if dictionary is None:
        return {}, planner.build_plan(query, vocabulary=dict.fromkeys(word.casefold() for word in words)), {}
    rows = dictionary.read_words(words, cancelled) if dictionary.sources_ready else {}
    data = {word.casefold(): rows.get(word.casefold()) or dictionary.word_data(word) for word in words}
    # Plan in the spelling of the dictionary (in the background).
    variants = planner.build_plan(dictionary_spellings(query, dictionary), vocabulary=data)
    if hasattr(dictionary, 'warm_frequencies'):
        # Read the frequencies of the terms in the background (the menu sorts from memory).
        dictionary.warm_frequencies((variant.related_word, term_language(variant, data, dictionary))
                                    for variant in variants[1:] if variant.related_word)
    return rows, variants, variant_language_labels(dictionary, variants, vocabulary=data)


def term_language(variant, data, dictionary):
    source = data.get(variant.source_word.casefold())
    return (variant.meaning.language if variant.meaning else '') or source and source.language or dictionary.languages.unmarked


class RelatedFlow(QObject, LoadStepFlow, SearchWords, MeantWords, TypedOffers, ContentSpellings, NameSpellings, SpellingFlow, SpellingWarmup, SpellingSetupFlow):
    KINDS=frozenset({'related_single','dictionary_download'})
    dictionary_changed=Signal()
    results_ready=Signal(object)
    refresh_requested=Signal()
    interpretation_changed=Signal()
    remembered_changed=Signal()
    schedule_requested=Signal(int,int)
    spelling_search_requested=Signal()
    spelling_suggestions_ready = Signal(str, object)

    def __init__(self,runtime: Runtime,tasks: TaskBus,controls: RelatedControls,progress: SearchProgress):
        super().__init__(controls.panel)
        self.runtime=runtime;self.tasks=tasks;self.controls=controls;self.search_progress=progress
        self.offline=True;self.preview_words=None;self.previewing=True;self.single_inflight=set()
        self.preview_timer=QTimer(self);self.preview_timer.setSingleShot(True);self.preview_timer.setInterval(300);self.preview_timer.setTimerType(Qt.TimerType.PreciseTimer);self.preview_timer.timeout.connect(self.preview_due)
        self._preview_task = None
        controls.search_input.textChanged.connect(self.input_changed)
        controls.panel.enable_requested.connect(lambda:controls.search_bar.expand_check.setChecked(True))
        if runtime.related:runtime.related.changed.connect(self.store_changed)
        self.spelling_result = None
        self.spelling_task = None
        self.spelling_pending = None
        self.spelling_ignored = set()
        bar = controls.search_bar
        if hasattr(bar, 'word_line'):
            controls.search_input.textChanged.connect(self.clear_spelling)
            # The "Searching for:" line has word states and menus from the start.
            bar.words_provider = self.line_items
            bar.words_rendered = self.words_rendered
            bar.auto_terms = self.auto_terms
        self.setup_warm_up()
        self.setup_meant()  # replacing words in the field
        self.setup_name_spellings()  # spellings in the filename
        # Each word is checked once it is finished (kit.SearchField.word_finished).
        if hasattr(controls.search_input, 'word_finished'):
            controls.search_input.word_finished.connect(self.word_finished)

    def schedule_sources(self):
        if self.tasks.closing or getattr(self, '_sources_scheduled', False):
            return
        self._sources_scheduled = True
        self._source_start_timer = QTimer(self)
        self._source_start_timer.setSingleShot(True)
        self._source_start_timer.timeout.connect(self.load_sources)
        self._source_start_timer.start(0)

    def cancel_source_reads(self):
        timer = getattr(self, '_source_start_timer', None)
        if timer is not None:
            timer.stop()
        self._source_request = None
        if self.tasks.closing:
            self.cancel_warm_up()
        for task in getattr(self, '_source_reads', ()):
            task.cancelled.set()
        self._source_reads = []
        self.stop_wordlists()  # new dictionary state or shutdown

    def load_sources(self, *, include_open=True):
        if self.tasks.closing:
            return
        from ..deferred import submit

        dictionary = self.runtime.dictionary
        owner = self.controls.panel
        executable = self.runtime.config.office_executable
        dictionary.sources_ready = False
        dictionary.invalidate_vocabulary()
        previous_lookup = dictionary.lookup
        previous_pairs = dictionary.wikdict_details.copy()

        def publish_open(data):
            if (self.tasks.closing or self._source_request is not request or self.runtime.dictionary is not dictionary
                    or dictionary.lookup is not previous_lookup or dictionary.lookup):
                return
            dictionary._active_path, dictionary.lookup, dictionary._open_senses, dictionary.program_data = data
            dictionary.open_size = dictionary.program_data[3]
            dictionary.invalidate_vocabulary()
            self.dictionary_changed.emit()
            self.refresh_after_source_load()

        def publish_sources(data):
            if (self.tasks.closing or self._source_request is not request or self.runtime.dictionary is not dictionary
                    or executable != self.runtime.config.office_executable):
                return
            (dictionary.mythes, dictionary.spelling, statuses), repairs = data
            for code in previous_pairs.keys() | dictionary.wikdict_details.keys():
                current = dictionary.wikdict_details.get(code)
                if current != previous_pairs.get(code):
                    if current is None:
                        statuses.pop(code, None)
                    else:
                        statuses[code] = current
            dictionary.wikdict_details = statuses
            dictionary.wikdict_status = {code: info[0] for code, info in statuses.items()}
            dictionary.sources_ready = True
            dictionary.invalidate_vocabulary()
            self.dictionary_changed.emit()
            self.refresh_after_source_load()
            self.start_wordlists(restart=False)  # word lists of the selected languages (finished ones at once)
            self.resume_spelling()
            self.reset_warm_up()
            if repairs:
                from ..settings_dictionaries import repair_pairs
                repair_pairs(owner.window(), statuses, repairs)
            if dictionary.sources_waiting:
                self.read_sources(dictionary, executable, publish_sources)

        self.cancel_source_reads()
        request = self._source_request = object()
        if include_open or not dictionary.installed():
            self._source_reads.append(submit(owner, 'open_thesaurus_read', dictionary.open_thesaurus_snapshot, publish_open))
        self.read_sources(dictionary, executable, publish_sources, urgent=True)

    def refresh_after_source_load(self):
        text = self.controls.search_input.text().strip()
        if not text:
            return
        active = self.controls.search_state.active
        if active is not None and active.query.text == text and not self.search_progress.paused:
            if hasattr(self.controls.search_bar, 'word_line') and not self.preview_timer.isActive():
                self.start_spelling(active.query)
        else:
            self.store_changed()
            if hasattr(self.controls.search_bar, 'word_line') and not self.preview_timer.isActive():
                self.start_spelling(NasQuery(text=text))
            if hasattr(self.controls.search_bar, 'word_line') and not self.preview_timer.isActive():
                self.preview_timer.start()

    def request_vocabulary(self, words, finished):
        from ..deferred import submit

        dictionary = getattr(self.runtime, 'dictionary', None)
        if not dictionary or not getattr(dictionary, 'background', False) or not dictionary.needs_words(words):
            return False
        generation = dictionary.vocabulary_generation
        pending = getattr(self, '_vocabulary_jobs', None)
        if pending is None:
            pending = self._vocabulary_jobs = {}
        key = (generation, frozenset(word.casefold() for word in words))
        if key in pending:
            pending[key].append(finished)
            return True
        pending[key] = [finished]

        def publish(rows):
            callbacks = pending.pop(key, ())
            if generation == dictionary.vocabulary_generation:
                dictionary.publish_words(rows)
            for callback in callbacks:
                callback()

        submit(self.controls.panel, 'vocabulary_words', lambda event: dictionary.read_words(words, event),
               publish, lambda _: publish({}))
        return True

    def bind_term_actions(self):
        self.controls.panel.reload_requested.connect(self.search_related_term)
        self.controls.panel.group_toggled.connect(self.toggle_related_terms)
        self.controls.panel.reserve_toggled.connect(self.toggle_reserve)

    def set_online(self,online):self.offline=not online

    def universal_count(self):return sum(hit.source=='universal' for hit,_ in self.controls.model.rows)

    def cancel_search_work(self):
        self._pending_expansions = None
        self.cancel_typed_probes()  # a canceled probe means no offer
        self.cancel_name_spellings()  # both: spellings in the filename and in the content
        if self.spelling_task is not None:
            self.clear_spelling()
        for pending in self.tasks.jobs.values():
            if pending.kind=='related_single':pending.cancelled.set()

    def prepare(self,query):
        from ...search import search_load
        from ...search.expansion import SearchVariant

        search_load.begin()  # event ``search_load`` once per search start
        self.begin_load_step()
        self.previewing = False
        self.single_inflight.clear()
        self._panel_metadata = None
        self._search_choices = self.current_choices(query.text) if query.expand else {}
        self._preview_choices = {}
        # Similar terms are searched as an OR in the same search; without
        # planning after the start, the search must not wait for expansions
        # (otherwise it stayed "in progress" after every error).
        self._pending_expansions = None
        self.search_progress.search_variants = (SearchVariant(query, (query.text,), 0),)
        self.controls.model.variant_names={variant.index:variant.related_word for variant in self.search_progress.search_variants}
        self.search_progress.fetched_variants=set()
        self.search_progress.seen_batches=set();self.search_progress.seen_hits=set()
        self.search_progress.excluded_variants={v.index for v in self.search_progress.search_variants if v.excluded}
        self.controls.proxy.inner.excluded_variants=self.search_progress.excluded_variants
        self.search_progress.variant_index = 0
        self.search_progress.variant_count = 0
        self.search_progress.original_total = 0
        self.search_progress.expansion_limited = False
        self.search_progress.expansion_waiting = False
        self.controls.few_notice.hide()
        self.controls.spelling_notice.hide()
        self.prepare_typed_offers(query)  # probes after the first page
        self.prepare_name_spellings(query)  # variant searches after the first page
        self.prepare_content_spellings(query)  # spellings in the content after that

    def prepare_expansions(self, query, generation, *, load_all=lambda: False):
        from ...search.expansion import expansion_words

        def publish():
            if self.tasks.closing or generation != self.search_progress.query_generation:
                return
            variants = self.runtime.expansion_planner(selections=self._search_choices).plan(query)
            # Explicit searches may have added a row while the vocabulary loaded.
            existing = self.search_progress.search_variants
            keys = {(v.source_word.casefold(), v.related_word.casefold()) for v in existing}
            added = tuple(replace(v, index=index) for index, v in enumerate(
                (v for v in variants[1:] if (v.source_word.casefold(), v.related_word.casefold()) not in keys),
                start=len(existing)))
            if added:
                self.search_progress.search_variants = (*existing, *added)
                self.controls.model.variant_names.update({v.index: v.related_word for v in added})
                self.search_progress.excluded_variants.update(v.index for v in added if v.excluded)
            self._panel_metadata = None
            self._pending_expansions = None
            if (self.search_progress.end_state == 'observed' and not self.search_progress.loading
                    and not self.search_progress.memory_full
                    and not query.labels and query.where not in {'shared', 'mydrive'}):
                self.advance_variant(load_all=load_all())
            self.refresh_requested.emit()

        if generation == self.search_progress.query_generation:
            if not self.request_vocabulary(expansion_words(query), publish):
                publish()

    def current_choices(self, text):
        return getattr(self, '_preview_choices', {}) if getattr(self, '_choice_query', None) == text else {}

    def choose(self, word, term, checked):
        if self.runtime.config.remember_related_choices and self.runtime.related:
            self.runtime.related.choose(word, term, checked, notify=False)

    def advance_variant(self, force=False, *, load_all=False):
        if getattr(self, '_pending_expansions', None) is not None:
            return False
        next_index = next((variant.index for variant in self.search_progress.search_variants[
            self.search_progress.variant_index + 1:] if variant.index not in self.search_progress.excluded_variants
            and variant.index not in self.search_progress.fetched_variants and variant.index not in self.single_inflight), None)
        if next_index is None:
            self.search_progress.expansion_waiting = False
            self.refresh_requested.emit()
            return False
        if not force and not self.can_continue(load_all):
            # Loading step complete; "Next N" continues with this term.
            self.search_progress.expansion_waiting = True
            self.search_progress.step_done = not self.search_progress.memory_full
            self.refresh_requested.emit()
            return True
        self.search_progress.expansion_waiting = False
        self.search_progress.variant_index = next_index
        self.search_progress.end_state = 'not_observed'
        self.search_progress.empty_probe = None
        self.search_progress.variant_count = 0
        self.search_progress.query_context_serial = 0
        self.search_progress.paused = False
        self.search_progress.stalled_offset = None
        self.search_progress.prefetch_pending = True
        generation = self.search_progress.query_generation
        self.schedule_requested.emit(generation,0)
        self.refresh_requested.emit()
        return True

    def record_success(self,results):
        if self.runtime.related and results.page.hits:
            index=results.page.hits[0].variant_index
            if index and index<len(self.search_progress.search_variants):
                variant=self.search_progress.search_variants[index]
                if self.runtime.config.remember_related_choices or not (variant.category or variant.is_word_form):
                    self.runtime.related.record(variant.source_word, variant.related_word, len(results.page.hits))

    def summary_total(self,count,total,more):
        if self.search_progress.variant_index:
            total=max(count,self.search_progress.original_total)
            if self.search_progress.expansion_limited and self.search_progress.variant_index==len(self.search_progress.search_variants)-1:more=False
        return total,more

    def status_details(self, universal_applicable):
        if not self.search_progress.variant_index or not universal_applicable:return ''
        total=number(self.search_progress.last_results.page.total) if self.search_progress.last_results else RelatedFlowTexts.tr("unknown")
        return RelatedFlowTexts.tr("\nTechnical Search.total for this query: %1\nReturned for this query: %2").replace("%2", number(self.search_progress.variant_count)).replace("%1", total)

    def request_page(self,offset,load_all=False):
        from ...search.result_memory import page_size

        variant=self.search_progress.search_variants[self.search_progress.variant_index]
        progress=self.search_progress
        if progress.memory is not None and progress.memory.reached:
            progress.memory_full=True
            return None
        remaining=variant.limit-progress.variant_count if variant.limit else None
        size=page_size(offset,first_page=self.runtime.config.page_size,loaded_in_step=progress.step_loaded,
                       load_step=self.load_step(load_all),remaining=remaining)
        if size is None:
            if remaining is None or remaining>0:
                progress.step_done=True
            return None
        self.search_progress.query_context_serial+=1
        query_id=self.search_progress.query_context_id+str(self.search_progress.variant_index)
        serial=self.search_progress.query_context_serial
        if offset==0 and self.search_progress.variant_index==0:
            self.search_progress.first_search_request=dict(query=variant.query,size=size,query_id=query_id,serial=serial,offset=offset,directories_first=self.runtime.config.directories_first)
        return VariantRequest(variant.query,size,query_id,serial)

    def prepare_page(self,value):
        signature = (self.search_progress.variant_index, frozenset((hit.account_id, hit.share_path, hit.doc_id, hit.name) for hit in value.page.hits))
        if value.page.hits and signature in self.search_progress.seen_batches:
            return PreparedPage(None,None,RelatedFlowTexts.tr("DSM is repeating the same results page. Loading paused; loaded results are retained."))
        if value.page.hits:
            self.search_progress.seen_batches.add(signature)
        unique = []
        paths = []
        for hit, path in zip(value.page.hits, value.paths):
            identity = (self.search_progress.variant_index, hit.account_id, hit.source, hit.share_path, hit.doc_id)
            if identity not in self.search_progress.seen_hits:
                self.search_progress.seen_hits.add(identity)
                unique.append(hit)
                paths.append(path)
        if value.page.hits and (not unique):
            return PreparedPage(None,None,RelatedFlowTexts.tr("DSM is returning only previously loaded results. Loading paused; loaded results are retained."))
        self.search_progress.variant_count += len(value.page.hits)
        if self.search_progress.variant_index == 0:
            self.search_progress.original_total = value.page.total
        if self.search_progress.variant_index:
            hits = tuple(replace(hit, variant_index=self.search_progress.variant_index, variant_text=value.keyword,
                                 universal_accounts=()) for hit in value.page.hits)
            value = replace(value, page=replace(value.page, hits=hits))
        display_hits = tuple(replace(hit, variant_index=self.search_progress.variant_index, variant_text=value.keyword,
                                     universal_accounts=()) if self.search_progress.variant_index else hit for hit in unique)
        display = replace(value, page=replace(value.page, hits=display_hits), paths=tuple(paths))
        return PreparedPage(value,display)

    def limit_reached(self,page):
        variant = self.search_progress.search_variants[self.search_progress.variant_index]
        limited = bool(variant.limit and self.search_progress.variant_count >= variant.limit and (page.next_offset is not None))
        self.search_progress.expansion_limited |= limited
        return limited

    def update_notices(self,active,loaded):
        self.refresh_related_panel()

    def failed(self,kind,text):
        if kind in self.KINDS:
            if kind=='dictionary_download':
                self.runtime.dictionary.downloading=False;self.runtime.dictionary.last_error=text
                self.dictionary_changed.emit()
            if kind=='related_single':self.single_inflight.clear();self.refresh_related_panel()
            self.controls.panel.error.setText(text);self.controls.panel.error.show();return True
        return False

    def refresh_related_panel(self):
        panel=self.controls.panel
        if panel is None:return
        if self.previewing:
            return
        variants=self.search_progress.search_variants
        if getattr(self, '_pending_expansions', None) is not None:
            return
        if not self.controls.search_bar.expand_check.isChecked():panel.present_disabled();return
        active=self.controls.search_state.active
        metadata = getattr(self, '_panel_metadata', None)
        if metadata is None or metadata[0] is not variants:
            from ...search.expansion import expansion_words

            remembered = [(word, self.runtime.related.entry(word)) for word in expansion_words(active.query)
                          ] if active and self.runtime.related else []
            metadata = self._panel_metadata = (variants, remembered, variant_language_labels(getattr(self.runtime, 'dictionary', None), variants, remembered))
        _, remembered, labels = metadata
        counts=variant_counts(self.controls.model.rows)
        for variant in variants:
            if variant.index not in self.search_progress.fetched_variants:counts[variant.index]=None
            else:counts.setdefault(variant.index,0)
        panel.present(variants,counts,self.search_progress.excluded_variants,remembered=remembered,running=self.single_inflight,selected={v.index for v in variants} - self.search_progress.excluded_variants,
                      language_labels=labels, languages=self.document_languages(), categories={(v.source_word, v.related_word): v.category for v in variants})
        count=sum(v.index not in self.search_progress.excluded_variants for v in variants[1:])
        if self.controls.search_bar.related_count!=count:
            self.controls.search_bar.related_count=count;self.interpretation_changed.emit()

    def store_changed(self):
        self._panel_metadata = None
        self.remembered_changed.emit()
        self.preview_words = None
        if self.preview_timer.isActive():
            return
        if self.previewing or not self.controls.search_state.active:
            self.preview_related()
        else:
            self.refresh_related_panel()

    def input_changed(self, *_):
        if self._preview_task is not None:
            self._preview_task.cancelled.set()
            self._preview_task = None
        self.preview_words = None
        active = self.controls.search_state.active
        self.previewing = active is None or active.query.text != self.controls.search_input.text().strip()
        self.preview_timer.start()

    def preview_due(self):
        self.preview_related(background=True)
        if hasattr(self.controls.search_bar, 'word_line'):
            # The preview shows only checked words; each word is checked once it is finished.
            self.start_spelling(NasQuery(text=self.controls.search_input.text().strip()), check=False)

    def preview_related(self, *, vocabulary_prepared=False, background=False):
        from ...search.expansion import dictionary_spellings

        text = self.controls.search_input.text().strip()
        enabled = self.controls.search_bar.expand_check.isChecked()
        if not enabled and not background:
            self.controls.panel.present_disabled()
            return
        if text == self.preview_words or self.preview_timer.isActive() and not vocabulary_prepared:
            return
        self.preview_words = text
        if getattr(self, '_choice_query', None) != text:
            self._preview_choices = {}
        if not planned_words(text):
            self.preview_variants = ()
            if enabled:
                self.controls.panel.present_disabled()
            return
        active = self.controls.search_state.active
        self.previewing = not active or active.query.text != text
        planned = self.corrected_text(text)
        planner = self.runtime.expansion_planner(selections=self.current_choices(text).copy())
        if not background and (vocabulary_prepared or not getattr(planner.dictionary, 'background', False)):
            self.present_preview(text, planner.plan(dictionary_spellings(NasQuery(text=planned, expand=True), planner.dictionary)))
            return
        self.plan_in_background(text, planned, planner)

    def corrected_text(self, text):
        """Plan after the search too; the basis is the corrected text, so that
        "Related terms for <best suggestion>" has terms."""
        for (start, end), candidates in sorted(self.word_corrections(text).items(), reverse=True):
            text = text[:start] + candidates[0] + text[end:]
        return text

    def plan_in_background(self, text, planned, planner):
        from ...search.expansion import PlanningTerms
        from ..deferred import submit

        words = planned_words(planned)
        dictionary = planner.dictionary
        if self._preview_task is not None:
            self._preview_task.cancelled.set()
        if planner.store:
            planner.store = PlanningTerms.snapshot(planner.store, words, planner.remember_choices)
        generation = dictionary.vocabulary_generation if dictionary is not None else 0
        query = NasQuery(text=planned, expand=True)

        def publish(result):
            if (self.tasks.closing or self._preview_task is not task
                    or self.controls.search_input.text().strip() != text):
                return
            if dictionary is not self.runtime.dictionary or dictionary is not None and generation != dictionary.vocabulary_generation:
                self.preview_words = None
                self.preview_timer.start()
                return
            rows, variants, labels = result
            if dictionary is not None:
                dictionary.publish_words(rows)
            self.present_preview(text, variants, labels=labels)

        task = submit(self.controls.panel, 'vocabulary_preview',
                      lambda cancelled: plan_with_dictionary(planner, query, words, cancelled), publish)
        self._preview_task = task

    def present_preview(self, text, variants, *, labels=None):
        from ...search.expansion import expansion_words

        # Terms belong in the menu of the word ("Searching for" line).
        self.word_variants = (text, variants)
        # "Searching for" names terms that did not fit within the limit of 1024 characters.
        omitted = getattr(variants[0], 'omitted', ()) if variants else ()
        self.controls.search_bar.omitted_terms = (text, len(omitted))
        if self.controls.search_input.text().strip() == text:
            self.show_spelling()
            self.refresh_open_menu()  # add the similar terms of the chosen word
        active = self.controls.search_state.active
        if active and active.query.text == text:
            self.previewing = False
            return
        self.preview_variants = variants
        if not self.controls.search_bar.expand_check.isChecked():
            return
        count = sum(not variant.excluded for variant in variants[1:])
        if self.controls.search_bar.related_count != count:
            self.controls.search_bar.related_count = count
            self.interpretation_changed.emit()
        excluded = {variant.index for variant in variants if variant.excluded}
        remembered = [(word, self.runtime.related.entry(word))
                      for word in expansion_words(variants[0].query)] if self.runtime.related else []
        if labels is None:
            labels = variant_language_labels(getattr(self.runtime, 'dictionary', None), variants, remembered)
        self._preview_labels = labels
        self.controls.panel.present(variants, {}, excluded, remembered=remembered, preview=True,
                                    language_labels=labels, languages=self.document_languages(),
                                    categories={(v.source_word, v.related_word): v.category for v in variants})

    def toggle_reserve(self, word, term, checked):
        self.choose(word, term, checked)
        if checked and not self.previewing:
            self.search_related_term(word, term)

    def related_switch_changed(self,checked):
        if not checked:self.controls.panel.present_disabled()
        self.controls.proxy.inner.excluded_variants=self.search_progress.excluded_variants if checked else set(range(1,len(self.search_progress.search_variants)))
        self.controls.proxy.inner.invalidateFilter();self.controls.proxy.rebuild()
        self.controls.model.related_enabled=checked
        self.controls.proxy.presentationChanged.emit()
        if checked:
            self.preview_words=None;self.preview_related()
        self.controls.few_notice.hide()
        self.show_spelling()
        if checked and self.runtime.dictionary is not None and self.document_languages().german and not self.runtime.dictionary.installed() and not self.runtime.related.offered:
            self.runtime.related.offered=True;self.runtime.related.save();self.controls.panel.prompt.show()

    def download_dictionary(self):
        if self.runtime.dictionary is None or self.runtime.dictionary.downloading:return
        self.runtime.dictionary.downloading=True;self.runtime.dictionary.last_error=''
        self.dictionary_changed.emit()
        self.related_task('dictionary_download',lambda event:self.runtime.dictionary.download(event))
        self.controls.panel.error.setText(RelatedFlowTexts.tr("Loading dictionary …"));self.controls.panel.error.show()

    def related_task(self,kind,operation):
        self.tasks.request_id+=1;identifier=self.tasks.request_id
        task=Task(identifier,kind,operation)
        task.signals.completed.connect(self.tasks.completed.emit);task.signals.failed.connect(self.tasks.failed.emit);task.signals.finished.connect(self.tasks.finished.emit)
        self.tasks.jobs[identifier]=task;self.tasks.pool.start(task)
        return identifier

    def related_pages(self,variants,generation,event):
        from ...search.service import without_history
        with without_history():  # similar terms never go into the search history of the NAS
            return self._related_pages(variants,generation,event)

    def _related_pages(self,variants,generation,event):
        import secrets

        from ...search import search_load
        results=[]
        service = getattr(self.runtime, 'search_service', self.runtime.service)
        for variant in variants:
            if variant.excluded:continue
            offset=0;context=secrets.token_hex(8);serial=0;seen=set()
            while offset<1000 and not event.is_set():
                serial+=1
                with search_load.request('Term', cancelled=event):
                    page=service.search(variant.query.text,variant.query.mode,offset,event,size=min(100,1000-offset),filters=variant.query,query_id=context,query_serial=serial)
                if page.page.server_has_error:break
                if not page.page.hits:break
                signature=tuple((h.account_id,h.share_path,h.doc_id) for h in page.page.hits)
                if signature in seen:break
                seen.add(signature)
                hits=tuple(replace(hit,variant_index=variant.index,variant_text=variant.related_word or variant.query.text,variant_matches=(variant.index,), universal_accounts=()) for hit in page.page.hits)
                results.append(replace(page,page=replace(page.page,hits=hits)))
                offset+=len(hits)
        return generation,tuple(variants),results

    def maybe_probe_related(self, *, vocabulary_prepared=False):
        """No probe search; with few results only the notice "Only <n> results ·" with the
        link "Enable related terms"."""
        active=self.controls.search_state.active
        if (active is None or active.query.labels or active.query.where in {'shared','mydrive'} or active.query.expand
                or self.controls.search_bar.expand_check.isChecked() or self.offline or self.search_progress.search_aborted
                or self.search_progress.server_warning or self.universal_count()>=5):
            return
        bar=self.controls.search_bar
        few_text=getattr(bar,'few_text',None)
        count=self.universal_count()
        if few_text is not None:few_text.setText(RelatedFlowTexts.tr("Only %n result(s) ·", "", count))
        self.controls.few_notice.setText(RelatedFlowTexts.tr("Enable related terms"))
        self.controls.few_notice.show()
        self.show_spelling()

    def complete_related(self,identifier,kind,value):
        if kind=='dictionary_download':
            self.runtime.dictionary.invalidate_vocabulary()
            self.runtime.dictionary.downloading=False;self.runtime.dictionary.last_error=''
            self.controls.panel.prompt.hide();self.controls.panel.error.setText(RelatedFlowTexts.tr("Dictionary loaded."));self.controls.panel.error.show();self.dictionary_changed.emit();return
        generation,variants,results=value
        if generation!=self.search_progress.query_generation:return
        # There is no probe search (kind ``related_probe``) any more.
        completed={v.index for v in variants}
        self.search_progress.fetched_variants.update(completed)
        self.controls.proxy.inner.excluded_variants=self.search_progress.excluded_variants
        self.single_inflight.difference_update(v.index for v in variants)
        for result in results:self.results_ready.emit(result)
        self.refresh_related_panel();self.interpretation_changed.emit()

    def toggle_related_term(self, index, checked):
        self.toggle_related_terms((index,), checked)

    def toggle_related_terms(self, indices, checked):
        preview = self.previewing or not self.controls.search_state.active
        variants = getattr(self, 'preview_variants', ()) if preview else self.search_progress.search_variants
        if preview and variants and variants[0].query.text != self.controls.search_input.text().strip():
            return
        chosen = [variants[index] for index in indices if 0 < index < len(variants)]
        if not chosen:
            return
        store = self.runtime.related
        if self.runtime.config.remember_related_choices and store is not None:
            found = [variant for variant in chosen if from_dictionary(variant)]
            for variant in found:
                store.choose(variant.source_word, variant.related_word, checked, save=False)
            if found:
                store.save(notify=False)
        if preview:
            self.toggle_previewed_terms(variants, chosen, checked)
        else:
            self.toggle_searched_terms(chosen, checked)

    def toggle_previewed_terms(self, variants, chosen, checked):
        """Before the search: remember the choice for this text and show the plan with it."""
        text = self.controls.search_input.text().strip()
        if getattr(self, '_choice_query', None) != text:
            self._choice_query = text
            self._preview_choices = {}
        store = self.runtime.related
        excluded = False
        for variant in chosen:
            if from_dictionary(variant):
                self._preview_choices[variant.source_word.casefold(), variant.related_word.casefold()] = checked
            elif store is not None:
                store.exclude(variant.source_word, variant.related_word, not checked, save=False)
                excluded = True
        if excluded:
            store.save(notify=False)
        indices = {variant.index for variant in chosen}
        self.present_preview(text, tuple(replace(variant, excluded=not checked) if variant.index in indices
                                         else variant for variant in variants),
                             labels=getattr(self, '_preview_labels', None))

    def toggle_searched_terms(self, chosen, checked):
        """After the search: show or hide the results of the terms; search terms that were not searched yet."""
        progress = self.search_progress
        indices = {variant.index for variant in chosen}
        if checked:
            progress.excluded_variants.difference_update(indices)
        else:
            progress.excluded_variants.update(indices)
        self.apply_excluded_variants()
        original_loading = (progress.variant_index == 0 and self.can_continue()
                            and (progress.loading or progress.prefetch_pending))
        if checked and not original_loading and not self.offline:
            pending = tuple(variant for variant in chosen if from_dictionary(variant) and not self.search_known(variant.index))
            if pending:
                self.start_related_variants(pending)
        self.refresh_related_panel()
        self.interpretation_changed.emit()
        self.refresh_requested.emit()

    def search_known(self, index):
        """The results of this variant are loaded or being loaded."""
        progress = self.search_progress
        return index == progress.variant_index or index in progress.fetched_variants or index in self.single_inflight

    def apply_excluded_variants(self):
        proxy = self.controls.proxy
        proxy.inner.excluded_variants = self.search_progress.excluded_variants
        proxy.inner.invalidateFilter()
        proxy.rebuild()

    def add_related_term(self,term):
        if self.previewing:
            import re
            from ...search.related_terms import valid_word
            word=next((word for word in re.findall(r'[^\W\d_]+',self.controls.search_input.text()) if valid_word(word)),None)
            if word:self.runtime.related.add(word,term);self.preview_words=None;self.preview_related()
            return
        active=self.controls.search_state.active
        if active is None:return
        import re
        from ...search.related_terms import valid_word
        found=next((match for match in re.finditer(r'"(?:\\.|[^"\\])*"|\S+',active.query.text) if valid_word(match[0])),None)
        if found is None:return
        word=found[0]
        if self.runtime.related:self.runtime.related.add(word,term)
        self.remembered_changed.emit()
        self.search_related_term(word,term)

    def search_related_term(self,word,term):
        active=self.controls.search_state.active
        if active is None or self.offline:return
        variants=self.search_progress.search_variants
        variant=next((v for v in variants if v.source_word.casefold()==word.casefold() and v.related_word.casefold()==term.casefold()),None)
        if variant is None:
            import re
            from ...search.query import literal
            found=next((m for m in re.finditer(r'"(?:\\.|[^"\\])*"|\S+',active.query.text) if m[0].casefold()==word.casefold()),None)
            if found is None:return
            from ...search.expansion import SearchVariant
            text=active.query.text[:found.start()]+literal(term,phrase=' ' in term)+active.query.text[found.end():]
            query=replace(active.query,text=text,expand=False,syntax='boolean')
            dictionary = getattr(self.runtime, 'dictionary', None)
            category = ''
            if dictionary:
                if term in dictionary.terms(word, self.runtime.related):
                    category = 'synonym'
                elif term in dictionary.translations(word, self.runtime.related):
                    category = 'translation'
            variant=SearchVariant(query,(term,),len(variants),1000,word,term,category=category)
            self.search_progress.search_variants=(*variants,variant);self.controls.model.variant_names[variant.index]=term
        if variant.index in self.single_inflight:return
        self.search_progress.excluded_variants.discard(variant.index)
        self.start_related_variants((variant,))
        self.refresh_related_panel()

    def start_related_variants(self, variants):
        if self.load_step():
            self.queue_related_variants(variants)
            return
        self.single_inflight.update(variant.index for variant in variants)
        generation = self.search_progress.query_generation
        selected = tuple(replace(variant, excluded=False) for variant in variants)
        from ...search.search_load import bound

        self.related_task('related_single', bound(None, lambda event: self.related_pages(selected, generation, event)))

    def restore_term(self,word,term):
        if self.runtime.related:self.runtime.related.exclude(word,term,False)
        for variant in self.search_progress.search_variants[1:]:
            if variant.source_word.casefold()==word.casefold() and variant.related_word.casefold()==term.casefold():
                self.search_progress.excluded_variants.discard(variant.index)
        self.apply_excluded_variants()
        self.remembered_changed.emit();self.refresh_related_panel();self.interpretation_changed.emit()
