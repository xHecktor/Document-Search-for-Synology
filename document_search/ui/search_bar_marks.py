"""Errors and placeholders that apply only on submitting (part of ``SearchBar``;
separate so that ``search_bar.py`` stays below the limit for UI files)."""


class SubmittedMarks:
    """Expects ``search_input``, ``_syntax_marks``, ``submitted_errors``, ``searched_placeholders``,
    ``set_syntax_errors``, ``update_field_highlights``, ``render_words`` and ``word_text``."""

    def inserted_placeholders(self):
        field = self.search_input
        return field.inserted_spans() if hasattr(field, 'inserted_spans') else []

    def search_text(self):
        """Search text for the request: without inserted, unchanged placeholders."""
        from .search_placeholders import without

        text = self.search_input.text()
        spans = self.inserted_placeholders()
        return without(text, spans) if spans else text

    def mark_placeholders_searched(self):
        """On searching: inserted placeholders get a red underline and are named in "Searching for"."""
        spans = tuple(self.inserted_placeholders())
        self.searched_placeholders = (self.search_input.text(), spans)
        self.update_field_highlights()
        self.apply_error_marks()

    def searched_placeholder_spans(self):
        text, spans = self.searched_placeholders
        return [span for span in spans if text == self.search_input.text()]

    def apply_error_marks(self):
        text, ranges = self._syntax_marks
        ranges = ranges if text == self.search_input.text() else ()
        self.search_input.set_highlights('error', [*ranges, *self.searched_placeholder_spans()])

    def submit_errors(self, errors):
        """Submitting with a syntax error. Only now the message in "Searching for" (``kind='error'``)
        and the place in the field (``error``); valid until the text changes."""
        self.submitted_errors = (self.search_input.text(), tuple(errors))
        self.set_syntax_errors(errors)
        self.word_text = self.search_input.text().strip()
        self.render_words()

    def drop_submitted_errors(self, text):
        """Changed after submitting: take back the mark and "not searched" at once."""
        if self.submitted_errors[1] and text != self.submitted_errors[0]:
            self.submitted_errors = ('', ())
            self.set_syntax_errors(())
        if self.searched_placeholders[1] and text != self.searched_placeholders[0]:
            self.searched_placeholders = ('', ())
            self.apply_error_marks()

    def shown_errors(self):
        """Errors reported on submitting, as long as the text is the same; none while typing."""
        text, errors = self.submitted_errors
        return errors if text == self.search_input.text() else ()
