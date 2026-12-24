"""Offline smoke used by Windows packaging; synthetic files only, no NAS login."""

import io
import json
import sys
from pathlib import Path
import tempfile
import threading
import time
from . import __version__
from .config.settings import Config, SettingsStore
from .ui.main_window import MainWindow
from .ui.demo import DemoService
from .preview.reader import Preview, image_preview
from .pdf_audit.engine import isolated_analysis

SAMPLE_WORD = "synthetic"


def portable_pdf():
    content = b"BT /F1 18 Tf 72 720 Td (Urlaub Mueller) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Length "
        + str(len(content)).encode()
        + b" >>\nstream\n"
        + content
        + b"\nendstream",
    ]
    result = b"%PDF-1.4\n"
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(result))
        result += str(index).encode() + b" 0 obj\n" + obj + b"\nendobj\n"
    xref = len(result)
    result += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(
        f"{n:010d} 00000 n \n".encode() for n in offsets
    )
    return (
        result
        + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n"
        + str(xref).encode()
        + b"\n%%EOF\n"
    )


def run(app, report, *, credential_target=None, credential_mode=None):
    from PySide6.QtCore import Qt, QBuffer, QByteArray, QIODevice, QPointF
    from PySide6.QtGui import QImage, QColor
    from PySide6.QtPdf import QPdfDocument
    from pypdf import PdfReader, PdfWriter

    results = {"version": __version__, "passed": False, "nas_access": False}
    window = None
    try:
        if credential_target:
            import re
            from .auth.credentials import WindowsCredentialStore

            if not re.fullmatch(
                r"SynologyDocumentSearch/InstallerTest/[a-f0-9]{32}", credential_target
            ):
                raise ValueError("Invalid synthetic credential target")
            store = WindowsCredentialStore()
            value = "Synthetic installer test only"
            if credential_mode == "write":
                store.write(credential_target, value)
            elif credential_mode == "read":
                assert store.read(credential_target) == value
            elif credential_mode == "delete":
                store.delete(credential_target)
            else:
                raise ValueError("Invalid test mode")
            results["credential_manager"] = True
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = Config(page_size=10)
            demo = DemoService(config)
            window = MainWindow(
                config,
                SettingsStore(root / "settings.json"),
                service=demo,
                demo=True,
            )
            window.show()
            from .search.nas_query import NasQuery
            from .search.criteria_migration import unified
            from .search.criteria import FIELDS
            from .ui.nas_query_dialog import NasQueryDialog
            from .ui.dialogs import SettingsDialog
            from .ui.settings_pages import PAGE_KEYS, page_title
            from .api_diagnostics.native import (
                application_parameters,
                import_native,
                compare_native,
            )

            query = unified(
                NasQuery(text=SAMPLE_WORD, extensions="pdf", date_from="2025-01-01")
            )
            editor = NasQueryDialog(query, window)
            assert editor.rows()[0].field.count() == len(FIELDS)
            assert editor.query() == query
            editor.close()
            settings = SettingsDialog(config, window)
            assert settings.tabs.count() == len(PAGE_KEYS)
            storage_index = PAGE_KEYS.index("storage")
            settings.tabs.set_page("storage")
            assert settings.tabs.currentIndex() == storage_index
            assert settings.tabs.tabText(storage_index) == page_title("storage")
            settings.close()
            reference_path = root / "synthetic-native-reference.json"
            reference_path.write_text(
                json.dumps({"parameters": application_parameters(query)}),
                encoding="utf-8",
            )
            comparison = compare_native(
                import_native(reference_path), application_parameters(query)
            )
            assert (
                next(
                    row
                    for row in comparison["parameters"]
                    if row["parameter"] == "criteria_list"
                )["state"]
                == "Gleich"
            )
            results["unified_editor_settings_native_comparison"] = True
            from types import SimpleNamespace
            from .api.client import DsmClient, Session, SEARCH_API, INDICATE_API
            from .api_diagnostics.runner import DiagnosticRunner
            from .api_diagnostics.filter_validation import TEST_MATRIX

            class SyntheticFilterTransport:
                def post(self, values):
                    if values["api"] == "SYNO.API.Info":
                        return {
                            "success": True,
                            "data": {
                                api: {
                                    "path": "entry.cgi",
                                    "minVersion": 1,
                                    "maxVersion": 1,
                                    "requestFormat": "JSON",
                                }
                                for api in (SEARCH_API, INDICATE_API)
                            },
                        }
                    assert values["api"] in (SEARCH_API, INDICATE_API)
                    clauses = json.loads(values["criteria_list"])
                    found = all(
                        c["field"] == "SYNOMDIsDir" or c["value"] == "pdf"
                        for c in clauses
                    )
                    if values["api"] == INDICATE_API:
                        return dict(
                            success=True,
                            data=dict(
                                file=int(found),
                                document=int(found),
                                image=0,
                                audio=0,
                                video=0,
                            ),
                        )
                    total = int(found)
                    found = found and json.loads(values["from"]) == 0
                    row = {
                        "SYNOMDFSName": "document.pdf",
                        "SYNOMDSharePath": "/synthetic/document.pdf",
                        "SYNOMDIsDir": "n",
                        "SYNOMDExtension": "pdf",
                    }
                    return {
                        "success": True,
                        "data": {"hits": [row] if found else [], "total": total},
                    }

            synthetic_service = SimpleNamespace(
                config=Config(
                    dsm_url="https://nas.example.invalid", username="synthetic"
                ),
                vault=lambda: SimpleNamespace(
                    session=lambda: Session("synthetic", time.time() + 60),
                    device=lambda: None,
                ),
                client=lambda session: DsmClient(
                    SyntheticFilterTransport(), session=session
                ),
            )
            validation = DiagnosticRunner(
                synthetic_service, threading.Event(), request_budget=100, seconds=600
            ).validate_filters(fields=("SYNOMDExtension",))
            assert validation["filter_validation"]["summary"]["Bestätigt"] == len(
                TEST_MATRIX["SYNOMDExtension"]
            )
            assert len(validation["filter_validation"]["rows"]) == sum(
                map(len, TEST_MATRIX.values())
            )
            results["automated_filter_validation"] = True
            from .search.criteria import encode
            from .ui.criteria_dialog import CriteriaDialog

            original_condition = dict(
                field="SYNOMDAperture", operator="synology", value="f/2.8", end=""
            )
            original_dialog = CriteriaDialog((original_condition,), window)
            assert encode(original_dialog.values()[0]) == dict(
                field="SYNOMDAperture", value="[f/2.8 TO f/2.8]"
            )
            original_dialog.close()
            results["original_synology_filters"] = True
            from .api_diagnostics.reference_package import (
                ReferencePackage,
                ReferenceValidator,
            )

            matrix = root / "synthetic-matrix.json"
            matrix.write_text(
                json.dumps(
                    [
                        dict(
                            datei="document.pdf",
                            bytes=0,
                            sha256="a" * 64,
                            erwartete_metadaten="",
                        )
                    ]
                ),
                encoding="utf-8",
            )
            reference = ReferenceValidator(
                DiagnosticRunner(
                    synthetic_service,
                    threading.Event(),
                    request_budget=100,
                    seconds=600,
                ),
                ReferencePackage.load(matrix, "/synthetic"),
                privacy_key=b"x" * 32,
                fields=("SYNOMDExtension",),
            ).run()
            assert reference["reference_package"]["identified_files"] == 1, "Synthetic reference must be identified across a stable-total page sequence"
            assert reference["filter_validation"]["summary"]["Bestätigt"] == 2, "Both synthetic reference operators require paired evidence"
            results["reference_package_validation"] = True
            results["native_indicate_counts"] = True
            from .search_benchmark import benchmark

            timing = benchmark(
                synthetic_service, [{"keyword": "synthetic", "extensions": "pdf"}]
            )
            assert timing["passed"] and len(timing["runs"]) == 2
            assert timing["comparisons"][0]["identical_returned_identities"]
            results["console_search_benchmark"] = True

            keyword = "rechnung"
            expected_hits = demo.search(keyword, config.default_mode, 0, threading.Event()).page.total
            window.search_input.setText(keyword)
            window.start_search()
            deadline = time.monotonic() + 30
            while (
                window.jobs or window.prefetch_pending
            ) and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.005)
            cached_hits = window.model.rowCount()
            assert not window.jobs and cached_hits == expected_hits
            window.set_preview_position("right")
            assert window.right_splitter.orientation() == Qt.Orientation.Horizontal
            window.set_preview_position("bottom")
            assert window.right_splitter.orientation() == Qt.Orientation.Vertical
            window.detach_preview()
            assert window.right_splitter.indexOf(window.preview) == -1
            window.dock_preview()
            assert window.right_splitter.indexOf(window.preview) >= 0
            assert window.right_splitter.indexOf(window.results_container) >= 0
            # On a small offscreen desktop the dock can keep its minimum
            # height, leaving space for controls but no PDF viewport.
            window.resize(1100, 800)
            window.right_splitter.setSizes([400] * window.right_splitter.count())
            window.preview.set_information_mode('tabs', save=False)
            app.processEvents()
            window.preview.terms = ["Urlaub"]
            window.preview.show_preview(
                Preview("pdf", portable_pdf()), "Synthetic A4 PDF"
            )
            deadline = time.monotonic() + 10
            while (
                window.preview.search_model.count() < 1 and time.monotonic() < deadline
            ):
                app.processEvents()
                time.sleep(0.005)
            assert (
                window.preview.document.status() == QPdfDocument.Status.Ready
                and window.preview.search_model.count() == 1
            )
            viewer = window.preview.pdf
            assert not viewer.viewport().rect().isEmpty(), 'PDF viewport has no area after docking'
            viewer.setZoomFactor(2.0)
            viewer.set_tool("text")
            selection = window.preview.document.getSelectionAtIndex(0, 0, 6)
            rectangle = selection.boundingRectangle()
            viewer.select_between(
                (0, QPointF(rectangle.left() - 2, rectangle.center().y())),
                (0, QPointF(rectangle.right() + 2, rectangle.center().y())),
            )
            viewer.copy_selection()
            assert "Urlaub" in app.clipboard().text()
            assert window.preview.zoom_percent.value() == 200
            viewer.set_tool("hand")
            viewer.viewport().update()
            deadline = time.monotonic() + 10
            while not viewer.cache and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.005)
            assert viewer.cache and any(not image.isNull() for image in viewer.cache.values()), 'PDF viewer did not render a page'
            assert viewer.cache_bytes <= viewer.CACHE_BYTES
            results["pdf_native_render_selection_zoom"] = True
            image = QImage(30, 20, QImage.Format.Format_RGB32)
            image.fill(QColor("red"))
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            image.save(buffer, "PNG")
            preview = image_preview(bytes(buffer.data()), threading.Event())
            window.preview.show_preview(preview, "Synthetic image")
            assert not preview.content.isNull()
            writer = PdfWriter()
            writer.add_page(PdfReader(io.BytesIO(portable_pdf())).pages[0])
            writer.add_blank_page(width=595, height=842)
            path = root / "mixed.pdf"
            with path.open("wb") as output:
                writer.write(output)
            checked = isolated_analysis(path, threading.Event())
            assert (
                checked.status == "partial"
                and checked.pages == 2
                and tuple(checked.no_text) == (2,)
            ), checked.reason
            from .ocr.discovery import probe
            from .config.settings import Config as SettingsConfig

            missing = probe(
                SettingsConfig(ocr_executable=str(root / "not-installed-ocr.exe"))
            )
            assert missing.status == "ocr_missing"
            information_index = window.preview.tabs.indexOf(window.preview.details)
            assert information_index >= 0
            assert window.preview.tabs.tabText(information_index) in ("Information", "Informationen")
            from .ocr.engine import run_process
            from .errors import ConfigurationError

            try:
                run_process(
                    [str(root / "not-installed-ocr.exe")],
                    root,
                    str(root / "not-installed-tesseract.exe"),
                    threading.Event(),
                    20,
                )
            except ConfigurationError as error:
                assert "code -1" in str(error).casefold(), str(error)
            else:
                raise AssertionError("Missing external OCR must fail safely")
            results.update(ocr_optional=True, ocr_worker=True)
            results.update(
                passed=True,
                cached_hits=cached_hits,
                pdf_pages=2,
                pdf_status=checked.status,
                image_preview=True,
                layouts=True,
            )
    except Exception as error:
        results["failure_type"] = type(error).__name__
        results["reason"] = (str(error) or f'Selbsttest, Zeile {error.__traceback__.tb_lineno}')[:300]
    finally:
        if window:
            for task in window.jobs.values():
                task.cancelled.set()
            deadline = time.monotonic() + 10
            while window.jobs and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.005)
            window.close()
            app.processEvents()
        Path(report).parent.mkdir(parents=True, exist_ok=True)
        Path(report).write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0 if results["passed"] else 1
