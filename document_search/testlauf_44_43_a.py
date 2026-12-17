"""Read-only acceptance actions for the language foundation."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6 import QtGui
from PySide6.QtGui import QFontMetrics, QFontMetricsF, QTextDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QAbstractButton, QAbstractScrollArea, QLabel, QWidget

from . import __version__, console_process, i18n
from .config.settings import Config, SettingsStore
from .testlauf_wait import wait_ms


WINDOWS = ("testlauf_zustimmung", "ueber", "vorschau", "hauptfenster", "ocr", "filterleiste", "suchbedingungen",
           "pdfpruefung", "netzdialoge", "einrichtung", "einstellungen", "einstellungen_konten", "rest_b")
LANGUAGE_ACTIONS = ("sprachpruefung", "textvergleich", "sprachneustart")
PREFERENCES = ("auto", *i18n.LANGUAGES)

# Visible texts of 0.44.0, sorted with repetitions (e.g. title and heading).
GERMAN_0440 = {
    "testlauf_zustimmung": sorted([
        "Testlauf zulassen?", "Testlauf zulassen?", "Zulassen", "Abbrechen",
        "Ein Testlauf will die App mit deiner NAS-Sitzung steuern. Zulassen?\n\n"
        "Ohne Bestätigung innerhalb von 60 Sekunden wird abgebrochen. Nur einen selbst gestarteten Testlauf zulassen.",
    ]),
    "ueber": sorted([
        "Über Document Search for Synology", "Über Document Search for Synology", "OK",
        "Document Search for Synology " + __version__,
    ]),
}


def plain_text(widget):
    text = widget.text()
    if isinstance(widget, QLabel) and widget.textFormat() == Qt.TextFormat.RichText:
        document = QTextDocument()
        document.setHtml(text)
        return document.toPlainText()
    return text


def _inside_scroll_viewport(widget, root):
    ancestor = widget.parentWidget()
    while ancestor is not None and ancestor is not root:
        area = ancestor.parentWidget()
        if isinstance(area, QAbstractScrollArea) and area.viewport() is ancestor:
            return True
        ancestor = area
    return False


# Fractional text sizes count as fitting when they exceed the space by less than half a pixel: the
# same rounding as ``QFontMetrics.height()``, which the single-line branch compares.
ROUNDING = 0.5


def text_fits(widget, text, rect, metrics, exact=None):
    """Whether ``text`` fits into ``rect`` of ``widget``; also the branch and the needed size.

    The branch names the measurement (``word_wrap``, ``rich_text``, ``height_for_width``, ``lines``) so a
    report tells a platform font effect from a clipped text. ``exact`` are the fractional metrics of the
    font (``QFontMetricsF``); by default those of the widget.
    """
    if isinstance(widget, QLabel) and widget.wordWrap():
        for_word_wrap = int(Qt.TextFlag.TextWordWrap)
        needed = metrics.boundingRect(0, 0, rect.width(), 10000, for_word_wrap, text)
        size = (needed.width(), needed.height())
        if size[0] <= rect.width() and size[1] <= rect.height():
            return True, "word_wrap", size
        # The integer rectangle rounds the fractional line height up: with fractional font metrics
        # (Windows, DirectWrite, display scale 125 % or 150 %) a line of 14.3 px needs 15 px there,
        # while QFontMetrics.height() and the label layout use 14 px. Compare the fractional size.
        exact = exact if exact is not None else QFontMetricsF(widget.font())
        fractional = exact.boundingRect(QRectF(0, 0, rect.width(), 10000), for_word_wrap, text)
        fits = (fractional.width() <= rect.width() + ROUNDING
                and fractional.height() <= rect.height() + ROUNDING)
        return fits, "word_wrap", size
    if (isinstance(widget, QLabel) and widget.textFormat() != Qt.TextFormat.PlainText
            and QtGui.Qt.mightBeRichText(widget.text())):
        # Rich text (e.g. a kit choice link with its menu mark as image): measure the rendered
        # document, not the plain text in the base font, whose object replacement character
        # has a different width on every system.
        document = QTextDocument()
        document.setDefaultFont(widget.font())
        document.setDocumentMargin(0)
        document.setHtml(widget.text())
        size = (document.idealWidth(), metrics.height())
        return size[0] <= rect.width() + 0.5 and size[1] <= rect.height(), "rich_text", size
    if isinstance(widget, QAbstractButton) and widget.hasHeightForWidth():
        # Kit check boxes wrap long text; their height follows the width.
        size = (widget.width(), widget.heightForWidth(widget.width()))
        return size[1] <= widget.height(), "height_for_width", size
    size = (max((metrics.horizontalAdvance(line) for line in text.splitlines()), default=0), metrics.height())
    return size[0] <= rect.width() and size[1] <= rect.height(), "lines", size


def measure_dialog(dialog, *, include_geometry=False):
    texts = {"fenstertitel": dialog.windowTitle()}
    clipped = []
    geometry = {}
    outside = []
    scroll_content = 0
    for index, widget in enumerate(dialog.findChildren(QWidget)):
        if not widget.isVisibleTo(dialog) or widget.maximumHeight() == 0:
            # A widget collapsed to zero height on purpose (e.g. a reason row shown as tooltip) shows no text.
            continue
        key = widget.objectName() or f"{type(widget).__name__}[{index}]"
        area = widget.rect().translated(widget.mapTo(dialog, QPoint()))
        if not dialog.rect().contains(area):
            if _inside_scroll_viewport(widget, dialog):
                scroll_content += 1
            else:
                outside.append(key)
        if not isinstance(widget, (QLabel, QAbstractButton)) or not widget.text():
            continue
        text = texts[key] = plain_text(widget)
        if widget.toolTip():
            continue
        rect = widget.contentsRect()
        metrics = QFontMetrics(widget.font())
        fits, branch, needed = text_fits(widget, text, rect, metrics)
        if not fits:
            clipped.append(key)
            if include_geometry:
                exact = QFontMetricsF(widget.font())
                fractional = exact.boundingRect(QRectF(0, 0, rect.width(), 10000),
                                                int(Qt.TextFlag.TextWordWrap), text)
                geometry[key] = dict(text=text, width=rect.width(), height=rect.height(),
                                     advance=metrics.horizontalAdvance(text), font_height=metrics.height(),
                                     font_spacing=metrics.lineSpacing(), branch=branch,
                                     needed_width=needed[0], needed_height=needed[1],
                                     font_height_exact=round(exact.height(), 3),
                                     font_spacing_exact=round(exact.lineSpacing(), 3),
                                     needed_height_exact=round(fractional.height(), 3),
                                     size_hint_height=widget.sizeHint().height())
    result = {
        "texte": texts,
        "texte_ohne_klammern": [key for key, text in texts.items()
                                 if not (text.startswith("[") and text.endswith("]"))],
        "abgeschnitten_ohne_tooltip": clipped,
        "ausserhalb": outside,
        "ausserhalb_in_bildlaufbereichen": scroll_content,
    }
    if include_geometry:
        result["text_geometrie"] = geometry
    return result


def _geometry(root):
    return [(widget.x(), widget.y(), widget.width(), widget.height())
            for widget in root.findChildren(QWidget) if widget.isVisibleTo(root)]


def settle_layout(root, *, step_ms=25, quiet_steps=2, limit_ms=1000):
    """Wait until the geometry of ``root`` and its children stays the same for ``quiet_steps`` steps.

    Collapsible sections, wrapped rows and scroll bodies settle in several queued layout passes; on a
    desktop the resize events of the window system arrive on their own. A fixed wait measured them half
    laid out under load (labels 13 px high instead of 22 px).
    """
    wait_ms(step_ms)
    before = _geometry(root)
    waited, quiet = step_ms, 0
    while waited < limit_ms and quiet < quiet_steps:
        wait_ms(step_ms)
        waited += step_ms
        after = _geometry(root)
        quiet = quiet + 1 if after == before else 0
        before = after

def measure_snapshot(capture, pseudo_defects):
    clipped = []
    geometry = {}
    outside = []
    scroll_content = 0

    def inspect(state, root):
        nonlocal scroll_content
        # Widget creation, font matching and the metadata reflow use queued layout events.
        settle_layout(root)
        result = measure_dialog(root, include_geometry=True)
        if result["abgeschnitten_ohne_tooltip"] or result["ausserhalb"]:
            # A finding must survive a longer quiet period; a layout pass still under way is no finding.
            settle_layout(root, quiet_steps=8, limit_ms=3000)
            result = measure_dialog(root, include_geometry=True)
        geometry.update((f"{state}/{key}", value) for key, value in result["text_geometrie"].items())
        clipped.extend(f"{state}/{key}" for key in result["abgeschnitten_ohne_tooltip"])
        outside.extend(f"{state}/{key}" for key in result["ausserhalb"])
        scroll_content += result["ausserhalb_in_bildlaufbereichen"]

    states = capture(inspect=inspect)
    return {
        "texte": states,
        "texte_ohne_klammern": pseudo_defects(states),
        "abgeschnitten_ohne_tooltip": clipped,
        "text_geometrie": geometry,
        "ausserhalb": outside,
        "ausserhalb_in_bildlaufbereichen": scroll_content,
    }


def own_window(runner, window):
    """Register a snapshot window with the Testlauf dialog watcher until it is released."""
    runner.surface_dialogs.add(window)
    return lambda: runner.surface_dialogs.discard(window)


def window_step(runner, step):
    name = step["fenster"]
    pseudo = step["aktion"] == "sprachpruefung"
    if name in {"vorschau", "hauptfenster", "ocr", "filterleiste", "suchbedingungen", "pdfpruefung", "netzdialoge", "einrichtung",
                "einstellungen", "einstellungen_konten", "rest_b"}:
        if name == "vorschau":
            from .testlauf_preview_texts import german_reference, measured_preview as measure, preview_texts as capture
        elif name == "hauptfenster":
            from .testlauf_main_window_texts import german_reference, main_window_texts as capture, measured_main_window as measure
        elif name == "filterleiste":
            # Menus are captured without exec(); the snapshot opens no modal window to register.
            from .testlauf_filter_bar_texts import filter_bar_texts as capture, german_reference, measured_filter_bar as measure
        elif name == "suchbedingungen":
            from .testlauf_search_condition_texts import (
                german_reference, measured_search_conditions as measure, search_condition_texts as capture)
        elif name == "netzdialoge":
            from .testlauf_network_dialog_texts import (
                german_reference, measured_network_dialogs as measure, network_dialog_texts as capture)
        elif name == "pdfpruefung":
            from .testlauf_pdf_audit_texts import german_reference, measured_pdf_audit as measure, pdf_audit_texts as capture
        elif name == "einrichtung":
            from .testlauf_setup_tool_texts import german_reference, measured_setup_tools as measure, setup_tool_texts as capture
        elif name == "einstellungen":
            from .testlauf_settings_texts import german_reference, measured_settings as measure, settings_texts as capture
        elif name == "einstellungen_konten":
            from .testlauf_settings_account_texts import (
                german_reference, measured_settings_accounts as measure, settings_account_texts as capture)
        elif name == "rest_b":
            from .testlauf_rest_b_texts import german_reference, measured_rest_b as measure, rest_b_texts as capture
        else:
            from .testlauf_ocr_texts import german_reference, measured_ocr as measure, ocr_texts as capture

        # The OCR, search-condition, PDF check, network, setup, settings, account settings and rest_b
        # snapshots show their own windows; they belong to this step.
        owned = (dict(own=lambda window: own_window(runner, window))
                 if name in {"ocr", "suchbedingungen", "pdfpruefung", "netzdialoge", "einrichtung",
                             "einstellungen", "einstellungen_konten", "rest_b"} else {})
        with i18n.using_language(QApplication.instance(), "pseudo" if pseudo else "de"):
            if pseudo:
                result = measure(**owned)
            else:
                actual = capture(**owned)
        # Tasks of the running window that started during the snapshot were not announced (isolated());
        # the stand-in runners of the tests observe no tasks.
        if hasattr(runner, "wire_tasks"):
            runner.wire_tasks()
        runner.extra.update(fenster=name, sprache="pseudo" if pseudo else "de")
        if pseudo:
            runner.extra.update(result)
            if any(result[key] for key in ("texte_ohne_klammern", "abgeschnitten_ohne_tooltip", "ausserhalb")):
                raise AssertionError("Die Pseudosprache hat Beanstandungen im Fenster.")
        else:
            expected = german_reference()
            runner.extra.update(texte_referenz=expected, texte_aktuell=actual,
                                unveraendert=actual == expected)
            if actual != expected:
                raise AssertionError("Sichtbare Texte weichen vom Referenzabzug ab.")
        return
    with i18n.using_language(QApplication.instance(), "pseudo" if pseudo else "de"):
        result = _dialog(name, runner.window, own=lambda dialog: own_window(runner, dialog))
    runner.extra.update(fenster=name, sprache="pseudo" if pseudo else "de")
    if pseudo:
        runner.extra.update(result)
        if any(result[key] for key in ("texte_ohne_klammern", "abgeschnitten_ohne_tooltip", "ausserhalb")):
            raise AssertionError("Die Pseudosprache hat Beanstandungen im Fenster.")
    else:
        actual = sorted(result["texte"].values())
        expected = dialog_reference(name)
        runner.extra.update(texte_0440=expected, texte_aktuell=actual, unveraendert=actual == expected)
        if actual != expected:
            raise AssertionError("Sichtbare Texte weichen von 0.44.0 ab.")


def _dialog(name, parent=None, *, own=None):
    """Measure the consent or About dialog of the Testlauf step."""
    from .text_snapshot import isolated
    from .ui.navigation import about_dialog
    from .ui.testlauf_consent import consent_dialog

    with isolated():
        build = about_dialog if name == "ueber" else consent_dialog
        dialog = build(parent)
        release = own(dialog) if own is not None else None
        try:
            dialog.show()
            wait_ms(0)
            return measure_dialog(dialog)
        finally:
            dialog.reject()
            if release is not None:
                release()
            dialog.deleteLater()


def dialog_reference(name):
    """Visible texts of the consent or About dialog, sorted with repetitions."""
    return GERMAN_0440[name]


def consent_texts():
    return sorted(_dialog("testlauf_zustimmung")["texte"].values())


def about_texts():
    return sorted(_dialog("ueber")["texte"].values())


def measured_consent():
    return _dialog("testlauf_zustimmung")


def measured_about():
    return _dialog("ueber")


def restart_step(runner, step):
    """Start a separate demo, use the restart button, and read the relaunched process's report."""
    preference = step.get("sprache", "en")
    root = Path(__file__).resolve().parents[1]
    with TemporaryDirectory(prefix="sds-sprachneustart-", ignore_cleanup_errors=True) as directory:
        folder = Path(directory)
        settings = folder / "settings.json"
        SettingsStore(settings).save(Config(history_enabled=False, spelling_enabled=False))
        args = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(root / "main.py")]
        args += ["--demo", "--ohne-startbild", "--settings", str(settings), "--sprachneustart-probe", preference]
        with (folder / "start.log").open("wb") as log:
            child = console_process.popen(args, cwd=root, stdout=log, stderr=subprocess.STDOUT,
                                          env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"),
                                          purpose="testlauf_language_restart")
            try:
                result = folder / "sprache-geprueft.json"
                deadline = monotonic() + 90
                while not result.is_file() and child.poll() in (0, None) and monotonic() < deadline:
                    wait_ms(50)
                if not result.is_file():
                    raise AssertionError(f"Der Sprachneustart endete vor dem Prüfbericht ({child.returncode}).")
                runner.extra.update(json.loads(result.read_text(encoding="utf-8")))
            finally:
                if child.poll() is None:
                    child.terminate()
                    child.wait(timeout=5)
        if runner.extra.get("fehler") or not runner.extra.get("wiederhergestellt"):
            raise AssertionError(runner.extra.get("fehler") or "Der Neustart hat den Zustand nicht wiederhergestellt.")


def snapshot(window):
    rect = window.geometry()
    active = window.search_state.active
    return dict(geometrie=[rect.x(), rect.y(), rect.width(), rect.height()],
                entwurf=window.search_input.text(), suche=active.query.text if active else None,
                treffer=window.model.rowCount())


def write_report(folder, name, result):
    path = folder / name
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def wait_for_results(window):
    deadline = monotonic() + 15
    while monotonic() < deadline:
        if window.model.rowCount() and not window.search_flow_part.search_running():
            return
        wait_ms(25)
    raise AssertionError("Die synthetische Suche lieferte keine fertigen Treffer.")


def run_restart_probe(window, preference, resumed):
    """Instrumentation for --demo with a dedicated test settings file."""
    from .ui.dialogs import SettingsDialog

    folder = window.settings_store.path.parent

    def run():
        try:
            if resumed:
                wait_for_results(window)
                before = json.loads((folder / "sprache-vorher.json").read_text(encoding="utf-8"))
                after = snapshot(window)
                matches = (before == after and window.config.ui_language == preference
                           and QApplication.instance()._sds_language == i18n.resolve_language(preference))
                write_report(folder, "sprache-geprueft.json", dict(
                    vorher=before, nachher=after, wiederhergestellt=matches,
                    sprache=window.config.ui_language, geladen=QApplication.instance()._sds_language))
                window.close()
                return
            screen = window.screen().availableGeometry()
            window.resize(min(1024, screen.width() - 40), min(720, screen.height() - 40))
            window.move(screen.x() + 32, screen.y() + 32)
            window.search_input.setText("Rechnung")
            QTest.mouseClick(window.search_button, Qt.MouseButton.LeftButton)
            wait_for_results(window)
            window.search_input.setText("Neuer Entwurf")
            wait_ms(0)
            write_report(folder, "sprache-vorher.json", snapshot(window))
            window.started_language_preference = "de" if preference != "de" else "en"
            window.language_restart_probe = preference
            window.settingsFlow.cached_dialog = SettingsDialog(window.config, window, defer_build=True,
                                                                 language_preview=True)
            dialog = window.prepare_settings("general")
            dialog.finished.connect(lambda result: window.finish_settings(dialog, result))
            dialog.show()
            wait_ms(0)
            dialog.ui_language.setCurrentIndex(dialog.ui_language.findData(preference))
            QTest.mouseClick(dialog.restart_language_button, Qt.MouseButton.LeftButton)
            if not window.closing:
                raise AssertionError("Jetzt neu starten hat den Prozess nicht beendet.")
        except Exception as error:
            write_report(folder, "sprache-geprueft.json", {"fehler": str(error)})
            window.close()

    QTimer.singleShot(0, window, run)
