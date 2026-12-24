"""Teil S4: Wortlisten im Hintergrund aufbauen und fertige Sprachen freischalten.

Nach ``vocabulary_sources`` startet ``start_wordlists`` den Aufbau der gewählten Sprachen
(``wordlists.Setup``: eigener Thread, je Sprache ein eigener Prozess). Ein Zeitgeber im
GUI-Thread liest den Zustand, schreibt ihn nach ``dictionary.wordlist_states`` (Seite
„Programme und Updates“, Entwurf 0452e L) und schaltet fertige Sprachen frei
(``dictionary.spelling_engines``). Bis dahin gibt es für eine Sprache nur bekannt/unbekannt.
"""
from PySide6.QtCore import QTimer

POLL_MS = 300


def wordlist_base(dictionary):
    """Listen neben OpenThesaurus (Ordner der Einstellungen), Aufbau im Zwischenspeicher."""
    folder = dictionary.base_path.parent
    return folder / 'rechtschreibung', folder / 'cache' / 'rechtschreibung'


class SpellingSetupFlow:
    def read_sources(self, dictionary, executable, publish, *, urgent=False):
        """``urgent``: only what the search waits for, the languages of the documents. The others follow."""
        from ... import diagnostics
        from ..deferred import submit

        self._source_reads.append(submit(
            self.controls.panel, 'vocabulary_sources',
            lambda event: dictionary.source_snapshot(executable, event, urgent=urgent), publish,
            lambda _: diagnostics.event('vocabulary_sources_failed')))

    def wordlist_jobs(self):
        from ...search.document_languages import DocumentLanguages
        from ...search.spelling_correction import correction_dictionaries
        from ...search.wordlists import code_for

        dictionary = self.runtime.dictionary
        languages = DocumentLanguages.of(dictionary)
        chosen = correction_dictionaries(languages.select(dictionary.spelling), main=languages.main)
        return [(code_for(item.language), item) for item in chosen]

    def start_wordlists(self):
        if self.tasks.closing:
            return None
        self.stop_wordlists()
        dictionary = self.runtime.dictionary
        if dictionary is None or not self.runtime.config.spelling_enabled:
            return None
        from ...search.wordlists import Setup
        jobs = self.wordlist_jobs()
        dictionary.spelling_engines = {}
        dictionary.wordlist_states = {}
        if not jobs:
            self.dictionary_changed.emit()
            return None
        base, cache = wordlist_base(dictionary)
        setup = self._wordlist_setup = Setup(base, cache, jobs)
        setup.start()
        timer = getattr(self, '_wordlist_timer', None)
        if timer is None:
            timer = self._wordlist_timer = QTimer(self)
            timer.setInterval(POLL_MS)
            timer.timeout.connect(self.poll_wordlists)
        timer.start()
        self.poll_wordlists()
        return setup

    def stop_wordlists(self):
        setup = getattr(self, '_wordlist_setup', None)
        if setup is not None:
            setup.cancel()
        self._wordlist_setup = None
        timer = getattr(self, '_wordlist_timer', None)
        if timer is not None:
            timer.stop()
        dictionary = self.runtime.dictionary
        if dictionary is not None:
            dictionary.spelling_engines = {}
        self.__dict__.pop('_spelling_snapshot', None)

    def wordlist_setup(self):
        return getattr(self, '_wordlist_setup', None)

    def poll_wordlists(self):
        setup = getattr(self, '_wordlist_setup', None)
        dictionary = self.runtime.dictionary
        if setup is None or dictionary is None:
            return
        states = {code: dict(state) for code, state in setup.states.items()}
        changed = states != getattr(dictionary, 'wordlist_states', {})
        dictionary.wordlist_states = states
        ready = setup.ready_paths()
        if ready != getattr(dictionary, 'spelling_engines', {}):
            from ... import diagnostics

            new = sorted(set(ready) - set(getattr(dictionary, 'spelling_engines', {})))
            dictionary.spelling_engines = ready
            for code in new:
                state = states[code]
                diagnostics.event('wordlist_ready', language=state['sprache'], elapsed_ms=round(
                    (state['dauer_s'] or 0) * 1000), size=state['groesse'])
            # Neue Sprache: Wörter neu prüfen (Schlüssel enthält die fertigen Sprachen) und vorwärmen.
            self.word_results().clear()
            self.reset_warm_up()
            text = self.controls.search_input.text().strip()
            if text and not self.tasks.closing:
                self.refresh_after_source_load()
        if changed:
            self.dictionary_changed.emit()
        if not setup.running():
            self._wordlist_timer.stop()

    def wordlist_report(self):
        """Stand für den Testlauf und die Seite „Programme und Updates“."""
        dictionary = self.runtime.dictionary
        setup = getattr(self, '_wordlist_setup', None)
        states = getattr(dictionary, 'wordlist_states', {}) if dictionary is not None else {}
        done, total = setup.summary() if setup is not None else (0, 0)
        return dict(laeuft=bool(setup and setup.running()), fertig=done, gesamt=total,
                    sprachen={code: dict(sprache=state['sprache'], zustand=state['zustand'],
                                         prozent=state['prozent'], groesse_mb=round(state['groesse'] / 2**20, 1),
                                         dauer_s=state['dauer_s'], meldung=state['meldung'])
                              for code, state in states.items()})
