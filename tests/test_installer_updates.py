import hashlib
import io
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
from unittest.mock import patch, Mock
from document_search import installer_updates as updates
from document_search.errors import SearchError
from tests.fakes import MemoryStore


class InstallerUpdateTests(unittest.TestCase):
    def test_optional_private_token_uses_only_credential_manager(self):
        store = MemoryStore()
        value = "ghp_" + "SYNTHETIC_TEST_" * 3
        updates.save_token(value, store)
        self.assertEqual(updates.token(store), value)
        self.assertNotIn("password", updates.TOKEN_KEY)
        updates.save_token("", store)
        self.assertEqual(updates.token(store), "")
        with self.assertRaises(SearchError):
            updates.save_token("bad token", store)

    def test_asset_redirect_never_forwards_bearer_credentials(self):
        endpoint = updates.BASE + "/releases/assets/1"
        storage = "https://release-assets.githubusercontent.com/synthetic"
        opener = Mock()
        opener.open.side_effect = [
            urllib.error.HTTPError(endpoint, 302, "", {"Location": storage}, None),
            io.BytesIO(b"MZtest"),
        ]
        with patch(
            "document_search.installer_updates.urllib.request.build_opener",
            return_value=opener,
        ):
            with updates._open(
                endpoint, access="synthetic-token", binary=True
            ) as response:
                self.assertEqual(response.read(), b"MZtest")
        self.assertEqual(
            opener.open.call_args_list[0].args[0].get_header("Authorization"),
            "Bearer synthetic-token",
        )
        self.assertIsNone(
            opener.open.call_args_list[1].args[0].get_header("Authorization")
        )
        with self.assertRaises(SearchError):
            updates._open("https://evil.example.invalid/installer", access="never-send")

    def test_download_requires_matching_release_checksum(self):
        payload = b"MZsynthetic installer"
        version = str(int(updates.__version__.split(".")[0]) + 1) + ".0.0"
        filename = f"Synology-Document-Search-{version}-Windows-x64.exe"
        checksum = hashlib.sha256(payload).hexdigest()
        release = {
            "assets": [
                {"name": filename, "url": updates.BASE + "/releases/assets/1"},
                {"name": "SHA256SUMS", "url": updates.BASE + "/releases/assets/2"},
            ]
        }

        def open_asset(url, **kwargs):
            return io.BytesIO(
                (checksum + "  " + filename + "\n").encode()
                if url.endswith("/2")
                else payload
            )

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(updates, "latest", return_value=(version, release)),
            patch.object(updates, "_open", side_effect=open_asset),
        ):
            target = updates.download(threading.Event(), folder)
            self.assertEqual(target.read_bytes(), payload)
        checksum = "0" * 64
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(updates, "latest", return_value=(version, release)),
            patch.object(updates, "_open", side_effect=open_asset),
        ):
            with self.assertRaises(SearchError):
                updates.download(threading.Event(), folder)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_cancelled_update_does_not_contact_github(self):
        event = threading.Event()
        event.set()
        with patch.object(updates, "latest") as request:
            with self.assertRaises(SearchError):
                updates.download(event, ".")
            request.assert_not_called()
