"""Choosing related terms: switching them on and off, adding, searching and restoring them."""
from __future__ import annotations
from dataclasses import replace


def from_dictionary(variant):
    """Terms from dictionaries and word forms; the others were added by hand."""
    return bool(variant.category or variant.is_word_form)


class RelatedChoices:
    """Part of ``RelatedFlow``."""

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
