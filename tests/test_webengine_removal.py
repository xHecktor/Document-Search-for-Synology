"""Qt WebEngine is no longer part of the application; updates remove old files."""

from pathlib import Path
import re
import runpy
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class WebEngineRemovalTests(unittest.TestCase):
    def test_build_moves_webengine_out_and_lists_it_for_deletion_on_update(self):
        build = runpy.run_path(str(ROOT / "scripts/build_windows.py"), run_name="builder")
        with tempfile.TemporaryDirectory() as folder:
            dist = Path(folder)
            base = dist / "SynologyDocumentSearch/_internal/PySide6"
            for name, size in (
                ("Qt6Core.dll", 10),
                ("Qt6WebEngineCore.dll", 300),
                ("QtWebEngineProcess.exe", 20),
                ("resources/qtwebengine_resources.pak", 40),
                ("resources/icudtl.dat", 30),
                ("translations/qtwebengine_locales/de.pak", 5),
                ("translations/qtbase_de.qm", 5),
                ("translations/qtwebengine_ca.qm", 8),
                ("qml/QtQuick/ordinary.dll", 7),
                ("qml/QtWebEngine/qtwebenginequickplugin.dll", 12),
                ("qml/QtWebEngine/ControlsDelegates/ToolTip.qml", 4),
            ):
                path = base / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"x" * size)
            remaining, moved = build["split_webengine"](dist)
            self.assertEqual((remaining, moved), (22, 419))
            self.assertTrue((base / "Qt6Core.dll").exists())
            self.assertTrue((base / "qml/QtQuick/ordinary.dll").exists())
            self.assertFalse((base / "Qt6WebEngineCore.dll").exists())
            extra = dist / "SynologyDocumentSearch-webengine"
            cleanup = build["webengine_cleanup"](extra)
            deleted = re.findall(r'Name: "\{app\}\\([^"]+)"', cleanup)
            self.assertEqual(
                set(deleted),
                {"\\".join(p.relative_to(extra).parts) for p in extra.rglob("*") if p.is_file()},
            )
            self.assertNotIn("Components", cleanup)
            self.assertNotIn("ordinary.dll", cleanup)

    def test_build_excludes_webengine_and_installer_has_no_optional_component(self):
        text = (ROOT / "scripts/build_windows.py").read_text(encoding="utf-8")
        hidden = re.search(r"hiddenimports=\[([^\]]*)\]", text).group(1)
        self.assertNotIn("WebEngine", hidden)
        self.assertNotIn("browser_audit", hidden)
        self.assertIn("'PySide6.QtWebEngineCore'", re.search(r"excludes=\[([^\]]*)\]", text).group(1))
        installer = (ROOT / "packaging/installer.iss").read_text(encoding="utf-8-sig")
        self.assertNotIn("[Components]", installer)
        self.assertNotIn("devtools", installer)
        self.assertNotIn("SynologyDocumentSearch-webengine", installer)
        section = installer[installer.index("[InstallDelete]"):installer.index("[Icons]")]
        self.assertNotIn("Components:", section)
        for pattern in ("*WebEngine*", "qtwebengine_locales", "qtwebengine_*.qm", "icudtl.dat", "v8_context_snapshot*"):
            self.assertIn(pattern, section)

    def test_application_code_no_longer_imports_webengine_or_developer_window(self):
        for path in (ROOT / "document_search").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("QtWebEngine", text, path)
            self.assertNotIn("developer_center", text, path)
        self.assertNotIn("QtWebEngine", (ROOT / "main.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
