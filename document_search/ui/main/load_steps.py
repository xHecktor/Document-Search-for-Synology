"""Abnahme L, Punkt 1 und 6: Ladeschritt und Speichergrenze der Hauptsuche (Teil von ``RelatedFlow``)."""


class LoadStepFlow:
    def begin_load_step(self):
        """Je Suchstart: Ladeschritt von vorn, neuer Speicherzähler (alle Quellen dieses Suchstarts)."""
        from ...search.result_memory import ResultMemory, effective_memory_mb

        progress = self.search_progress
        progress.step_loaded = 0
        progress.step_done = False
        progress.memory_full = False
        progress.nas_end = None
        progress.memory = ResultMemory(effective_memory_mb(self.runtime.config))
        self.controls.model.memory = progress.memory

    def load_step(self, load_all=False):
        """Treffer je Ladeschritt; 0 = alles (Einstellung 0 oder „Alle laden“)."""
        return 0 if load_all else max(0, int(getattr(self.runtime.config, 'load_step', 0) or 0))

    def can_continue(self, load_all=False):
        progress = self.search_progress
        if progress.memory_full or (progress.memory is not None and progress.memory.reached):
            return False
        step = self.load_step(load_all)
        return not step or progress.step_loaded < step

    def queue_related_variants(self, variants):
        """Mit Ladeschritt laden die Begriffe über dieselben Seiten wie die Hauptsuche (erst Hauptsuche, dann
        je Begriff bis 1.000) und zählen zum selben Schritt (Punkt 1)."""
        progress = self.search_progress
        progress.excluded_variants.difference_update(variant.index for variant in variants)
        if (progress.end_state == 'observed' or progress.variant_index) and not (
                progress.loading or progress.prefetch_pending or progress.expansion_waiting):
            current = progress.search_variants[progress.variant_index]
            if progress.variant_index == 0 or not current.limit or progress.variant_count >= current.limit or (
                    progress.last_results is not None and progress.last_results.page.next_offset is None):
                self.advance_variant()
        self.refresh_requested.emit()
