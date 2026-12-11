"""CI uses the installed engine's model path, including Chocolatey shims."""

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch, MagicMock

from scripts import install_ocr_language as installer


class OcrLanguageInstallTests(unittest.TestCase):
    def test_shim_uses_engine_reported_directory_and_exports_it_for_next_step(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            models = root / "actual installation" / "language models"
            models.mkdir(parents=True)
            shim = root / "chocolatey" / "bin" / "tesseract.exe"
            env_file, path_file = root / "env", root / "paths"
            data = b"verified-model-fixture"
            response = MagicMock()
            response.__enter__.return_value.read.return_value = data
            with (patch.dict(os.environ, GITHUB_ENV=str(env_file), GITHUB_PATH=str(path_file)),
                  patch.object(installer.shutil, "which", return_value=str(shim)),
                  patch.object(installer.subprocess, "run", return_value=SimpleNamespace(stdout=f'List of available languages in "{models}" (1):\neng\n', stderr="")) as run,
                  patch.object(installer.urllib.request, "urlopen", return_value=response),
                  patch.object(installer, "SHA256", hashlib.sha256(data).hexdigest())):
                self.assertEqual(installer.main(), 0)
            self.assertEqual(run.call_args.args[0], [str(shim), "--list-langs"])
            self.assertEqual((models / "deu.traineddata").read_bytes(), data)
            self.assertIn("TESSDATA_PREFIX=" + str(models), env_file.read_text(encoding='utf-8'))
            self.assertIn(str(shim.parent), path_file.read_text(encoding='utf-8'))
            self.assertFalse((shim.parent / "tessdata").exists())

    def test_missing_model_directory_never_downloads_or_creates_a_guessed_folder(self):
        with (patch.object(installer.shutil, "which", return_value="tesseract"),
              patch.object(installer.subprocess, "run", return_value=SimpleNamespace(stdout="no model directory", stderr="")),
              patch.object(installer.urllib.request, "urlopen") as download):
            with self.assertRaisesRegex(ValueError, "model directory"):
                installer.main()
            download.assert_not_called()

    def test_invalid_checksum_preserves_existing_model_and_does_not_export(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = root / "deu.traineddata"
            model.write_bytes(b"keep")
            response = MagicMock()
            response.__enter__.return_value.read.return_value = b"invalid download"
            with (patch.dict(os.environ, GITHUB_ENV=str(root / "env"), GITHUB_PATH=str(root / "paths")),
                  patch.object(installer, "locate_model_directory", return_value=("tesseract", root)),
                  patch.object(installer.urllib.request, "urlopen", return_value=response)):
                with self.assertRaisesRegex(ValueError, "checksum"):
                    installer.main()
            self.assertEqual(model.read_bytes(), b"keep")
            self.assertFalse((root / "env").exists())
            self.assertFalse((root / "paths").exists())


if __name__ == "__main__":
    unittest.main()
