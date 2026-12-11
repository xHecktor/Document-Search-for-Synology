"""Aufräumen synthetischer Wortlisten nach den Fenstern und ihren Arbeitern."""
import time
from tempfile import TemporaryDirectory

from document_search.search.wordlists import release_engines


class VocabularyDirectory(TemporaryDirectory):
    def cleanup(self):
        release_engines(self.name)
        # Auftrag 44 S: Unter Windows hält ein anderer Prozess (Virenscanner der CI) eine eben geschlossene
        # Datei kurz fest (WinError 32 bei ``logs/close-haenger.txt``). Bis 2 s erneut versuchen.
        deadline = time.monotonic() + 2
        while True:
            try:
                super().cleanup()
                return
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.05)
