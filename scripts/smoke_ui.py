"""Offline Qt functional smoke: search, cache, capture demo, and exit."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from document_search.config.settings import Config, SettingsStore
from document_search.ui.demo import DemoService
from document_search.ui.main_window import MainWindow


def main():
    app = QApplication.instance() or QApplication([])
    from document_search.ui.theme import apply_application_style

    apply_application_style(app)
    config = Config(page_size=10)
    with TemporaryDirectory() as directory:
        window = MainWindow(config, SettingsStore(Path(directory) / "settings.json"),
                            service=DemoService(config), demo=True)
        def wait():
            deadline = time.monotonic() + 5
            while (window.jobs or window.prefetch_pending) and time.monotonic() < deadline:
                app.processEvents()
                QTest.qWait(5)
            if window.jobs or window.prefetch_pending:
                raise RuntimeError("Qt smoke timed out")
        window.show()
        window.search_input.setText("rechnung")
        QTest.mouseClick(window.search_button, Qt.MouseButton.LeftButton)
        wait()
        assert window.model.rowCount() == 32
        assert window.last_results.page.total == 32
        assert window.end_state == "observed"
        assert "End of results observed" in window.total.text()
        assert window.native_counts is None  # DemoService has no Indicate endpoint.
        assert "unknown" in window.total.text()
        assert "32 file(s)" in window.total.text()
        assert "0 folder(s)" in window.total.text()
        assert "Technical Search.total: 32" in window.result_status.extra
        window.table.verticalScrollBar().setValue(window.table.verticalScrollBar().maximum())
        assert not window.jobs
        window.table.scrollToTop()
        # Explicitly open the preview: small work areas now start with it hidden.
        window.preview_button.setChecked(True)
        window.table.setCurrentIndex(window.proxy.index(0, 0))
        window.preview_timer.stop()
        window.start_preview()
        wait()
        assert "SIMULIERTE DOKUMENTVORSCHAU" in window.preview.text.toPlainText()
        app.processEvents()
        screenshot = ROOT / "dist/prototype-demo.png"
        screenshot.parent.mkdir(exist_ok=True)
        assert window.grab().save(str(screenshot))
        window.close()
        app.processEvents()
        # Teil W6: Das Schließen läuft im Hintergrund weiter; bis es fertig ist, hält der
        # Schließ-Wächter logs/close-haenger.txt offen. Unter Windows lässt sich der Testordner
        # erst danach löschen.
        coordinator = getattr(window, "_close_coordinator", None)
        deadline = time.monotonic() + 20
        while coordinator is not None and coordinator.trace_file is not None and time.monotonic() < deadline:
            app.processEvents()
            QTest.qWait(20)
        if coordinator is None or coordinator.trace_file is not None:
            raise RuntimeError("Qt smoke: Schließen nicht abgeschlossen")
        assert not window.isVisible()
        print("Qt smoke passed: 32 cached simulated hits, split layout, simulated preview, scrolling, clean shutdown.")
        print("Demo screenshot:", screenshot)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
