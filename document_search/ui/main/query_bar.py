"""Query preparation, history and saved searches with explicit signal ports."""
from ..theme import set_enabled
from PySide6.QtCore import Qt, QTimer, QObject
from PySide6.QtWidgets import QWidget
from document_search.ui.message_dialog import MessageBox
from ...errors import SearchError
from dataclasses import replace
from ...search.nas_query import NasQuery
from ...search.result_filters import ResultFilters
from ...search.coordinator import migrate_legacy
from dataclasses import dataclass
from typing import Any
from PySide6.QtCore import Signal
from .runtime import Runtime
from .tasks import TaskBus
from .dialogs import Dialogs
from .state import FilterState, QueryState, LegacyServices, optional, defined
from .requests import invoke



class QueryBarTexts(QObject):
    pass


DATE_FIELDS = ('SYNOMDContentModificationDate', 'SYNOMDFSCreationDate', 'SYNOMDLastUsedDate')


def history_proposal(entry):
    """Row of an earlier search for the suggestion list: (text, group, data, caption, tooltip)."""
    from ...search.suggestions import history_filter_description

    word = entry.get('legacy_text', entry.get('nas_query', {}).get('text', ''))
    caption = word or QueryBarTexts.tr("Search with filters only")
    tooltip = ''
    if entry['schema'] == 2:
        query = NasQuery.from_dict(entry['nas_query'])
        caption += ' · ' + {'all': QueryBarTexts.tr("Name + content"), 'name': QueryBarTexts.tr("Filename"), 'content': QueryBarTexts.tr("Content")}[query.mode]
        if query.summary_items():
            caption += ' · ' + query.summary()
        tooltip = QueryBarTexts.tr("\nTime: %1").replace("%1", entry["created_at"])
        tooltip += (QueryBarTexts.tr("\nAdditional Drive source: On") if entry["options"]["include_drive_shared"]
                    else QueryBarTexts.tr("\nAdditional Drive source: Off"))
        tooltip += QueryBarTexts.tr("\nResult filters: %1").replace("%1", history_filter_description(entry["result_filters"]))
    return word, 'history', {'history': entry}, caption, caption + tooltip


@dataclass
class QueryBarControls:
    dialog_parent: QWidget
    completer: Any
    expand_check: Any
    filter_timer: Any
    filters: Any
    mode: Any
    nas_filters: Any
    preview_timer: Any
    saved_button: Any
    saved_load_menu: Any
    saved_store: Any
    saved_update_action: Any
    search_bar: Any
    search_button: Any
    search_history: Any
    search_input: Any
    search_state: Any
    status: Any
    suggestion_timer: Any


class QueryBarController(QObject):
    search_available_requested=Signal(object)
    add_filter_requested=Signal(object)
    commit_filters_requested=Signal(object)
    edit_settings_requested=Signal(object)
    search_running_requested=Signal(object)
    show_query_summary_requested=Signal(object)
    start_search_requested=Signal(object)

    def __init__(self,runtime: Runtime,tasks: TaskBus,controls: QueryBarControls,dialogs: Dialogs,services: LegacyServices,filter_state: FilterState, query_state: QueryState):
        super().__init__()
        self.runtime=runtime;self.tasks=tasks;self.controls=controls;self.dialogs=dialogs;self.services=services
        self.filter_state=filter_state
        self.query_state=query_state
        self._edited_search_text = None
        controls.search_input.textEdited.connect(self.mark_search_edit)
        controls.search_input.textChanged.connect(self.search_text_changed)

    def focus_search(self):
        self.controls.search_input.setFocus()

    def edit_synonyms(self):
        self.edit_settings('search')

    def clear_history(self):
        try:
            self.controls.search_history.clear()
            self.controls.completer.update([])
            self.controls.completer.popup().hide()
            self.controls.status.setText(QueryBarTexts.tr("Search history cleared."))
        except OSError:
            self.controls.status.setText(QueryBarTexts.tr("Could not clear search history."))

    def search_help(self):
        """Non-modal popup under the search field; the same from F1, (?) and menu."""
        self.controls.dialog_parent.search_help_popup().toggle_below(self.controls.search_input)

    def keyboard_help(self):
        from ..keyboard_help import dialog
        box = dialog(self.controls.dialog_parent)
        box.exec()
        box.deleteLater()

    def apply_correction(self, target):
        corrections = optional(self.query_state, 'corrections', [])
        if target.startswith('fix:') and target[4:].isdigit():
            index = int(target[4:])
            if index < len(corrections):
                self.controls.search_input.setText(corrections[index])
                self.controls.search_input.setFocus()

    def fill_saved_menu(self):
        menu=self.controls.saved_load_menu;menu.clear()
        try:entries=self.controls.saved_store.documents()
        except (SearchError,OSError):entries={}
        for name in sorted(entries,key=str.casefold):
            menu.addAction(name,lambda checked=False,entry=entries[name],name=name:self.load_saved_search(entry,name=name))
        if not entries:set_enabled(menu.addAction(QueryBarTexts.tr("No saved searches")),False)
        menu.addSeparator()
        menu.addAction(QueryBarTexts.tr("Save current search …"),self.save_current_search)
        menu.addAction(self.controls.saved_update_action)
        menu.addAction(QueryBarTexts.tr("Saved …"),self.manage_saved_searches)
        menu.addAction(QueryBarTexts.tr("History …"),lambda:self.manage_saved_searches('history'))

    def save_current_search(self):
        from ..field_dialog import FieldDialog
        try:
            query = self.prepared_query()
        except SearchError:
            self.controls.status.setText(QueryBarTexts.tr("Check NAS search conditions."))
            self.controls.status.show()
            return
        name, ok = FieldDialog.getText(self.controls.dialog_parent, QueryBarTexts.tr("Save search"), QueryBarTexts.tr("Name:"),validator=lambda value:QueryBarTexts.tr("Enter a name.") if not value else QueryBarTexts.tr("This name is already in use.") if value in self.controls.saved_store.documents() else '')
        if not ok:
            return
        try:
            exists = name.strip() in self.controls.saved_store.documents()
            if exists:
                MessageBox.information(self.controls.dialog_parent, QueryBarTexts.tr("Save search"), QueryBarTexts.tr("This name is already in use. To update it, load the saved search and choose “Update loaded search”."))
                return
            self.controls.saved_store.save_query(name, query, self.controls.filters.values(), replace=exists, include_drive_shared=self.runtime.config.include_drive_shared if self.query_state.history_drive_shared is None else self.query_state.history_drive_shared)
            self.query_state.active_saved_name = name.strip()
            self.query_state.active_saved_snapshot = (query, self.controls.filters.values())
            self.refresh_saved_state()
            self.controls.status.setText(QueryBarTexts.tr("Search saved."))
        except (SearchError, OSError):
            MessageBox.warning(self.controls.dialog_parent, QueryBarTexts.tr("Save search"), QueryBarTexts.tr("Check the search name, search text and write permissions."))

    def accept_suggestion(self, index):
        entry = index.data(int(Qt.ItemDataRole.UserRole) + 1)
        if isinstance(entry, dict) and 'history_all' in entry:
            self.controls.completer.popup().hide()
            self.controls.completer.history_mode = False
            self.manage_saved_searches('history')
            return
        if isinstance(entry, dict) and 'saved' in entry:
            name, saved = entry['saved']
            QTimer.singleShot(0, self, lambda: self.load_saved_search(saved, name=name))
            return
        if isinstance(entry, dict) and 'history' in entry and not self.controls.completer.history_mode:
            QTimer.singleShot(0, self, lambda: self.load_history_entry(entry['history']))
            return
        if self.controls.completer.history_mode and isinstance(entry, dict) and 'history' in entry:
            self.load_history_entry(entry['history'])
            # After this signal QCompleter still sets the field text (in the history the
            # text typed before, see pathFromIndex); a mouse click emptied the field
            # that way (seen on Windows with 0.42.0). Restore the loaded text
            # afterwards without triggering suggestions.
            from PySide6.QtCore import QSignalBlocker
            field, loaded = self.controls.search_input, self.controls.search_input.text()

            def keep_loaded():
                if field.text() != loaded:
                    blocker = QSignalBlocker(field)
                    field.setText(loaded)
                    del blocker
            QTimer.singleShot(0, keep_loaded)

    def load_history_entry(self, entry, *, execute=False):
        if not self.controls.search_history.enabled:
            return
        self.controls.preview_timer.stop()
        if entry.get('schema') == 1:
            from dataclasses import replace

            state = self.controls.nas_filters
            source = entry.get('legacy_source')
            if source is not None or state.base.legacy_text is not None:
                state.base = replace(state.base, text=entry['legacy_text'], legacy_text=source,
                                     syntax='simple' if source is not None else state.base.syntax)
            self.controls.search_input.setText(entry['legacy_text'])
        else:
            self.restore_history_query(entry)
        self.controls.completer.history_mode = False
        self.controls.completer.popup().hide()
        self.controls.suggestion_timer.stop()
        self.controls.search_input.setFocus()
        if execute:
            self.start_search()

    def restore_history_query(self, entry):
        from PySide6.QtCore import QSignalBlocker
        query = NasQuery.from_dict(entry['nas_query'])
        filters = ResultFilters.from_dict(entry['result_filters'])
        blockers = [QSignalBlocker(widget) for widget in (self.controls.nas_filters, self.controls.search_input, self.controls.mode, self.controls.expand_check, self.controls.filters)]
        self.controls.nas_filters.restore(query)
        # Saved checkmarks per word; older searches have none and load without additions.
        bar = self.controls.search_bar
        bar.word_terms = (query.text, tuple(getattr(query, 'word_terms', ())))
        bar.word_info = (query.text, {})
        self.controls.search_input.setText(query.text)
        self.controls.mode.setCurrentIndex(self.controls.mode.findData(query.mode))
        # Without a visible button every search (also saved ones and those from the history) uses expand=True.
        self.controls.expand_check.setChecked(query.expand or not self.runtime.config.related_button_visible)
        self.controls.filters.restore(filters)
        del blockers
        self.controls.filter_timer.stop()
        self.filter_state.pending_filters = filters
        self.query_state.history_filters_pending = True
        self.query_state.history_drive_shared = entry['options']['include_drive_shared']
        self.query_state.active_saved_name = ''
        self.query_state.active_saved_snapshot = None
        self.prepare_query()
        self.controls.status.setText(QueryBarTexts.tr("Search loaded from history. Choose Search to run it."))
        self.controls.status.show()

    def open_search_history(self):
        if not self.runtime.config.history_enabled:
            self.controls.completer.popup().hide()
            self.controls.status.setText(QueryBarTexts.tr("Local search history is disabled in Settings."))
            return
        self.controls.completer.history_mode = True
        self.controls.search_input.setFocus()
        self.refresh_suggestions(history_only=True)

    def remove_history_entry(self, entry):
        try:
            self.controls.search_history.remove(entry)
        except OSError:
            self.controls.status.setText(QueryBarTexts.tr("Could not remove the history entry."))
            return
        self.refresh_suggestions(history_only=True)

    def close_suggestions_on_typing(self, *_):
        """Typing closes the list of earlier searches and opens none.

        Qt itself calls ``completer.complete()`` after each key press (``QLineEdit`` with
        ``UnfilteredPopupCompletion``), after ``textEdited``. If the model still held the list from opening
        it with an empty field or through ▾, Qt showed it again at once. An empty model leaves Qt nothing
        to show; the list is filled again only when it is opened next.
        """
        self.controls.suggestion_timer.stop()
        self.controls.completer.history_mode = False
        if self.controls.completer.popup().isVisible():
            self.controls.completer.popup().hide()
        self.controls.completer.items.clear()

    def set_spelling_suggestions(self, text, corrections):
        # The result of the spelling check (up to 1.9 s after typing) does not open a list; only an open
        # one is refreshed.
        if self.controls.completer.popup().isVisible():
            self.refresh_suggestions()

    def refresh_suggestions(self, history_only=False):
        from ..history_presentation import unique_entries

        completer = self.controls.completer
        text = self.controls.search_input.text()
        was_open = completer.popup().isVisible()
        history_only = history_only or (completer.history_mode and was_open)
        completer.history_mode = history_only
        # No "Did you mean" here; corrections are in the menu of the word.
        needle = text.casefold()
        searched = [proposal for proposal in map(history_proposal, unique_entries(self.controls.search_history.entries()))
                    if needle in proposal[3].casefold()]
        if history_only:
            self.show_history_list(searched)
            return
        saved = self.saved_proposals(needle)
        seen = {proposal[0].strip().casefold() for proposal in saved}
        history = []
        for proposal in searched:
            key = proposal[0].strip().casefold()
            if key not in seen:
                seen.add(key)
                history.append(proposal)
        found = bool(history or saved)
        if not history and self.runtime.config.history_enabled:
            history.append(('', 'history', {'empty': True}, QueryBarTexts.tr("No matching searches in history")))
        completer.update((history + saved)[:20], grouped=True)
        # Unless the history was requested, only refresh an open list, never open one.
        if text and found and was_open:
            completer.complete()
        else:
            completer.popup().hide()

    def show_history_list(self, proposals):
        completer = self.controls.completer
        completer.update(proposals[:10])
        if not proposals:
            from PySide6.QtGui import QStandardItem
            item = QStandardItem(QueryBarTexts.tr("No matching searches in local history."))
            set_enabled(item, False)
            completer.items.appendRow(item)
        completer.add_history_footer()
        completer.complete()

    def saved_proposals(self, needle):
        """Saved searches, each search text once."""
        saved, seen = [], set()
        try:
            for name, entry in self.controls.saved_store.documents().items():
                word = entry.get('nas_query', {}).get('text', entry.get('keyword', ''))
                key = word.strip().casefold()
                if key not in seen and needle in (name + ' ' + word).casefold():
                    saved.append((word, "saved", {'saved': (name, entry)}, name))
                    seen.add(key)
        except (SearchError, OSError):
            pass
        return saved

    def expand_search(self):
        self.controls.expand_check.setChecked(True)

    def prepared_query(self):
        # Inserted, unchanged placeholders are not searched.
        bar = self.controls.search_bar
        text = (bar.search_text() if hasattr(bar, 'search_text') else self.controls.search_input.text()).strip()
        query = self.controls.nas_filters.values(text, self.controls.mode.currentData(), self.controls.expand_check.isChecked())
        # Checkmarks per word from the "Searching for" line apply only to the same text.
        state = getattr(self.controls.search_bar, 'word_terms', None)
        typed, terms = state if isinstance(state, tuple) else ('', ())
        from dataclasses import replace
        wanted = tuple(terms) if typed == text else ()
        # Unique corrections are checked automatically (typed word and correction).
        auto = getattr(self.controls.search_bar, 'auto_terms', None)
        if callable(auto):
            present = {word.casefold() for word, _ in wanted}
            wanted = (*wanted, *((word, values) for key, values in auto(text).items()
                                 for word in (values[0],) if key not in present))
        if getattr(query, 'word_terms', ()) != wanted:
            query = replace(query, word_terms=wanted)
        return query

    def interpretation(self):
        from ...search.interpretation import interpret
        text = self.controls.search_input.text()
        try:
            query = self.prepared_query()
        except SearchError:
            return interpret(text)
        legacy = query.legacy_text is not None and query.legacy_text.strip() == text.strip()
        return interpret(text, syntax=query.syntax, legacy=legacy)

    def update_interpretation(self):
        try:
            query = self.prepared_query()
        except (SearchError, ValueError, OverflowError, OSError):
            self.controls.search_bar.show_interpretation([], None, self.controls.nas_filters.directory)
            return
        self.controls.search_bar.draft_query=bool(self.controls.search_state.active and query.text != self.controls.search_state.active.query.text)
        drive = self.services.drive if defined(self.services, 'drive') else None
        self.controls.search_bar.show_interpretation(
            self.interpretation(), query, self.controls.nas_filters.directory,
            source_note=drive.source_note(query) if drive else '',
            shared_omitted=drive.shared_omitted(query) if drive else False)

    def update_slow_query_notice(self):
        """One notice: syntax error > slow syntax > date rewrite > draft."""
        from ...search.interpretation import blocking_errors
        segments = self.interpretation()
        self.query_state.corrections = []
        errors = blocking_errors(segments)
        # While typing, no error message and no marking; only submitting reports the error
        # (``SearchBar.submit_errors``), until the text changes.
        bar = self.controls.search_bar
        bar.set_syntax_errors(bar.shown_errors() if hasattr(bar, 'shown_errors') else errors)
        # Syntax errors and "Closing parenthesis added" are shown in "Searching for".
        level, message = self.query_notice(segments) if not errors else ('info', '')
        bar.show_notice(message, level)
        self.update_search_button()

    def query_notice(self, segments):
        """(Level, rich text) for a query without syntax errors."""
        import html
        from ...search.interpretation import WARNING, DATE
        from ...search.native_time import native_request
        from ...search.query_warnings import slow_query_warning
        try:
            query = self.prepared_query()
            legacy = query.legacy_text is not None
            keyword, _ = native_request(query.search_text if legacy else query.text, query.keyword,
                                        query.criteria(), legacy=legacy)
            slow = slow_query_warning(keyword)
        except (SearchError, ValueError, OverflowError, OSError) as error:
            if str(error):
                return 'error', QueryBarTexts.tr("Check search filters: ") + html.escape(str(error))
            query, slow = None, ''
        hint = next((segment for segment in segments if segment.kind == WARNING and 'corrected' in segment.extra), None)
        if hint is not None:
            self.query_state.corrections.append(hint.extra['corrected'])
            message = QueryBarTexts.tr("“%1” is searched as a word. Write %2 to use it as an operator. <a href=\"fix:0\">Insert %2</a>")
            return 'warning', message.replace("%2", html.escape(hint.extra["replacement"])).replace("%1", html.escape(hint.text))
        if slow:
            return 'warning', html.escape(slow)
        dates = [segment.text for segment in segments if segment.kind == DATE]
        if not dates:
            return 'info', ''
        message = QueryBarTexts.tr("“%1” is sent as a date filter.").replace("%1", html.escape('“, „'.join(dates)))
        if query is not None and any(dict(item).get('field') in DATE_FIELDS for item in query.extra_criteria):
            return 'warning', message + QueryBarTexts.tr(" The date filter above also applies (AND).")
        return 'info', message

    def update_search_button(self):
        base = self.controls.nas_filters.base
        empty = not self.controls.search_input.text().strip() and not (base.labels or base.has_photo_filters)
        available = invoke(self.search_available_requested)
        idle = self.tasks.action_id is None
        if not available:
            reason = QueryBarTexts.tr("Sign in or reconnect first.")
        elif not idle:
            reason = QueryBarTexts.tr("An action is in progress.")
        elif empty:
            reason = QueryBarTexts.tr("Enter a search term or filter.")
        else:
            reason = QueryBarTexts.tr("Correct the search text.")
        button = self.controls.search_button
        # With a syntax error "Search" stays usable; only submitting names the error.
        set_enabled(button, self.search_running() or (available and not empty and idle), reason)
        if button.isEnabled():
            button.setToolTip(QueryBarTexts.tr("Cancel the current search. Downloads and OCR will continue.")
                              if self.search_running() else QueryBarTexts.tr("Start search (F5)"))

    def mark_search_edit(self, text):
        self._edited_search_text = text

    def search_text_changed(self, text):
        typed = self._edited_search_text == text
        self._edited_search_text = None
        if typed:
            base = self.controls.nas_filters.base
            if base.legacy_text is not None and text.strip() != base.text.strip():
                from dataclasses import replace

                self.controls.nas_filters.base = replace(base, text='', legacy_text=None)
        if not typed:
            self.prepare_query()
            return
        if not invoke(self.search_available_requested) or self.tasks.action_id is not None or self.search_running():
            return
        base = self.controls.nas_filters.base
        enabled = bool(text.strip() or base.labels or base.has_photo_filters)
        if self.controls.search_button.isEnabled() != enabled:
            set_enabled(self.controls.search_button, enabled, QueryBarTexts.tr("Enter a search term or filter."))

    def prepare_query(self, *args):
        self.refresh_saved_state()
        try:
            self.controls.search_state.prepare(self.prepared_query())
            self.show_query_summary(self.prepared_query())
        except SearchError:
            pass
        self.update_slow_query_notice()
        self.update_interpretation()
        self.controls.search_bar.set_dirty(self.controls.search_state.dirty, self.searchable())

    def searchable(self):
        """Can the text start a new search (not empty, no syntax errors)?"""
        from ...search.interpretation import blocking_errors
        if not self.controls.search_input.text().strip():
            return False
        try:
            return not blocking_errors(self.interpretation())
        except (SearchError, ValueError, OverflowError, OSError):
            return False

    def manage_saved_searches(self, tab='saved', *, parent=None):
        from ..saved_search_dialog import SavedSearchDialog
        try:
            query = self.prepared_query()
        except SearchError:
            self.controls.status.setText(QueryBarTexts.tr("Check NAS search conditions."))
            return
        owner=parent or self.controls.dialog_parent
        current=getattr(owner,'_searches_dialog',None)
        if current is not None:
            current.tabs.setCurrentIndex(1 if tab=='history' else 0);current.refresh();current.show();current.raise_();current.activateWindow();return current
        dialog = SavedSearchDialog(self.controls.saved_store, query, self.controls.filters.values(), parent or self.controls.dialog_parent, history=self.controls.search_history, tab=tab)
        dialog.load_requested.connect(lambda entry: self.load_saved_search(entry, name=dialog.name()))
        dialog.search_requested.connect(lambda entry:self.load_saved_search(entry,execute=True,name=dialog.name()))
        dialog.history_load_requested.connect(self.load_history_entry)
        dialog.history_search_requested.connect(lambda entry: self.load_history_entry(entry, execute=True))
        owner._searches_dialog=dialog;dialog.setModal(False);dialog.show();dialog.raise_();dialog.activateWindow();return dialog

    def load_saved_search(self, entry, *, execute=False, name=''):
        self.query_state.history_drive_shared = entry.get('options', {}).get('include_drive_shared')
        if entry.get('schema') == 2:
            query = NasQuery.from_dict(entry['nas_query'])
            filters = ResultFilters.from_dict(entry['result_filters'])
        else:
            query, filters = migrate_legacy(entry['keyword'], entry['mode'], entry['filters'],
                                            legacy_text=entry.get('legacy_text'))
        self.controls.nas_filters.restore(query)
        # Saved checkmarks per word; older searches have none and load without additions.
        bar = self.controls.search_bar
        bar.word_terms = (query.text, tuple(getattr(query, 'word_terms', ())))
        bar.word_info = (query.text, {})
        self.controls.search_input.setText(query.text)
        self.controls.mode.setCurrentIndex(self.controls.mode.findData(query.mode))
        self.controls.expand_check.setChecked(query.expand)
        self.controls.filters.restore(filters)
        legacy_scope = entry.get('schema') != 2 or 'where' not in entry.get('nas_query', {})
        if legacy_scope and (not query.labels) and (filters.share_prefix or filters.folders):
            self.controls.nas_filters.base = replace(self.controls.nas_filters.base, where='folder')
        self.controls.filter_timer.stop()
        self.commit_filters()
        self.query_state.active_saved_name = name
        self.query_state.active_saved_snapshot = (self.prepared_query(), self.controls.filters.values())
        self.refresh_saved_state()
        if execute:self.start_search()

    def refresh_saved_state(self):
        if not defined(self.controls, 'saved_button'):
            return
        name = optional(self.query_state, 'active_saved_name', '')
        try:
            dirty = bool(name and optional(self.query_state, 'active_saved_snapshot', None) != (self.prepared_query(), self.controls.filters.values()))
        except (SearchError, AttributeError, ValueError):
            dirty = bool(name)
        label = name + (' *' if dirty else '') if name else QueryBarTexts.tr("My searches")
        label = self.controls.saved_button.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, 175)
        self.controls.saved_button.setText(label)
        self.controls.saved_button.setToolTip(QueryBarTexts.tr("Loaded search: ") + name + (QueryBarTexts.tr(" · changed") if dirty else '') if name else QueryBarTexts.tr("Manage saved searches and search history"))
        set_enabled(self.controls.saved_update_action, bool(name), QueryBarTexts.tr("Load a saved search first."))

    def update_saved_search(self):
        name = optional(self.query_state, 'active_saved_name', '')
        if not name:
            return
        try:
            query, filters = (self.prepared_query(), self.controls.filters.values())
            self.controls.saved_store.save_query(name, query, filters, replace=True, include_drive_shared=self.runtime.config.include_drive_shared if self.query_state.history_drive_shared is None else self.query_state.history_drive_shared)
            self.query_state.active_saved_snapshot = (query, filters)
            self.refresh_saved_state()
            self.controls.status.setText(QueryBarTexts.tr("Saved search updated."));self.controls.status.show()
        except (SearchError, OSError):
            MessageBox.warning(self.controls.dialog_parent, QueryBarTexts.tr("Update search"), QueryBarTexts.tr("Check the search conditions and write permissions."))

    def fill_example(self, key):
        """Fill the search like an example; never sends a request."""
        self.controls.nas_filters.reset()
        self.controls.search_input.clear()
        if key == 'word':
            self.controls.search_input.setText(QueryBarTexts.tr("Invoice"))
            self.controls.search_input.selectAll()
        elif key == 'pdf2024':
            self.controls.nas_filters.set_conditions([dict(field='SYNOMDExtension', operator='exact', value='pdf', end=''), dict(field='SYNOMDContentModificationDate', operator='range', value='2024-01-01', end='2024-12-31')])
            self.controls.search_bar.show_notice(QueryBarTexts.tr("Enter a search term, then choose “Search”."), 'info')
        elif key == 'camera':
            self.controls.nas_filters.set_conditions([dict(field='SYNOMDExtension', operator='synology', value='image', end='')])
            self.controls.search_bar.show_notice(QueryBarTexts.tr("Enter a camera, then enter a search term and choose “Search”."), 'info')
            QTimer.singleShot(0, lambda: self.add_filter('SYNOMDAcquisitionMake'))
        self.controls.search_input.setFocus()

    def add_filter(self,*args,**kwargs):
        return invoke(self.add_filter_requested,*args,**kwargs)

    def commit_filters(self,*args,**kwargs):
        return invoke(self.commit_filters_requested,*args,**kwargs)

    def edit_settings(self,*args,**kwargs):
        return invoke(self.edit_settings_requested,*args,**kwargs)

    def search_running(self,*args,**kwargs):
        return invoke(self.search_running_requested,*args,**kwargs)

    def show_query_summary(self,*args,**kwargs):
        return invoke(self.show_query_summary_requested,*args,**kwargs)

    def start_search(self,*args,**kwargs):
        return invoke(self.start_search_requested,*args,**kwargs)
