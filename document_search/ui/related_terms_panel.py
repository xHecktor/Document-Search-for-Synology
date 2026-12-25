"""Immediate local inclusion filters and explicit one-variant searches."""
from PySide6.QtCore import QObject,QSignalBlocker,Signal,Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QSizePolicy
from .kit import Section,Button,CheckRow,Link,TextField,Hint,tokens
from .facet_choices import reserve_count_size
from collections import Counter
from time import perf_counter
from .. import diagnostics
from ..search.document_languages import DocumentLanguages
from ..search.mythes import language_name


class RelatedTermsTexts(QObject):
    pass


def with_language(text, language):
    """ "text · language"; the order follows the interface language."""
    #: %1 is a term or subject area, %2 a language.
    return RelatedTermsTexts.tr('%1 · %2').replace('%1', text).replace('%2', language)


def translation_caption(meaning, terms):
    language = language_name(meaning.language)
    topic = with_language(meaning.topic, language) if meaning.topic else language
    #: Translations of a search word: %1 subject area or language, %2 the terms.
    return RelatedTermsTexts.tr('%1: %2').replace('%1', topic).replace('%2', terms)



class RelatedTermsPanel(QWidget):
    term_toggled=Signal(int,bool)
    group_toggled=Signal(object,bool)
    add_requested=Signal(str)
    restore_requested=Signal(str,str)
    reload_requested=Signal(str,str)
    reserve_toggled=Signal(str,str,bool)
    download_requested=Signal()
    enable_requested=Signal()
    def __init__(self,parent=None):
        super().__init__(parent);self.content=QVBoxLayout(self);self.content.setContentsMargins(0,0,0,0);self.content.setSpacing(tokens.SPACE_S)
        self.checks = {}
        self.reloads = {}
        self._cache = {}
        self._excluded_cache = {}
        self._query = None
        self._unknown = set()
        self._categories = {}
        self._structure = None
        self.document_languages = DocumentLanguages()  # given by the search flow with ``present``
        self.row_changes = 0
        self.add_button = Link(RelatedTermsTexts.tr('+ Term'))
        self.content.addWidget(self.add_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.editor = TextField()
        self.editor.setPlaceholderText(RelatedTermsTexts.tr('Enter your own term and press Enter'))
        self.editor.hide()
        self.content.addWidget(self.editor)
        self.add_button.clicked.connect(self.open_editor)
        self.editor.returnPressed.connect(self.submit)
        self.rows = QWidget()
        self.rows_layout = QVBoxLayout(self.rows)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(0)
        self.content.addWidget(self.rows)
        self.suggestions = Section(RelatedTermsTexts.tr('More suggestions (%1)').replace('%1', '0'), collapsible=True, expanded=False, flat=True)
        self.content.addWidget(self.suggestions)
        self.suggestions.hide()
        self.meanings = {}
        self.meaning_rows = QWidget()
        self.meaning_layout = QVBoxLayout(self.meaning_rows)
        self.meaning_layout.setContentsMargins(0, 0, 0, 0)
        self.meaning_layout.setSpacing(0)
        self.content.addWidget(self.meaning_rows)
        self.unknown = QWidget()
        self.unknown_layout = QVBoxLayout(self.unknown)
        self.unknown_layout.setContentsMargins(0, 0, 0, 0)
        self.content.addWidget(self.unknown)
        self.unknown.hide()
        self.remembered = QWidget()
        self.remembered_layout = QVBoxLayout(self.remembered)
        self.remembered_layout.setContentsMargins(0, 0, 0, 0)
        self.remembered_layout.setSpacing(0)
        self.content.addWidget(self.remembered)
        self.remembered_rows = []
        self.reserve_labels = []
        self.error=Hint('');self.content.addWidget(self.error);self.error.hide()
        self.prompt=Section(RelatedTermsTexts.tr('Load the dictionary for similar terms?'));self.prompt.title_label.setWordWrap(True);load=Button(RelatedTermsTexts.tr('Load'));load.clicked.connect(self.download_requested.emit);self.prompt.add(load);self.content.addWidget(self.prompt);self.prompt.hide()
        self.off=QWidget();off_row=QHBoxLayout(self.off);off_row.setContentsMargins(0,0,0,0);off_row.addWidget(Hint(RelatedTermsTexts.tr('Off ·')));enable=Link(RelatedTermsTexts.tr('turn on'));enable.clicked.connect(self.enable_requested.emit);off_row.addWidget(enable);off_row.addStretch();self.content.addWidget(self.off)
        self.present_disabled(show=False)
    def show_unknown_words(self, words):
        while self.unknown_layout.count():
            widget = self.unknown_layout.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        unknown = {word.casefold() for word, _ in words}
        if unknown != self._unknown:
            # Unknown words appear only in their own group with the correction menu.
            self._unknown = unknown
            for (word, term), (line, *_) in self._cache.items():
                if word == term and line.variant_index == 0:
                    line.setVisible(word.casefold() not in unknown)
        for word, link in words:
            #: Summary of a collapsed group without similar terms.
            group = Section(word, sub=True, collapsible=True, expanded=False, summary=RelatedTermsTexts.tr('none'))
            group.add(Hint(RelatedTermsTexts.tr('Unknown word, no similar terms.')))
            group.add(link)
            self.unknown_layout.addWidget(group)
        self.unknown.setVisible(bool(words))

    def present_disabled(self,*,show=True):
        for widget in (self.rows,self.remembered,self.add_button,self.editor,self.error,self.prompt,self.suggestions,self.meaning_rows):widget.hide()
        self.off.show()
        if show:self.hide()
        section=self.parentWidget().parentWidget() if self.parentWidget() is not None else None
        if isinstance(section,Section):section.hide()

    def showEvent(self,event):
        section=self.parentWidget().parentWidget() if self.parentWidget() is not None else None
        if isinstance(section,Section):section.show()
        super().showEvent(event)

    def submit(self):
        from ..search.related_terms import valid_word
        word=self.editor.text().strip()
        if not valid_word(word):self.error.setText(RelatedTermsTexts.tr('Please enter a word without search operators or spaces.'));self.error.show();return
        self.error.clear();self.error.hide();self.add_requested.emit(word);self.editor.clear();self.editor.hide();self.add_button.show()
    def _line(self,key):
        if key not in self._cache:
            line=CheckRow(key[1]);check=line.checkbox;count=line.count;button=line.arrow
            reserve_count_size(count)
            check.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            # Reuse the kit's reserved action slot, without a parallel row layout.
            button.clicked.disconnect();button.set_icon('refresh');button.setAccessibleName(RelatedTermsTexts.tr('Search for this term afterwards'))
            line.variant_index=None;line.word,line.term=key
            def toggle(checked):
                if line.variant_index is not None:self.term_toggled.emit(line.variant_index,checked)
                elif key in self._categories:
                    self.reserve_toggled.emit(line.word, line.term, checked)
                elif checked:self.reload_requested.emit(line.word,line.term)
            check.toggled.connect(toggle);button.clicked.connect(lambda:self.reload_requested.emit(line.word,line.term))
            self._cache[key]=(line,check,count,button)
        return self._cache[key]

    def open_editor(self):
        self.add_button.hide()
        self.editor.show()
        self.editor.setFocus()

    def present(self, variants, counts, excluded=(), remembered=(), running=(), *,
                preview=False, selected=None, language_labels=None, categories=None, languages=None):
        self._categories = categories or {}
        self.document_languages = languages or self.document_languages
        language_labels = language_labels or {}
        self.follow_query(variants[0].query.text if variants else '')

        def checked(index):
            if selected is not None:
                return index in selected
            return index not in excluded and (preview or counts.get(index) is not None)

        forbidden = {(word.casefold(), term.casefold()) for word, entry in remembered
                     for term in entry.get('excluded', ())}
        rows = self.listed_terms(variants, checked, remembered, forbidden)
        metadata = tuple((variant.meaning, variant.fixed) for variant in variants)
        structure = (self.document_languages.unmarked, tuple(rows.items()), metadata, tuple(language_labels.items()),
                     tuple(self._categories.items()), tuple(sorted(forbidden)))
        if structure != self._structure:
            started = perf_counter()
            self._structure = structure
            self.update_rows(rows, language_labels, metadata)
            self.present_remembered(remembered)
            diagnostics.event('related_rows_update', count=len(rows),
                              elapsed_ms=round((perf_counter() - started) * 1000, 2))
        self.show_counts(counts, running, preview)
        self.off.hide()
        self.rows.show()
        self.remembered.setVisible(bool(self.remembered_rows))
        self.add_button.setVisible(self.editor.isHidden())
        self.suggestions.setVisible(bool(self.suggestions.content.count()))
        self.meaning_rows.setVisible(bool(self.meaning_layout.count()))
        section = self.parentWidget().parentWidget() if self.parentWidget() is not None else None
        if isinstance(section, Section):
            section.show()
        self.show()

    def follow_query(self, query):
        """A new search text starts with collapsed groups and without an open input field."""
        if query == self._query:
            return
        self.suggestions.set_expanded(False)
        for _, header, _, _ in self.meanings.values():
            header.set_expanded(False)
        self._query = query
        self.editor.hide()
        self.editor.clear()
        self.error.hide()

    def listed_terms(self, variants, checked, remembered, forbidden):
        """``{(search word, term): (variant index, checked)}``; reserve terms have no index."""
        rows = {}
        for index, variant in enumerate(variants):
            if index == 0:
                # One row per search word instead of the whole input as one word.
                from ..search.expansion import expansion_words
                words = expansion_words(variant.query) or (variant.query.text,)
                for word in words:
                    if word.casefold() not in self._unknown:
                        rows[(word, word)] = (0, True)
                continue
            key = (variant.source_word, variant.related_word or variant.query.text)
            if tuple(part.casefold() for part in key) not in forbidden:
                rows[key] = (index, checked(index))
        for word, entry in remembered:
            for term in entry.get('reserve', ()):
                if (word.casefold(), term.casefold()) not in forbidden:
                    rows.setdefault((word, term), (None, False))
        return rows

    def show_counts(self, counts, running, preview):
        for index, (check, count) in self.checks.items():
            text = '…' if index in running else str(counts[index]) if counts.get(index) is not None else ''
            if count.text() != text:
                count.setText(text)
            button = self.reloads[index]
            visible = index != 0 and not preview
            if button.isHidden() == visible:
                button.setVisible(visible)
            enabled = index not in running
            if button.isEnabled() != enabled:
                button.setEnabled(enabled)
                button.setToolTip(RelatedTermsTexts.tr('Search for this term afterwards') if enabled else RelatedTermsTexts.tr('Searching for the term …'))

    def meaning_group(self, meaning):
        if meaning not in self.meanings:
            group = QWidget()
            layout = QVBoxLayout(group)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
            header = CheckRow('', expandable=True, tristate=True)
            header.checkbox.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            layout.addWidget(header)
            body = QWidget()
            children = QVBoxLayout(body)
            children.setContentsMargins(tokens.SPACE_XL, 0, 0, 0)
            children.setSpacing(0)
            body.hide()
            layout.addWidget(body)
            header.expanded.connect(body.setVisible)
            header.checkbox.clicked.connect(
                lambda checked: self.group_toggled.emit(header.property('variant_indices'), checked))
            self.meanings[meaning] = group, header, body, children
        return self.meanings[meaning]

    def update_rows(self, rows, languages, metadata):
        sizes = Counter(metadata[index][0] for index, _ in rows.values()
                        if index is not None and metadata[index][0] is not None)
        self.remove_rows(self._cache.keys() - rows.keys())
        self.checks = {}
        self.reloads = {}
        self.reserve_labels = []
        selected = []
        suggestions = []
        grouped = {}
        for key, (index, checked) in rows.items():
            meaning, fixed = metadata[index] if index is not None else (None, False)
            line = self.update_row(key, index, checked, meaning, sizes[meaning], languages.get(key))
            if meaning is not None:
                grouped.setdefault(meaning, []).append((index, key[1], checked, line))
            elif checked or fixed:
                selected.append(line)
            else:
                suggestions.append((self._categories.get(key) == 'translation', line))
        suggestions.sort(key=lambda item: item[0])
        self.place_lines(self.rows_layout, selected)
        self.place_lines(self.suggestions.content, [line for _, line in suggestions])
        ordered_groups = []
        for meaning, items in grouped.items():
            if len(items) == 1:
                ordered_groups.append(items[0][3])
                continue
            group, children = self.update_meaning_group(meaning, items)
            ordered_groups.append(group)
            self.place_lines(children, [line for *_, line in items])
        self.place_lines(self.meaning_layout, ordered_groups)
        for key in self.meanings.keys() - {meaning for meaning, size in sizes.items() if size > 1}:
            group, *_ = self.meanings.pop(key)
            self.meaning_layout.removeWidget(group)
            group.hide()
            group.deleteLater()
        self.suggestions.set_title(RelatedTermsTexts.tr('More suggestions (%1)').replace('%1', str(len(suggestions))))
        self.row_changes += 1

    def remove_rows(self, keys):
        for key in keys:
            line, *_ = self._cache.pop(key)
            line.hide()
            line.deleteLater()
            for layout in (self.rows_layout, self.suggestions.content):
                layout.removeWidget(line)

    def update_row(self, key, index, checked, meaning, meaning_size, language):
        """Row of one term; unchanged widgets are left alone, because every change repaints the panel."""
        line, check, count, button = self._line(key)
        line.variant_index = index
        caption = key[1]
        if meaning is not None and meaning_size == 1 and meaning.category == 'translation':
            caption = translation_caption(meaning, caption)
        elif language and meaning_size < 2:
            caption = with_language(caption, language)
        if index == 0:
            #: The search word itself in the list of similar terms.
            caption = RelatedTermsTexts.tr('%1 (search word)').replace('%1', caption)
        if check.text() != caption:
            check.setText(caption)
        if check.isChecked() != checked:
            with QSignalBlocker(check):
                check.setChecked(checked)
        if check.isEnabled() != (index != 0):
            check.setEnabled(index != 0)
        tooltip = (meaning.description or caption) if meaning is not None and meaning_size == 1 else caption
        if check.toolTip() != tooltip:
            check.setToolTip(tooltip)
        if index is None or index == 0 and 0 in self.checks:
            # Further search words: no number of their own; the result count of the
            # original search is shown at the first search word.
            button.hide()
            count.clear()
            if index is None:
                self.reserve_labels.append(check)
        else:
            self.checks[index] = (check, count)
            self.reloads[index] = button
        return line

    def update_meaning_group(self, meaning, items):
        """Group row of a meaning with several terms: title, number of terms and common check mark."""
        group, header, _, children = self.meaning_group(meaning)
        indices, terms, states, _ = zip(*items)
        title = ', '.join(terms[:3])
        if meaning.category == 'translation':
            title = translation_caption(meaning, title)
        elif self.document_languages.marked(meaning.language):
            title = with_language(title, language_name(meaning.language))
        if header.checkbox.text() != title:
            header.checkbox.setText(title)
        if header.checkbox.toolTip() != (meaning.description or title):
            header.checkbox.setToolTip(meaning.description or title)
        if header.count.text() != str(len(items)):
            header.set_count(len(items))
        if header.property('variant_indices') != indices:
            header.setProperty('variant_indices', indices)
        state = (Qt.CheckState.Checked if all(states) else
                 Qt.CheckState.PartiallyChecked if any(states) else Qt.CheckState.Unchecked)
        if header.checkbox.checkState() != state:
            with QSignalBlocker(header.checkbox):
                header.checkbox.setCheckState(state)
        return group, children

    @staticmethod
    def place_lines(layout, lines):
        for position, line in enumerate(lines):
            if layout.itemAt(position) is None or layout.itemAt(position).widget() is not line:
                layout.removeWidget(line)
                layout.insertWidget(position, line)
            if line.isHidden():
                line.show()

    def present_remembered(self,entries,variants=()):
        shown=set();self.remembered_rows=[]
        for word,entry in entries:
            for term in entry.get('excluded',()):
                key=(word,term);shown.add(key)
                if key not in self._excluded_cache:
                    #: An excluded similar term; %1 is the term.
                    caption=RelatedTermsTexts.tr('%1 (excluded)').replace('%1',term)
                    line=CheckRow(caption);line.checkbox.setEnabled(False)
                    line.checkbox.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed);line.checkbox.setToolTip(caption)
                    #: Button that allows an excluded term again; %1 is the term.
                    restore=line.arrow;restore.clicked.disconnect();restore.set_icon('rotate');restore.setAccessibleName(RelatedTermsTexts.tr('Allow %1 again').replace('%1',term));restore.setToolTip(RelatedTermsTexts.tr('Undo exclusion'));restore.show()
                    restore.clicked.connect(lambda checked=False,word=word,term=term:self.restore_requested.emit(word,term))
                    self.remembered_layout.addWidget(line);self._excluded_cache[key]=line
                self.remembered_rows.append((word,term,True,self._excluded_cache[key]))
        for key in self._excluded_cache.keys() - shown:
            line = self._excluded_cache.pop(key)
            self.remembered_layout.removeWidget(line)
            line.hide()
            line.deleteLater()
