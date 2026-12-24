"""Loading step and memory limit of the main search (part of ``RelatedFlow``)."""


class LoadStepFlow:
    def begin_load_step(self):
        """Per search start: loading step from the beginning, new memory counter (all sources of this start)."""
        from ...search.result_memory import ResultMemory, effective_memory_mb

        progress = self.search_progress
        progress.step_loaded = 0
        progress.step_done = False
        progress.memory_full = False
        progress.nas_end = None
        progress.memory = ResultMemory(effective_memory_mb(self.runtime.config))
        self.controls.model.memory = progress.memory

    def load_step(self, load_all=False):
        """Results per loading step; 0 = all (setting 0 or "Load all")."""
        return 0 if load_all else max(0, int(getattr(self.runtime.config, 'load_step', 0) or 0))

    def can_continue(self, load_all=False):
        progress = self.search_progress
        if progress.memory_full or (progress.memory is not None and progress.memory.reached):
            return False
        step = self.load_step(load_all)
        return not step or progress.step_loaded < step

    def queue_related_variants(self, variants):
        """With a loading step the terms load through the same pages as the main search (main search first, then
        up to 1,000 per term) and count toward the same step."""
        progress = self.search_progress
        progress.excluded_variants.difference_update(variant.index for variant in variants)
        if (progress.end_state == 'observed' or progress.variant_index) and not (
                progress.loading or progress.prefetch_pending or progress.expansion_waiting):
            current = progress.search_variants[progress.variant_index]
            if progress.variant_index == 0 or not current.limit or progress.variant_count >= current.limit or (
                    progress.last_results is not None and progress.last_results.page.next_offset is None):
                self.advance_variant()
        self.refresh_requested.emit()
