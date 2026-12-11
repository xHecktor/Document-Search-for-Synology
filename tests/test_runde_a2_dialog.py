"""Signalverbindungen in einem Python-Dialog unter der Testlauf-Anwendung."""
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, qInstallMessageHandler
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QVBoxLayout, QWidget
from shiboken6 import getCppPointer

from document_search.ui.kit import Button, CheckBox
from document_search.ui.splitter_metrics import QtEventTiming, TestlaufApplication


class DialogProcessTest(unittest.TestCase):
    def test_testlauf_dialog(self):
        # A QApplication cannot be replaced in the test runner's process.
        env = dict(os.environ, SDS_QT_EREIGNISSE='0')
        result = subprocess.run(
            [sys.executable, '-m', 'unittest', 'tests.test_runde_a2_dialog.DialogClicks'],
            cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('addMetaMethod', result.stderr)


def load_tests(loader, _suite, _pattern):
    return loader.loadTestsFromTestCase(DialogProcessTest)


class DialogClicks(unittest.TestCase):
    def test_slots_and_construction(self):
        app = TestlaufApplication([])
        self.addCleanup(app.ui_watchdog.stop)
        messages, early_wrappers, calls = [], set(), []
        previous_handler = qInstallMessageHandler(lambda _type, _context, message: messages.append(message))
        self.addCleanup(qInstallMessageHandler, previous_handler)
        original = QtEventTiming.eventFilter

        def observe(timing, receiver, event):
            if event.type() == QEvent.Type.Create and type(receiver) is QWidget:
                early_wrappers.add(getCppPointer(receiver)[0])
            return original(timing, receiver, event)

        class Dialog(QDialog):
            def __init__(self):
                super().__init__()
                self.check = CheckBox('Auswahl')
                self.cancel = Button('Abbrechen')
                self.confirm = Button('Zulassen')
                layout = QVBoxLayout(self)
                for widget in (self.check, self.cancel, self.confirm):
                    layout.addWidget(widget)
                self.check.toggled.connect(self.toggled)
                self.cancel.clicked.connect(self.cancel_clicked)
                self.confirm.clicked.connect(self.confirm_clicked)

            def toggled(self, checked):
                calls.append(('toggled', checked))

            def cancel_clicked(self):
                calls.append('cancel')

            def confirm_clicked(self):
                calls.append('confirm')
                self.accept()

        # Observe Qt's construction events without holding the receiver or changing delivery.
        with patch.object(QtEventTiming, 'eventFilter', observe):
            dialog = Dialog()
        self.addCleanup(dialog.close)
        def click_controls():
            left = Qt.MouseButton.LeftButton
            QTest.mouseClick(dialog.check, left, pos=QPoint(8, dialog.check.height() // 2))
            QTest.mouseClick(dialog.cancel, left)
            QTest.mouseClick(dialog.confirm, left)

        QTimer.singleShot(0, dialog, click_controls)
        QTimer.singleShot(1000, dialog, dialog.reject)
        self.assertEqual(dialog.exec(), QDialog.DialogCode.Accepted)
        self.assertEqual(calls, [('toggled', True), 'cancel', 'confirm'])
        self.assertFalse([message for message in messages if 'addMetaMethod' in message], messages)
        self.assertNotIn(getCppPointer(dialog)[0], early_wrappers,
                         'Der Anwendungsfilter hat den Dialog während seiner Konstruktion als QWidget erhalten.')
