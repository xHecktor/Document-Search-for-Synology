"""Teil Q11, seit S6: Rechtschreibung nach dem Laden vorwärmen.

Nach ``vocabulary_sources`` (und wenn eine Wortliste fertig wird) lädt ``warm_up`` je
gewählter Sprache das Hunspell-Wörterbuch und öffnet die SQLite-Datei der
Vorschlagssuche, im Hintergrund. Tippen bricht das Vorwärmen ab; nach einer kurzen
Pause geht es mit den restlichen Sprachen weiter. Protokolliert wird nur
``dictionaries_ready`` (Teil Q10), einmal je geladenem Wörterbuchstand.
"""
from PySide6.QtCore import QTimer


RESUME_MS = 1500


class SpellingWarmup:
    def setup_warm_up(self):
        self._warm_task = None
        self._warm_reported = False
        # 0460c: Zähler, damit Neustarts durch Tippen oder neues Laden belegbar sind.
        self.warm_state = dict(starts=0, resets=0, pauses=0, finished_runs=0, times={})
        self.warm_timer = QTimer(self)
        self.warm_timer.setSingleShot(True)
        self.warm_timer.setInterval(RESUME_MS)
        self.warm_timer.timeout.connect(self.start_warm_up)
        self.controls.search_input.textEdited.connect(self.pause_warm_up)

    def warm_selection(self):
        """Je gewählter Sprache das Wörterbuch, das die Prüfung nimmt (Hauptsprache zuerst)."""
        dictionary = self.runtime.dictionary
        if dictionary is None or not self.runtime.config.spelling_enabled:
            return ()
        return self.spelling_inputs()[2].dictionaries

    def reset_warm_up(self):
        """Neuer Wörterbuchstand (``vocabulary_sources``): neu vorwärmen und neu melden."""
        if self.tasks.closing:
            return
        self.cancel_warm_up()
        dictionary = self.runtime.dictionary
        if dictionary is not None:
            dictionary.warmed_spelling = ()
        self._warm_reported = False
        self.warm_state['resets'] += 1
        self.warm_state['times'] = {}
        self.start_warm_up()

    def cancel_warm_up(self):
        task = getattr(self, '_warm_task', None)
        if task is not None:
            task.cancelled.set()
        self._warm_task = None
        if hasattr(self, 'warm_timer'):
            self.warm_timer.stop()

    def warm_up_running(self):
        return getattr(self, '_warm_task', None) is not None or (hasattr(self, 'warm_timer') and self.warm_timer.isActive())

    def pause_warm_up(self, *_):
        if self.tasks.closing or getattr(self, '_warm_task', None) is None:
            return
        self.cancel_warm_up()
        self.warm_state['pauses'] += 1
        self.warm_timer.start()

    def start_warm_up(self):
        if self.tasks.closing:
            return
        from ...search.spelling_correction import Spelling, warm_up
        from ..deferred import lane, submit

        dictionary = self.runtime.dictionary
        if dictionary is None or not getattr(dictionary, 'sources_ready', True):
            return
        if getattr(self, '_warm_task', None) is not None:
            return
        selection = self.warm_selection()
        pending = tuple(item for item in selection if item.language not in dictionary.warmed_spelling)
        if not pending:
            if selection:
                self.report_dictionaries_ready(selection)
            return
        spelling = dictionary.spelling
        snapshot = self.spelling_inputs()[2]
        names = {item.language for item in pending}
        target = Spelling(pending, snapshot.engines, main=snapshot.main)
        target.dictionaries = tuple(item for item in snapshot.dictionaries if item.language in names)

        def operation(event):
            with low_priority():
                return warm_up(target, event)

        def publish(times):
            if self._warm_task is not task:
                return
            self._warm_task = None
            self.warm_state['finished_runs'] += 1
            if dictionary.spelling is not spelling:
                return
            self.warm_state['times'].update(times)
            dictionary.warmed_spelling = tuple(dict.fromkeys((*dictionary.warmed_spelling, *times)))
            if set(times) == {item.language for item in pending}:
                self.start_warm_up()
            # Sonst wurde abgebrochen; ``pause_warm_up`` setzt später fort.

        task = submit(self.controls.panel, 'spelling_warmup', operation, publish,
                      lambda _: setattr(self, '_warm_task', None), pool=lane(self.controls.panel, 'rechtschreibung'))
        self.warm_state['starts'] += 1
        self._warm_task = task

    def report_dictionaries_ready(self, selection):
        from ... import diagnostics, startup_clock

        if self._warm_reported:
            return
        self._warm_reported = True
        times = self.warm_state['times']
        details = ', '.join(f'{item.language}={times[item.language]:.1f} ms' for item in selection if item.language in times)
        diagnostics.event('dictionaries_ready', elapsed_ms=startup_clock.elapsed_ms(), count=len(selection),
                          route_details=details)

    def warm_report(self):
        """Stand des Vorwärmens für den Testlauf (keine Wörter, nur Sprachen und Zeiten)."""
        dictionary = self.runtime.dictionary
        selection = self.warm_selection()
        warmed = set(getattr(dictionary, 'warmed_spelling', ()) or ())
        return dict(laeuft=getattr(self, '_warm_task', None) is not None,
                    fortsetzen_geplant=self.warm_timer.isActive(),
                    fertig=[item.language for item in selection if item.language in warmed],
                    offen=[item.language for item in selection if item.language not in warmed],
                    ms_je_sprache=dict(self.warm_state['times']), starts=self.warm_state['starts'],
                    neu_geladen=self.warm_state['resets'], pausen=self.warm_state['pauses'],
                    beendete_laeufe=self.warm_state['finished_runs'])


class low_priority:
    """Arbeits-Thread unter Windows mit niedrigerer Priorität; sonst ohne Wirkung."""

    def __enter__(self):
        self.restore = None
        try:
            import ctypes
            kernel = ctypes.windll.kernel32
            handle = kernel.GetCurrentThread()
            previous = kernel.GetThreadPriority(handle)
            if kernel.SetThreadPriority(handle, -1):  # THREAD_PRIORITY_BELOW_NORMAL
                self.restore = lambda: kernel.SetThreadPriority(handle, previous)
        except (AttributeError, OSError):
            pass
        return self

    def __exit__(self, *_):
        if self.restore is not None:
            self.restore()
