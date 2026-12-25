"""Synthetic additions to the filter test package (filter test 1.2.0)."""

import json
from pathlib import Path
import runpy
import struct
import tempfile
import unittest
import zipfile

from document_search.api_diagnostics.reference_package import ReferencePackage

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/test_package/build_filter_testpackage.py"


def exif_tags(data):
    """Tiny reader for the generated little-endian TIFF block."""
    start = data.index(b"Exif\0\0") + 6
    tiff = data[start:]

    def ifd(offset):
        count = struct.unpack_from("<H", tiff, offset)[0]
        tags = {}
        for i in range(count):
            tag, kind, n, value = struct.unpack_from("<HHII", tiff, offset + 2 + 12 * i)
            raw = tiff[offset + 2 + 12 * i + 8 : offset + 2 + 12 * i + 12]
            if kind == 2:
                text = raw if n <= 4 else tiff[value : value + n]
                tags[tag] = text.rstrip(b"\0").decode()
            elif kind == 3:
                tags[tag] = struct.unpack_from("<H", raw)[0]
            elif kind in (5, 10):
                tags[tag] = struct.unpack_from("<II" if kind == 5 else "<ii", tiff, value)
            else:
                tags[tag] = value
        return tags

    first = ifd(struct.unpack_from("<I", tiff, 4)[0])
    return first, ifd(first[0x8769])


class FilterTestPackageTests(unittest.TestCase):
    def build(self, rows=()):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "TESTMATRIX.json").write_text(json.dumps(list(rows)), encoding="utf-8")
        for row in rows:
            (root / row["datei"]).write_bytes(b"x")
        module = runpy.run_path(str(SCRIPT), run_name="generator")
        return root, module["build"](root)

    def test_files_matrix_and_distinct_dates(self):
        existing = dict(
            datei="a.pdf", gruppe="PDF", zweck="x",
            erwartete_metadaten="Title=A", dateisystem_mtime="2024-05-09 10:30:00",
            bytes=1, sha256="0" * 64,
        )
        root, (added, total, restored) = self.build([existing])
        self.assertEqual((added, total), (7, 8))
        rows = json.loads((root / "TESTMATRIX.json").read_text(encoding="utf-8"))
        new = [r for r in rows if r["datei"].startswith("08_erweiterung/")]
        self.assertEqual(len({r["dateisystem_mtime"][:10] for r in new}), 7)
        package = ReferencePackage.load(root / "TESTMATRIX.json", "/home/Drive/Paket")
        self.assertEqual(len(package.rows), 8)
        self.assertTrue((root / "TESTMATRIX.vor-1.2.0.json").exists())
        for row in new:
            self.assertNotIn("_", row["erwartete_metadaten"].split("=")[1].split(";")[0])
        again = runpy.run_path(str(SCRIPT), run_name="generator")["build"](root)
        self.assertEqual(again[1], 8)

    def test_wrong_folder_is_refused(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        build = runpy.run_path(str(SCRIPT), run_name="generator")["build"]
        with self.assertRaises(SystemExit) as error:
            build(root)  # no TESTMATRIX.json, e.g. the subfolder 02_text
        self.assertIn("main folder of the test package", str(error.exception))
        self.assertFalse((root / "08_erweiterung").exists())
        (root / "TESTMATRIX.json").write_text(json.dumps([
            dict(datei="01_dokumente/fehlt.pdf", erwartete_metadaten="", bytes=1, sha256="0" * 64)
        ]), encoding="utf-8")
        with self.assertRaises(SystemExit):
            build(root)
        self.assertFalse((root / "08_erweiterung").exists())

    def test_empty_folder_starts_a_new_package_only_when_asked(self):
        from document_search.api_diagnostics.testpackage import build

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name) / "Neu"
        added, total, restored = build(root, create=True)
        self.assertEqual((added, total), (7, 7))
        self.assertFalse((root / "TESTMATRIX.vor-1.2.0.json").exists())
        package = ReferencePackage.load(root / "TESTMATRIX.json", "/home/Drive/Paket")
        self.assertEqual(len(package.rows), 7)
        other = Path(folder.name) / "Fremd"
        other.mkdir()
        (other / "privat.txt").write_text("x", encoding="utf-8")
        with self.assertRaises(SystemExit):
            build(other, create=True)
        self.assertFalse((other / "08_erweiterung").exists())

    def test_spyder_copy_matches_the_application_module(self):
        module = ROOT / "document_search/api_diagnostics/testpackage.py"
        self.assertEqual(SCRIPT.read_text(encoding="utf-8"), module.read_text(encoding="utf-8"))

    def test_jpeg_carries_standard_exif_and_matching_jfif_density(self):
        root, _ = self.build()
        data = (root / "08_erweiterung/foto_iso1600_f11_300dpi.jpg").read_bytes()
        self.assertEqual(data[:2], b"\xff\xd8")
        self.assertEqual(struct.unpack(">HH", data[14:18]), (300, 300))
        ifd0, exif = exif_tags(data)
        self.assertEqual(ifd0[0x010F], "Synotest Kamera Beta")
        self.assertEqual(ifd0[0x011A], (300, 1))
        self.assertEqual(ifd0[0x4746], 5)
        self.assertEqual(exif[0x829D], (110, 10))
        self.assertEqual(exif[0x829A], (1, 1000))
        self.assertEqual(exif[0x8827], 1600)
        self.assertIn(b"<xmp:Rating>5</xmp:Rating>", data)

    def test_docx_and_mp3_metadata(self):
        root, _ = self.build()
        with zipfile.ZipFile(root / "08_erweiterung/dokument_autor_kappa.docx") as archive:
            self.assertIsNone(archive.testzip())
            core = archive.read("docProps/core.xml").decode()
        self.assertIn("<dc:creator>Synotest Autorin Kappa</dc:creator>", core)
        self.assertIn("<dc:description>", core)
        data = (root / "08_erweiterung/musik_sommer_3s.mp3").read_bytes()
        self.assertEqual(data[:3], b"ID3")
        for frame in (b"TIT2", b"TALB", b"TCON", b"TCOM", b"TYER", b"COMM"):
            self.assertIn(frame, data)
        size = sum(b << (7 * (3 - i)) for i, b in enumerate(data[6:10]))
        self.assertEqual(data[10 + size : 10 + size + 4], b"\xff\xfb\x90\x44")


if __name__ == "__main__":
    unittest.main()
