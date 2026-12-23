"""One-use session state for a language restart, independent of search history."""

import json
import os
from pathlib import Path
import re
from tempfile import mkstemp

from . import updates
from .config.accounts import account_id
from .errors import SearchError
from .search.nas_query import NasQuery
from .search.result_filters import ResultFilters


SESSION_NAME = re.compile(r"language-session-[a-zA-Z0-9_]+\.json\Z")


def _inserted_placeholders(window):
    bar = getattr(window, "search_bar", None)
    return bar.inserted_placeholders() if bar is not None else ()


def _restore_text(field, text, placeholders):
    field.setText(text)
    for start, end in placeholders:
        field.mark_inserted(start, end)


def capture(window):
    config = window.config
    account = config.account_id
    connection = account_id(config.dsm_url, config.username) if config.dsm_url and config.username else ""
    state = {"account": account, "text": window.search_input.text(), "search": None}
    if spans := _inserted_placeholders(window):
        state["inserted_placeholders"] = spans
    scope = window.search_flow_part.last_search_scope
    active = window.search_state.active
    if active is not None and scope is not None and scope[:2] == (account, connection):
        state["search"] = {
            "nas_query": active.query.to_dict(),
            "result_filters": window.filters.values().to_dict(save=True),
            "options": {"include_drive_shared": scope[3]},
            "all_accounts": scope[2],
            "connection": connection,
        }
    return state


def write_session(settings_path, state):
    fd, filename = mkstemp(prefix="language-session-", suffix=".json", dir=Path(settings_path).parent)
    path = Path(filename)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(state, output, ensure_ascii=False)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return path


def consume(settings_path, name):
    if not name or not SESSION_NAME.fullmatch(name):
        return None
    path = Path(settings_path).parent / name
    try:
        raw = path.read_bytes()
        path.unlink()
        state = json.loads(raw)
        if not isinstance(state["text"], str) or not isinstance(state["account"], str):
            return None
        spans = state.get("inserted_placeholders", [])
        if not isinstance(spans, list) or not all(
            isinstance(span, list) and len(span) == 2 and all(type(offset) is int for offset in span)
            and 0 <= span[0] < span[1] <= len(state["text"]) for span in spans
        ):
            return None
        search = state["search"]
        if search is not None:
            NasQuery.from_dict(search["nas_query"]).criteria()
            ResultFilters.from_dict(search["result_filters"])
            if (not isinstance(search["connection"], str) or type(search["all_accounts"]) is not bool
                    or type(search["options"]["include_drive_shared"]) is not bool):
                return None
        return state
    except (OSError, SearchError, ValueError, TypeError, KeyError, OverflowError):
        return None


def account_config(config, state):
    account = next((item for item in config.accounts if item.id == state["account"] and not item.account_disabled), None)
    return config.for_account(account.id) if account is not None else config


def restore(window, state):
    _restore_text(window.search_input, state["text"], state.get("inserted_placeholders", ()))
    search = state["search"]
    if search is None or state["account"] != window.config.account_id or window.config.account_disabled:
        return

    flow = window.search_flow_part
    tasks = window._tasks

    def replay():
        if flow.offline or window.closing or tasks.action_id is not None:
            return
        config = window.config
        if state["account"] != config.account_id or config.account_disabled or window.search_state.active is not None:
            return
        connection = account_id(config.dsm_url, config.username) if config.dsm_url and config.username else ""
        if connection != search["connection"]:
            return
        text = window.search_input.text()
        placeholders = _inserted_placeholders(window)
        window._runtime.search_all_accounts = search["all_accounts"]
        window.query_bar_part.restore_history_query(search)
        flow.execute_query(NasQuery.from_dict(search["nas_query"]), record_history=False)
        if window.search_input.text() != text:
            _restore_text(window.search_input, text, placeholders)
            window.prepare_query()

    if window.demo:
        replay()
        return

    from PySide6.QtCore import QTimer

    connection_changed = window.connection.state_changed
    lost_connection = False
    waiting_for = None

    def stop_waiting():
        connection_changed.disconnect(on_disconnection)
        if waiting_for is not None:
            tasks.finished.disconnect(on_finished)

    def on_disconnection(status, _text):
        nonlocal lost_connection
        if status in {"error", "signed_out"}:
            lost_connection = True
            stop_waiting()

    def on_finished(identifier):
        if identifier == waiting_for:
            stop_waiting()
            replay()

    def attempt():
        nonlocal waiting_for
        if lost_connection:
            return
        if not flow.offline and not window.closing and tasks.action_id is not None:
            waiting_for = tasks.action_id
            tasks.finished.connect(on_finished)
            return
        stop_waiting()
        replay()

    def on_connection(status, _text):
        if status == "connected":
            connection_changed.disconnect(on_connection)
            connection_changed.connect(on_disconnection)
            QTimer.singleShot(0, window, attempt)

    connection_changed.connect(on_connection)


def restart(window):
    settings_path = window.settings_store.path
    path = write_session(settings_path, capture(window))
    args = ["--restore-language-session", path.name]
    if window.demo:
        args.append("--demo")
        if probe := getattr(window, "language_restart_probe", None):
            args.extend(["--sprachneustart-probe", probe, "--ohne-startbild"])
    try:
        updates.restart_for_update(settings_path=settings_path, update=False, application_args=args)
    except SearchError:
        path.unlink(missing_ok=True)
        raise
    window.close()
