"""Runde L2: Rückmeldungen von Hintergrundaufgaben nach dem Schließen der Einstellungen."""
import sys
import threading
import time
import unittest
from unittest import mock


class _GatedStore:
    """Anmeldungsliste, die erst nach ``release`` antwortet (erfundene Einträge, keine echten Daten)."""

    started = threading.Event()
    release = threading.Event()
    fail = False

    def enumerate(self, *, current=None, only_targets=None):
        type(self).started.set()
        type(self).release.wait(10)
        if type(self).fail:
            raise OSError('gestellt')
        return ()


class SettingsLifetimeTests(unittest.TestCase):
    def setUp(self):
        from tests.test_nachtrag_42_r import window_runner

        self.window = window_runner(self).window
        self.addCleanup(self.window.close)
        _GatedStore.started = threading.Event()
        _GatedStore.release = threading.Event()
        self.addCleanup(_GatedStore.release.set)
        self.errors = []
        hook = sys.excepthook
        sys.excepthook = lambda kind, value, tb: self.errors.append(value)
        self.addCleanup(setattr, sys, 'excepthook', hook)

        from document_search import diagnostics

        def listen(record):
            if record.get('event') == 'ui_exception':
                self.errors.append(record)

        diagnostics.add_listener(listen)
        self.addCleanup(diagnostics.remove_listener, listen)

    def wait(self, condition, seconds=10):
        from PySide6.QtWidgets import QApplication

        ends = time.monotonic() + seconds
        while not condition():
            if time.monotonic() > ends:
                self.fail('Zeitüberschreitung')
            QApplication.processEvents()
            time.sleep(.01)

    def open_close_and_answer(self, fail):
        """Einstellungen öffnen, sofort schließen und löschen, dann antwortet die Kontenliste."""
        from PySide6.QtCore import QCoreApplication, QEvent
        from shiboken6 import isValid

        from document_search.ui.credential_panel import CredentialPanel
        from document_search.ui.dialogs import SettingsDialog

        _GatedStore.fail = fail
        defaults = dict(CredentialPanel.__init__.__kwdefaults__, factory=_GatedStore)
        with mock.patch.object(CredentialPanel.__init__, '__kwdefaults__', defaults):
            dialog = SettingsDialog(self.window.config, parent=self.window)
            panel = dialog.credentials
            panel.reload()
            self.wait(_GatedStore.started.is_set)
            identifier = panel.active
            self.assertIsNotNone(identifier)
            dialog.reject()
            dialog.deleteLater()
            self.wait(lambda: (QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete), not isValid(dialog))[1])
            _GatedStore.release.set()
            self.wait(lambda: identifier not in self.window.jobs)
            for _ in range(5):
                QCoreApplication.processEvents()
        self.assertFalse(isValid(panel))
        self.assertEqual(self.errors, [])

    def test_late_entries_after_settings_are_deleted(self):
        self.open_close_and_answer(fail=False)

    def test_late_failure_after_settings_are_deleted(self):
        self.open_close_and_answer(fail=True)

    def test_window_signals_after_settings_are_deleted(self):
        """Punkt 2: Wörterbuch (``dictionary_changed``) und Werkzeuge (``tool_updates.changed``) melden sich
        aus Hintergrundaufgaben; vor und nach dem Löschen der Einstellungen ohne Ausnahme."""
        from PySide6.QtCore import QCoreApplication, QEvent
        from shiboken6 import isValid

        from document_search.ui.dialogs import SettingsDialog

        dialog = SettingsDialog(self.window.config, parent=self.window)
        self.window.search_flow_part.dictionary_changed.emit()
        self.window.tool_updates.changed.emit()
        dialog.reject()
        dialog.deleteLater()
        self.wait(lambda: (QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete), not isValid(dialog))[1])
        self.window.search_flow_part.dictionary_changed.emit()
        self.window.tool_updates.changed.emit()
        QCoreApplication.processEvents()
        self.assertEqual(self.errors, [])

    def test_answer_reaches_an_open_panel(self):
        from document_search.ui.credential_panel import CredentialPanel
        from document_search.ui.dialogs import SettingsDialog

        defaults = dict(CredentialPanel.__init__.__kwdefaults__, factory=_GatedStore)
        _GatedStore.fail = False
        with mock.patch.object(CredentialPanel.__init__, '__kwdefaults__', defaults):
            dialog = SettingsDialog(self.window.config, parent=self.window)
            self.addCleanup(dialog.deleteLater)
            panel = dialog.credentials
            panel.reload()
            self.wait(_GatedStore.started.is_set)
            _GatedStore.release.set()
            self.wait(lambda: panel.active is None and panel.loaded)
        self.assertEqual(panel.entries, ())
        self.assertEqual(panel.status.text(), '')
        self.assertEqual(self.errors, [])


if __name__ == '__main__':
    unittest.main()
