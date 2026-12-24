"""Clean up synthetic word lists after the windows and their workers."""
import time
from tempfile import TemporaryDirectory

from document_search.search.wordlists import release_engines


class VocabularyDirectory(TemporaryDirectory):
    def cleanup(self):
        release_engines(self.name)
        # On Windows another process (virus scanner of the CI) briefly holds a file that was just closed (WinError 32
        # for ``logs/close-haenger.txt``). Retry for up to 2 s.
        deadline = time.monotonic() + 2
        while True:
            try:
                super().cleanup()
                return
            except PermissionError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.05)
