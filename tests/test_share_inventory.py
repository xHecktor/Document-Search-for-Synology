import threading
import unittest
from dataclasses import replace
from document_search.drive.inventory import ShareInventory
from document_search.config.settings import Config
from document_search.errors import ConfigurationError


class Service:
    config = Config(dsm_url="https://nas.example.invalid", username="synthetic")
    entries = ({"path": "/home", "source": "FileStation"},)
    failed = False

    def locations(self, event):
        if self.failed:
            raise ConfigurationError("synthetic offline")
        return self.entries

    def indexed_folders(self, event):
        return ({"path": "/volume1/private", "source": "physical"},)

    def folders(self, path, event, offset=0):
        return dict(folders=(), next_offset=None)


class ShareInventoryTests(unittest.TestCase):
    def test_first_scan_lists_real_home_children_without_inventing_shared_area(self):
        service = Service()
        calls = []
        def folders(path, event, offset=0):
            calls.append(path)
            return dict(folders=tuple(dict(path="/home/" + name) for name in ("Drive", "Photos")), next_offset=None)
        service.folders = folders
        inventory = ShareInventory()
        result = inventory.refresh(service, threading.Event(), local_discover=lambda: ())
        self.assertEqual(calls, ["/home"])
        self.assertEqual([item["path"] for item in result.shares], ["/home", "/home/Drive", "/home/Photos"])
        self.assertFalse(any("windows_root" in item for item in result.shares))

    def test_home_permission_failure_keeps_root_shares_and_explains_partial_scan(self):
        service = Service()
        def denied(*args, **kwargs):
            raise ConfigurationError("synthetic denied")
        service.folders = denied
        result = ShareInventory().refresh(service, threading.Event(), local_discover=lambda: ())
        self.assertFalse(result.failed)
        self.assertEqual(result.shares[0]["path"], "/home")
        self.assertIn("nicht gelesen", result.note)

    def test_partial_home_scan_does_not_claim_previous_children_disappeared(self):
        service = Service()
        inventory = ShareInventory()
        service.folders = lambda *args: dict(folders=(dict(path="/home/Later"),), next_offset=None)
        inventory.refresh(service, threading.Event(), local_discover=lambda: ())
        service.folders = lambda *args: dict(folders=(), next_offset=200)
        snapshot = inventory.refresh(service, threading.Event(), local_discover=lambda: ())
        later = next(row for row in snapshot.shares if row["path"] == "/home/Later")
        self.assertEqual(later["status"], "Sichtbarkeit nicht geprüft")

    def test_ttl_offline_and_disappearance_preserve_inventory_without_pairing(self):
        now = [0]
        inventory = ShareInventory(clock=lambda: now[0])
        service = Service()
        read = lambda: ()
        first = inventory.refresh(service, threading.Event(), local_discover=read)
        self.assertEqual(first.shares[0]["status"], "Neu erkannt")
        self.assertFalse(inventory.due(service.config))
        self.assertNotIn("windows_root", first.shares[0])
        service.failed = True
        failed = inventory.refresh(service, threading.Event(), local_discover=read)
        self.assertTrue(failed.failed)
        self.assertEqual(failed.shares[0]["status"], "NAS-Abfrage fehlgeschlagen")
        service.failed = False
        service.entries = ()
        missing = inventory.refresh(service, threading.Event(), local_discover=read)
        self.assertEqual(missing.shares[0]["status"], "Freigabe nicht mehr sichtbar")
        now[0] = 301
        self.assertTrue(inventory.due(service.config))
        service.config = replace(service.config, username="another-account")
        self.assertTrue(inventory.due(service.config))
        clean = inventory.refresh(service, threading.Event(), local_discover=read)
        self.assertEqual(clean.shares, ())
        self.assertEqual(clean.physical[0]["path"], "/volume1/private")
