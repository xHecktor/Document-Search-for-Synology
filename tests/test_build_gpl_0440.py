"""Teil W7: Der Windows-Build enthält keine Qt-Module, die nur unter GPL 3 stehen."""

from pathlib import Path
import runpy
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class GplOnlyQtModulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = runpy.run_path(str(ROOT / "scripts/build_windows.py"), run_name="builder")

    def test_gpl_only_modules_are_recognised_in_bundle_paths(self):
        gpl_only = self.build["gpl_only"]
        for name in (
            r"PySide6\Qt6Quick3D.dll",
            r"PySide6\Qt6Quick3DRuntimeRender.dll",
            r"PySide6\Qt6Graphs.dll",
            r"PySide6\Qt6QuickTimeline.dll",
            r"PySide6\Qt6ShaderTools.dll",
            r"PySide6\Qt6SpatialAudio.dll",
            r"PySide6\Qt6Charts.dll",
            r"PySide6\Qt6VirtualKeyboard.dll",
            r"PySide6\qml\QtQuick\VirtualKeyboard\qtvkbplugin.dll",
            r"PySide6\qml\QtQuick\VirtualKeyboard\qmldir",
            r"PySide6\qml\QtQuick\Timeline\qtquicktimelineplugin.dll",
            r"PySide6\qml\QtCharts\qtchartsqml2plugin.dll",
            r"PySide6\qml\QtDataVisualization\datavisualizationqmlplugin.dll",
            r"PySide6\qml\QtGraphs\graphsplugin.dll",
            r"PySide6\qml\QtQuick3D\Helpers\qmldir",
            r"PySide6\qml\Qt3D\Core\quick3dcoreplugin.dll",
            r"PySide6\plugins\qmltooling\qmldbg_quick3dprofiler.dll",
        ):
            self.assertTrue(gpl_only(name), name)

    def test_modules_of_the_photo_map_and_the_app_stay(self):
        gpl_only = self.build["gpl_only"]
        for name in (
            r"PySide6\Qt6Core.dll",
            r"PySide6\Qt6Gui.dll",
            r"PySide6\Qt6Widgets.dll",
            r"PySide6\Qt6Svg.dll",
            r"PySide6\Qt6Pdf.dll",
            r"PySide6\Qt6Network.dll",
            r"PySide6\Qt6OpenGL.dll",
            r"PySide6\Qt6Qml.dll",
            r"PySide6\Qt6QmlMeta.dll",
            r"PySide6\Qt6QmlModels.dll",
            r"PySide6\Qt6QmlWorkerScript.dll",
            r"PySide6\Qt6Quick.dll",
            r"PySide6\Qt6WebView.dll",
            r"PySide6\Qt6WebViewQuick.dll",
            r"PySide6\qml\QtQuick\qtquick2plugin.dll",
            r"PySide6\qml\QtQuick\qmldir",
            r"PySide6\qml\QtWebView\qtwebviewquickplugin.dll",
            r"PySide6\plugins\webview\qtwebview_webview2.dll",
            r"vendor\hunspell\win64\libhunspell-1.7-0.dll",
            r"licenses\hunspell\hunspell-COPYING",
            r"document_search\ui\resources\photo_map\map.qml",
        ):
            self.assertFalse(self.build["gpl_only"](name), name)

    def test_the_map_qml_imports_only_modules_that_stay(self):
        imports = [
            line.split()[1]
            for line in (ROOT / "document_search/ui/resources/photo_map/map.qml").read_text(encoding="utf-8").splitlines()
            if line.startswith("import ")
        ]
        self.assertEqual(imports, ["QtQuick", "QtWebView"])

    def test_check_after_the_build_lists_remaining_files(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            for name in ("_internal/PySide6/Qt6Quick.dll", "_internal/PySide6/qml/QtQuick3D/qmldir"):
                path = base / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"x")
            self.assertEqual(self.build["gpl_only_files"](base), ["_internal/PySide6/qml/QtQuick3D/qmldir"])

    def test_webview2_plugin_of_the_photo_map_is_required_in_the_bundle(self):
        required = self.build["REQUIRED_BUNDLE_FILES"]
        self.assertIn("_internal/PySide6/plugins/webview/qtwebview_webview2.dll", required)
        self.assertFalse(any(self.build["gpl_only"](name) for name in required))
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            self.assertEqual(self.build["missing_bundle_files"](base), list(required))
            for name in required:
                (base / name).parent.mkdir(parents=True, exist_ok=True)
                (base / name).write_bytes(b"x")
            self.assertEqual(self.build["missing_bundle_files"](base), [])
        source = (ROOT / "scripts/build_windows.py").read_text(encoding="utf-8")
        self.assertIn("hunspell_binaries() + webview2_binaries()", source)
        self.assertIn('"PySide6/plugins/webview"', source)
        self.assertIn("os.environ['QT_WEBVIEW_PLUGIN'] = 'webview2'",
                      (ROOT / "document_search/ui/photo_map_web.py").read_text(encoding="utf-8"))

    def test_spec_filters_binaries_and_datas(self):
        source = (ROOT / "scripts/build_windows.py").read_text(encoding="utf-8")
        self.assertIn("gpl_only={GPL_ONLY_MARKERS!r}", source)
        self.assertIn("a.binaries=[entry for entry in a.binaries if not any(", source)
        self.assertIn("a.datas=[entry for entry in a.datas if not any(", source)
        self.assertIn("gpl_only_files(ROOT / \"dist/SynologyDocumentSearch\")", source)

    def test_only_english_and_german_qt_translations_are_kept(self):
        keep = self.build["keep_qt_translation"]
        self.assertTrue(keep(r"PySide6\translations\qtbase_en.qm"))
        self.assertTrue(keep("PySide6/Qt/translations/qtbase_de.qm"))
        self.assertFalse(keep("PySide6/translations/qtbase_fr.qm"))
        self.assertFalse(keep("PySide6/translations/qtbase_pt_BR.qm"))
        self.assertTrue(keep("translations/de.qm"))
        self.assertTrue(keep("translations/en.qm"))


if __name__ == "__main__":
    unittest.main()
