"""Auftrag 44 Nacharbeit (3, 5): Fehler und Platzhalter, die erst beim Abschicken gelten (Teil von
``SearchBar``; ausgelagert, damit ``search_bar.py`` unter der Grenze für UI-Dateien bleibt)."""


class SubmittedMarks:
    """Erwartet ``search_input``, ``_syntax_marks``, ``submitted_errors``, ``searched_placeholders``,
    ``set_syntax_errors``, ``update_field_highlights``, ``render_words`` und ``word_text``."""

    def inserted_placeholders(self):
        field = self.search_input
        return field.inserted_spans() if hasattr(field, 'inserted_spans') else []

    def search_text(self):
        """Suchtext für die Anfrage: ohne eingefügte, unveränderte Platzhalter (Nacharbeit 5)."""
        from .search_placeholders import without

        text = self.search_input.text()
        spans = self.inserted_placeholders()
        return without(text, spans) if spans else text

    def mark_placeholders_searched(self):
        """Beim Suchen: eingefügte Platzhalter werden rot unterstrichen und in „Gesucht wird“ genannt."""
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
        """Auftrag 44 Nacharbeit (3): Abschicken mit Syntaxfehler. Erst jetzt Meldung in „Gesucht wird“
        (``kind='error'``) und Stelle im Feld (``error``); gilt, bis sich der Text ändert."""
        self.submitted_errors = (self.search_input.text(), tuple(errors))
        self.set_syntax_errors(errors)
        self.word_text = self.search_input.text().strip()
        self.render_words()

    def drop_submitted_errors(self, text):
        """Nach dem Abschicken geändert: Markierung und „nicht gesucht“ sofort zurücknehmen."""
        if self.submitted_errors[1] and text != self.submitted_errors[0]:
            self.submitted_errors = ('', ())
            self.set_syntax_errors(())
        if self.searched_placeholders[1] and text != self.searched_placeholders[0]:
            self.searched_placeholders = ('', ())
            self.apply_error_marks()

    def shown_errors(self):
        """Beim Abschicken gemeldete Fehler, solange der Text derselbe ist; beim Tippen keine."""
        text, errors = self.submitted_errors
        return errors if text == self.search_input.text() else ()
