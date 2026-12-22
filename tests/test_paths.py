import unittest
from types import SimpleNamespace
from unittest.mock import patch

from document_search.errors import ConfigurationError
from document_search.drive.paths import Availability, PathMapping, PathResolver
from document_search.drive.metadata import metadata_realpath, CLOUD_TAG


class PathTests(unittest.TestCase):
    def setUp(self):
        self.local = PathMapping("/home/Drive", r"C:\Users\example\SynologyDrive")
        self.smb = PathMapping("/home", "Z:\\")

    def test_existing_local_file_is_preferred(self):
        calls = []
        resolver = PathResolver([self.local], [self.smb], smb_fallback=True,
                                exists=lambda p: calls.append(p) or True)
        result = resolver.resolve("/home/Drive/Büro & 50%+ #.pdf")
        self.assertTrue(result.is_local)
        self.assertEqual(result.path, r"C:\Users\example\SynologyDrive\Büro & 50%+ #.pdf")
        self.assertEqual(len(calls), 1)

    def test_missing_local_file_falls_back_to_mapped_drive(self):
        resolver = PathResolver([self.local], [self.smb], smb_fallback=True, exists=lambda p: False)
        result = resolver.resolve("/home/Drive/Rechnung.pdf")
        self.assertFalse(result.is_local)
        self.assertEqual(result.path, r"Z:\Drive\Rechnung.pdf")

    def test_each_explicit_smb_mapping_is_available_without_global_switch(self):
        resolver = PathResolver([self.local], [self.smb], exists=lambda p: False)
        self.assertEqual(resolver.resolve("/home/Drive/Rechnung.pdf").path,r"Z:\Drive\Rechnung.pdf")
        self.assertIsNone(resolver.resolve("/other/Rechnung.pdf"))

    def test_unc_fallback_does_not_probe_network(self):
        resolver = PathResolver([], [PathMapping("/team", r"\\nas.example.invalid\team")],
                                smb_fallback=True, exists=lambda p: self.fail("SMB probe"))
        self.assertEqual(resolver.resolve("/team/A.pdf").path, r"\\nas.example.invalid\team\A.pdf")

    def test_longest_matching_prefix_is_preferred(self):
        mappings = [PathMapping("/home", "C:\\Broad"), self.local]
        resolver = PathResolver(mappings, exists=lambda p: True)
        self.assertEqual(resolver.resolve("/home/Drive/A.pdf").path, r"C:\Users\example\SynologyDrive\A.pdf")
        self.assertIsNone(resolver.resolve("/home-other/A.pdf"))

    def test_literal_percent_encoding_is_preserved(self):
        resolver = PathResolver([self.local], exists=lambda p: True)
        self.assertTrue(resolver.resolve("/home/Drive/a%20b.pdf").path.endswith("a%20b.pdf"))

    def test_untrusted_paths_cannot_escape_root_or_create_device_paths(self):
        resolver = PathResolver([self.local], exists=lambda p: True)
        for path in ("/home/Drive/../A", "/home/Drive/a:stream", "/home/Drive/CON.txt",
                     "/home/Drive/A\\B", "/home/Drive/./A", "/home/Drive/a\x00b", "C:/A"):
            with self.subTest(path=path), self.assertRaises(ConfigurationError):
                resolver.resolve(path)
        for root in ("relative", "C:A", r"\\?\C:\Drive", r"\\.\pipe\A", "C:\\A\\..\\B"):
            with self.subTest(root=root), self.assertRaises(ConfigurationError):
                PathMapping("/home", root)

    def test_open_uses_argument_not_shell_and_rechecks_existence(self):
        opened = []
        resolver = PathResolver([self.local], [self.smb], smb_fallback=True, exists=lambda p: p.startswith("Z:"))
        resolver.open("/home/Drive/a & b.pdf", startfile=opened.append)
        self.assertEqual(opened, [r"Z:\Drive\a & b.pdf"])
        resolver.open("/home/Drive/a.pdf", containing_folder=True, startfile=opened.append)
        self.assertEqual(opened[-1], r"Z:\Drive")

    def test_junction_outside_configured_root_is_rejected(self):
        def canonicalize(path):
            return path.replace(r"C:\Users\example\SynologyDrive\Junction", r"C:\Outside")
        resolver = PathResolver([self.local], exists=lambda p: True, canonicalize=canonicalize)
        self.assertIsNone(resolver.resolve("/home/Drive/Junction/A.pdf"))

    def test_containing_folder_cannot_escape_mapping_root(self):
        resolver = PathResolver([self.local], exists=lambda p: True)
        with self.assertRaises(ConfigurationError):
            resolver.open("/home/Drive", containing_folder=True, startfile=lambda p: self.fail("Root escape"))

    def test_missing_smb_file_is_not_opened(self):
        resolver = PathResolver([], [self.smb], smb_fallback=True, exists=lambda p: False)
        with self.assertRaises(ConfigurationError):
            resolver.open("/home/A.pdf", startfile=lambda p: self.fail("Missing SMB file"))

    def test_unavailable_diagnostics_distinguish_mapping_from_path_without_private_names(self):
        from document_search import diagnostics
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            log = diagnostics.configure(directory)
            try:
                for mappings, state in (([], "missing_local_mapping"), ([self.local], "mapped_path_unavailable")):
                    resolver = PathResolver(mappings, exists=lambda p: False)
                    with self.assertRaises(ConfigurationError) as caught:
                        resolver.validated("/home/Drive/private-document.pdf")
                    self.assertIn("Storage locations", str(caught.exception))
                    for handler in diagnostics.LOGGER.handlers:
                        handler.flush()
                    self.assertIn(state, log.read_text(encoding="utf-8"))
                self.assertNotIn("private-document", log.read_text(encoding="utf-8"))
                self.assertNotIn(self.local.windows_root, log.read_text(encoding="utf-8"))
            finally:
                diagnostics.configure(directory, False)

    def test_each_online_attribute_preserves_path_for_explicit_shell_open(self):
        for attributes in (0x1000, 0x40000, 0x400000, 0x441000):
            with self.subTest(attributes=attributes), patch("builtins.open") as read:
                resolver = PathResolver([self.local], stat=lambda p: SimpleNamespace(st_file_attributes=attributes),
                                        canonicalize=lambda p: p)
                result = resolver.resolve("/home/Drive/Online.pdf")
                self.assertEqual(result.availability, Availability.ONLINE)
                self.assertFalse(result.content_available)
                opened = []
                resolver.open("/home/Drive/Online.pdf", startfile=opened.append)
                self.assertEqual(opened, [result.path])
                resolver.open("/home/Drive/Online.pdf", containing_folder=True, startfile=opened.append)
                self.assertEqual(opened[-1], self.local.windows_root)
                read.assert_not_called()

    def test_availability_is_rechecked_and_missing_file_is_never_opened(self):
        state = SimpleNamespace(st_file_attributes=0x400000)
        resolver = PathResolver([self.local], stat=lambda p: state, canonicalize=lambda p: p)
        self.assertEqual(resolver.resolve("/home/Drive/A.pdf").availability, Availability.ONLINE)
        state.st_file_attributes = 0
        self.assertEqual(resolver.validated("/home/Drive/A.pdf")[0].availability, Availability.LOCAL)
        resolver.stat = lambda p: (_ for _ in ()).throw(FileNotFoundError())
        with self.assertRaises(ConfigurationError):
            resolver.open("/home/Drive/A.pdf", startfile=lambda p: self.fail("Missing file opened"))

    def test_online_junction_escape_and_shell_errors_are_safe(self):
        resolver = PathResolver([self.local], stat=lambda p: SimpleNamespace(st_file_attributes=0x1000),
                                canonicalize=lambda p: p.replace("Junction", r"..\..\Outside"))
        with self.assertRaises(ConfigurationError):
            resolver.open("/home/Drive/Junction/A.pdf", startfile=lambda p: self.fail("Escape opened"))
        resolver.canonicalize = lambda p: p
        with self.assertRaises(ConfigurationError) as caught:
            resolver.open("/home/Drive/A.pdf", startfile=lambda p: (_ for _ in ()).throw(OSError("private path")))
        self.assertNotIn("private path", str(caught.exception))

    def test_metadata_canonicalization_follows_links_but_not_cloud_files(self):
        # Python readlink returns Win32 extended paths, not NT object paths.
        links = {r"C:\Drive\Link": r"\\?\C:\Outside"}

        def info(path):
            return SimpleNamespace(st_reparse_tag=0xA0000003 if path in links else CLOUD_TAG,
                                   st_file_attributes=0x400 | 0x400000)

        with patch("builtins.open") as read:
            self.assertEqual(metadata_realpath(r"C:\Drive\Online.pdf", lstat=info,
                                               readlink=lambda p: self.fail("Cloud readlink")), r"C:\Drive\Online.pdf")
            self.assertEqual(metadata_realpath(r"C:\Drive\Link\A.pdf", lstat=info,
                                               readlink=links.__getitem__), r"C:\Outside\A.pdf")
            read.assert_not_called()
        with self.assertRaises(ValueError):
            metadata_realpath(r"C:\Drive\A", lstat=lambda p: SimpleNamespace(st_reparse_tag=0x800000FF))
