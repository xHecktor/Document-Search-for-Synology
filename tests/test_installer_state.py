"""Settings, grouped saved searches and historical runs must survive updates."""

from pathlib import Path
import tempfile
import unittest
from scripts.installer_state_fixture import create,verify


class InstallerStateTests(unittest.TestCase):
    def test_fixture_is_readable_and_preserved_by_current_readers(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)/"synthetic user data"
            create(root)
            verify(root)
            verify(root)

    def test_update_checks_detect_changed_or_removed_user_data(self):
        for name in ("settings.json","saved-searches.json","api-diagnostics.sqlite"):
            with self.subTest(file=name), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)/"fixture"
                create(root)
                (root/name).write_bytes(b"changed by a broken update")
                with self.assertRaisesRegex(ValueError,"changed synthetic user data"):
                    verify(root)

    def test_existing_data_is_never_overwritten_by_fixture_creation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/"existing").write_text("preserve", encoding='utf-8')
            with self.assertRaises(ValueError):create(root)
            self.assertEqual((root/"existing").read_text(encoding='utf-8'),"preserve")
