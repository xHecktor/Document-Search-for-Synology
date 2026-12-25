"""Build word lists in the background and enable finished languages.

After ``vocabulary_sources``, ``start_wordlists`` starts building the selected languages
(``wordlists.Setup``: its own thread, one process per language). A timer in the GUI thread reads the
state, writes it to ``dictionary.wordlist_states`` ("Programs and updates" page) and enables finished
languages (``dictionary.spelling_engines``). Until then a language only has known/unknown.
"""
from PySide6.QtCore import QTimer

from ...config.legacy_names import SPELLING_FOLDER

POLL_MS = 300


def wordlist_base(dictionary):
    """Lists next to OpenThesaurus (settings folder), built in the cache."""
    folder = dictionary.base_path.parent
    return folder / SPELLING_FOLDER, folder / 'cache' / SPELLING_FOLDER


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

    def start_wordlists(self, *, restart=True):
        """``restart=False``: a build of the same dictionaries goes on; the second reading of the sources
        adds only word indexes and must not cancel minutes of work."""
        if self.tasks.closing:
            return None
        if not restart and self.builds_same_wordlists():
            return self._wordlist_setup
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

    def builds_same_wordlists(self):
        setup = self.wordlist_setup()
        if setup is None or self.runtime.dictionary is None or not self.runtime.config.spelling_enabled:
            return False
        files = lambda jobs: [(code, item.dictionary, item.affix) for code, item in jobs]
        return files(setup.jobs) == files(self.wordlist_jobs())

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
                diagnostics.event('wordlist_ready', language=state['language'], elapsed_ms=round(
                    (state['duration_s'] or 0) * 1000), size=state['size'])
            # New language: check words again (the key contains the finished languages) and warm up.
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
        """State for the test run and the "Programs and updates" page."""
        dictionary = self.runtime.dictionary
        setup = getattr(self, '_wordlist_setup', None)
        states = getattr(dictionary, 'wordlist_states', {}) if dictionary is not None else {}
        done, total = setup.summary() if setup is not None else (0, 0)
        return dict(running=bool(setup and setup.running()), done=done, total=total,
                    languages={code: dict(language=state['language'], state=state['state'],
                                         percent=state['percent'], size_mb=round(state['size'] / 2**20, 1),
                                         duration_s=state['duration_s'], message=state['message'])
                              for code, state in states.items()})
