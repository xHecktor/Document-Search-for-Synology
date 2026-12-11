import json
import unittest

from document_search.config.settings import Config
from document_search.errors import ConfigurationError


class ConfigTests(unittest.TestCase):
    def test_settings_round_trip_is_non_secret(self):
        config = Config.from_settings(
            {
                "dsm_url": "https://NAS.example.invalid:5001/",
                "username": "tester",
                "local_mappings": json.dumps(
                    [{"share_prefix": "/home/Drive", "windows_root": r"C:\Drive"}]
                ),
                "page_size": "10",
                "two_factor": True,
                "password": "ignored-example-secret",
                "directories_first": True,
                "preload_results": False,
                "cache_limit": 1000,
            }
        )
        self.assertEqual(config, Config.from_settings(config.to_settings()))
        self.assertEqual(config.page_size, 10)
        # Abnahme L, Punkt 8: „Nachladen“ aus wird zu Ladeschritt 1.000, cache_limit entfällt.
        self.assertEqual(config.load_step, 1000)
        self.assertNotIn("cache_limit", config.to_settings())
        self.assertNotIn("preload_results", config.to_settings())
        self.assertNotIn("ignored-example-secret", json.dumps(config.to_settings()))
        self.assertNotIn("password", config.to_settings())

    def test_unconfigured_application_cannot_connect(self):
        with self.assertRaises(ConfigurationError):
            Config.from_settings({}).require_connection()

    def test_invalid_settings_fail_closed(self):
        for settings in (
            {"local_mappings": "{"},
            {"smb_mappings": "{}"},
            {"local_mappings": '[{"share_prefix":"/home"}]'},
            {"page_size": "101"},
            {"page_size": True},
            {"two_factor": "no"},
            {"default_mode": "invalid"},
            {"timeout_seconds": 0},
            {"directories_first": "no"},
            {"preload_results": 1},
            {"load_step": -1},
            {"load_step": True},
            {"result_memory_mb": 0},
            {
                "local_mappings": json.dumps(
                    [
                        {
                            "share_prefix": "/home",
                            "windows_root": r"\\nas.example.invalid\home",
                        }
                    ]
                )
            },
        ):
            with self.subTest(settings=settings), self.assertRaises(ConfigurationError):
                Config.from_settings(settings)

    def test_v040_settings_backup_and_new_preferences_round_trip(self):
        from pathlib import Path
        import tempfile
        from document_search.config.settings import SettingsStore

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            raw = json.dumps(
                {
                    "dsm_url": "https://nas.example.invalid",
                    "username": "synthetic",
                    "page_size": 20,
                }
            ).encode()
            path.write_bytes(raw)
            store = SettingsStore(path)
            config = store.load()
            self.assertEqual(path.with_name(path.name + ".v040.bak").read_bytes(), raw)
            values = dict(
                config.to_settings(),
                history_enabled=False,
                spelling_enabled=False,
                expand_default=True,
                synonym_groups=[["Beleg", "Belege"]],
                preview_default="right",
                default_zoom="page",
                result_view="snippets",
                ocr_languages="deu+eng",
                ocr_executable="synthetic-tool",
            )
            changed = Config.from_settings(values)
            store.save(changed)
            self.assertEqual(store.load(), changed)
            self.assertEqual(path.with_name(path.name + ".v040.bak").read_bytes(), raw)
