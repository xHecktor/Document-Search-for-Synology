"""Privacy guard for the public repository (scripts/privacy_check.py)."""
import base64
import importlib.util
import os
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
# Samples are assembled at run time so that no private-looking value stands in this file.
SEP = "\\"
PRIVATE_SAMPLE = ("IP = '" + "10.20." + "30.40'\nPATH = r'C:" + SEP + "Users" + SEP + "someone" + SEP + "x'\n"
                  "HOST = 'nas." + "local'\n" + "pass" + "word = '" + "hunter" + "22'\n")
spec = importlib.util.spec_from_file_location("privacy_check", ROOT / "scripts" / "privacy_check.py")
privacy_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(privacy_check)


def png_with_text():
    def chunk(kind, data):
        return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")
    header = chunk(b"IHDR", (1).to_bytes(4, "big") * 2 + bytes([8, 0, 0, 0, 0]))
    return b"\x89PNG\r\n\x1a\n" + header + chunk(b"tEXt", b"Author\0someone") + chunk(b"IEND", b"")


class PrivacyCheckTests(unittest.TestCase):
    def run_check(self, files, env=None, add=False):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, env or {}, clear=False):
            root = Path(folder)
            for name, content in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
            found = privacy_check.check(root, add_words=add)
            vocabulary = (root / "tests/testwoerter.txt").read_text(encoding="utf-8") \
                if (root / "tests/testwoerter.txt").exists() else ""
            return sorted(found), vocabulary

    def test_reserved_example_values_pass(self):
        found, _ = self.run_check({"document_search/a.py": (
            "URL = 'https://nas.example:5001'\nIP = '192.0.2.10'\nPATH = r'C:" + SEP + "Users" + SEP + "example" + SEP
            + "x'\nMAIL = 'erika@example.com'\nUNC = r'" + SEP * 2 + "nas.example" + SEP + "home'\n"
            "password = 'example-password'\n")})
        self.assertEqual(found, [])

    def test_private_values_are_reported_without_value(self):
        found, _ = self.run_check({"document_search/a.py": PRIVATE_SAMPLE})
        self.assertEqual([(p, n, k) for p, n, k in found],
                         [("document_search/a.py", 1, "ipv4"), ("document_search/a.py", 2, "user_folder"),
                          ("document_search/a.py", 3, "home_network"), ("document_search/a.py", 4, "password")])

    def test_version_numbers_are_not_addresses(self):
        found, _ = self.run_check({"document_search/a.py": "V = '25.2.0.3'\nURL = 'https://" + "8.8." + "4.4/x'\n"})
        self.assertEqual(found, [("document_search/a.py", 2, "ipv4")])

    def test_home_network_in_python_code_only_counts_in_strings(self):
        found, _ = self.run_check({"document_search/a.py": "value = row." + "local\n"})
        self.assertEqual(found, [])

    def test_private_terms_from_environment_are_never_printed(self):
        found, _ = self.run_check({"docs/a.md": "Ein Satz mit Geheimort darin.\nGeheimortung zählt nicht.\n"},
                                  env={"SDS_PRIVATE_BEGRIFFE": "geheimort;anderes"})
        self.assertEqual(found, [("docs/a.md", 1, "private_term")])

    def test_private_terms_as_base64_line(self):
        encoded = "base64:" + base64.b64encode("# Liste\ngeheimort\nanderes\n".encode("utf-8")).decode("ascii")
        found, _ = self.run_check({"docs/a.md": "Ein Satz mit Geheimort darin.\n"}, env={"SDS_PRIVATE_BEGRIFFE": encoded})
        self.assertEqual(found, [("docs/a.md", 1, "private_term")])

    def test_metadata_in_images_and_documents(self):
        found, _ = self.run_check({"docs/bilder/a.png": png_with_text(),
                                   "tests/fixtures/a.pdf": b"%PDF-1.4\n<< /Author (Someone) >>\n\0"})
        self.assertEqual(found, [("docs/bilder/a.png", 0, "metadata"), ("tests/fixtures/a.pdf", 0, "metadata")])

    def test_new_words_in_test_data_need_a_list(self):
        files = {"tests/test_a.py": "def test_x():\n    search('Rechnung Zwirbelquast')\n",
                 "tests/erfunden.txt": "zwirbelquast\n"}
        found, _ = self.run_check(files)
        self.assertEqual(found, [("tests/test_a.py", 2, "new_word rechnung")])
        found, vocabulary = self.run_check({**files, "tests/testwoerter.txt": "search\n"}, add=True)
        self.assertEqual(found, [])
        self.assertEqual(vocabulary.split(), ["rechnung", "search"])

    def test_program_text_outside_test_data_is_not_vocabulary(self):
        found, _ = self.run_check({"document_search/ui/a.py": "label = 'Ganz neues Wort'\n"})
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
