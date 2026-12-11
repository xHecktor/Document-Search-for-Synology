"""Restart state is a one-use handoff and never uses the search history."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from document_search import language_session, updates
from document_search.config.settings import Config
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters


class Connection(QObject):
    state_changed = Signal(str, str)


class Tasks(QObject):
    finished = Signal(int)
    action_id = 1


class LanguageSessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_snapshot_restores_draft_and_last_query_separately_and_is_consumed_once(self):
        window = SimpleNamespace(
            config=Config(history_enabled=False), search_input=SimpleNamespace(text=lambda: "Synthetic draft"),
            search_flow_part=SimpleNamespace(last_search_scope=("", "", False, True)),
            search_state=SimpleNamespace(active=SimpleNamespace(query=NasQuery(text="Synthetic query"))),
            filters=SimpleNamespace(values=ResultFilters),
        )
        with TemporaryDirectory() as folder:
            settings = Path(folder) / "settings.json"
            path = language_session.write_session(settings, language_session.capture(window))
            self.assertIsNone(language_session.consume(settings, "../" + path.name))
            state = language_session.consume(settings, path.name)
            self.assertEqual(state["text"], "Synthetic draft")
            self.assertEqual(state["search"]["nas_query"]["text"], "Synthetic query")
            self.assertFalse(path.exists())
            self.assertIsNone(language_session.consume(settings, path.name))

    def connected_while_busy(self):
        window = QObject()
        window.demo = window.closing = False
        window.config = Config()
        window.connection = Connection(window)
        window._tasks = Tasks(window)
        window._runtime = SimpleNamespace(search_all_accounts=False)
        window.search_flow_part = SimpleNamespace(offline=False, execute_query=Mock())
        window.search_input = Mock()
        window.search_state = SimpleNamespace(active=None)
        window.query_bar_part = Mock()
        query = NasQuery(text="Synthetic query")
        language_session.restore(window, {"account": "", "text": "Synthetic draft", "search": {
            "connection": "", "all_accounts": False, "nas_query": query.to_dict(),
            "result_filters": ResultFilters().to_dict(), "options": {"include_drive_shared": True},
        }})
        window.connection.state_changed.emit("connected", "Verbunden")
        self.app.processEvents()
        window.search_flow_part.execute_query.assert_not_called()
        return window, query

    def test_waits_for_the_active_task_once_despite_two_connection_notifications(self):
        window, query = self.connected_while_busy()
        window.connection.state_changed.emit("connected", "Verbunden")
        self.app.processEvents()
        window._tasks.finished.emit(2)
        window.search_flow_part.execute_query.assert_not_called()
        window._tasks.action_id = None
        window._tasks.finished.emit(1)
        self.app.processEvents()
        window.connection.state_changed.emit("error", "Nicht erreichbar")
        window.connection.state_changed.emit("connected", "Verbunden")
        self.app.processEvents()
        window.search_flow_part.execute_query.assert_called_once_with(query, record_history=False)

    def test_discards_waiting_search_if_connection_returns_before_task_finishes(self):
        window, _ = self.connected_while_busy()
        window.search_flow_part.offline = True
        window.connection.state_changed.emit("error", "Nicht erreichbar")
        window.search_flow_part.offline = False
        window.connection.state_changed.emit("connected", "Verbunden")
        self.app.processEvents()
        window._tasks.action_id = None
        window._tasks.finished.emit(1)
        self.app.processEvents()
        window.search_flow_part.execute_query.assert_not_called()

    def test_discards_waiting_search_if_another_task_is_running_at_retry(self):
        window, _ = self.connected_while_busy()
        window._tasks.action_id = 2
        window._tasks.finished.emit(1)
        self.app.processEvents()
        window._tasks.action_id = None
        window._tasks.finished.emit(2)
        window.connection.state_changed.emit("connected", "Verbunden")
        self.app.processEvents()
        window.search_flow_part.execute_query.assert_not_called()

    def test_launch_reuses_the_waiting_launcher_without_requesting_an_update(self):
        with TemporaryDirectory() as folder:
            settings = Path(folder) / "settings.json"
            with patch.object(updates.console_process, "popen", new_callable=Mock) as popen:
                updates.restart_for_update(settings_path=settings, update=False,
                                           application_args=("--restore-language-session", "language-session-test.json"))
            args = popen.call_args.args[0]
            self.assertNotIn("--update", args)
            self.assertEqual(args[args.index("--wait-pid") + 1], str(os.getpid()))
            self.assertEqual(args[args.index("--settings") + 1], str(settings.resolve()))
            self.assertEqual(args[-2:], ["--restore-language-session", "language-session-test.json"])
