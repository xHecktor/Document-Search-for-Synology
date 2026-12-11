"""Offline tests; no Synology connection and no third-party packages required."""
import json
from pathlib import Path
import tempfile
import unittest

from render_plans import ROOT, SLOT, prepare, inside_git
from pruefe_berichte import SINGLE, MULTIPLE, assess, summarize


class PublicPlansTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.values = json.loads((ROOT / "werte.beispiel.json").read_text(encoding="utf-8"))

    def test_all_templates_resolve_without_private_data(self):
        plans = prepare(self.values)
        self.assertEqual(len(plans), 17)
        for name, data in plans.items():
            self.assertEqual(data["version"], 1, name)
            self.assertEqual(data["bei_fehler"], "weiter", name)
            self.assertTrue(data["schritte"], name)
            self.assertFalse(SLOT.search(json.dumps(data, ensure_ascii=False)), name)

    def test_drive_unsupported_filters_are_expected_partial(self):
        plans = prepare(self.values)
        for prefix in ("a04", "a05", "a06", "a07", "a08"):
            found = [p for name, p in plans.items() if name.startswith(prefix)][0]
            waits = [s for s in found["schritte"] if s["aktion"] == "warten_bis"]
            self.assertTrue(waits)
            self.assertTrue(all(s["zustand"] == "unvollstaendig" and s["grund_enthaelt"] for s in waits))

    def test_external_actions_disabled_unless_explicit(self):
        regular = prepare(self.values)["e-extern-sichtbelege.json"]["schritte"]
        enabled = prepare(self.values, external_actions=True)["e-extern-sichtbelege.json"]["schritte"]
        self.assertFalse(any(s.get("ausfuehren") for s in regular))
        self.assertFalse(any(s["aktion"] == "bildschirmfoto" for s in regular))
        self.assertEqual(sum(bool(s.get("ausfuehren")) for s in enabled), 2)

    def test_c_mass_search_tests_views_without_waiting_for_entire_index(self):
        steps = prepare(self.values)["c-ansicht-cache.json"]["schritte"]
        searches = [index for index, step in enumerate(steps) if step["aktion"] == "suchen"]
        self.assertEqual(len(searches), 3)
        mass = steps[searches[0] + 1:searches[1]]
        self.assertFalse(any(step["aktion"] == "warten_bis"
                             and step.get("zustand") == "fertig" for step in mass))
        self.assertGreaterEqual(sum(step["aktion"] == "ansicht" for step in mass), 4)
        self.assertGreaterEqual(sum(step["aktion"] == "scrollen" for step in mass), 4)
        self.assertTrue(any(step["aktion"] == "warten_bis"
                            and step.get("treffer_mindestens", 0) >= 100 for step in mass))
        # The bounded follow-up searches must still reach idle after
        # cancellation of the mass prefetch.
        for first, end in ((searches[1], searches[2]), (searches[2], len(steps))):
            self.assertTrue(any(step["aktion"] == "warten_bis"
                                and step.get("zustand") == "fertig"
                                for step in steps[first + 1:end]))

    def test_private_phase2_selection_overrides_both_drive_plans(self):
        values = self.values
        selection = {"version": 1, "schritte": [
            {"aktion": "kennzeichnung",
             "namen": [values["LABEL_A"], values["LABEL_B"]], "verknuepfung": "oder"},
            {"aktion": "markiere_mehrere", "treffer": [
                {"name": "synthetic-a.txt", "quelle": "drive", "ordner_enthaelt": "Folder-A"},
                {"name": "synthetic-b.pdf", "quelle": "drive", "ordner_enthaelt": "Folder-B"},
            ]},
        ]}
        plans = prepare(values, drive_selection_plan=selection)
        for name in ("b04-laufwerk-papierkorb-mehrfach.json",
                     "g02-drive-mehrfach-download.json"):
            choices = [step for step in plans[name]["schritte"]
                       if step["aktion"] == "markiere_mehrere"]
            self.assertEqual(len(choices), 1)
            self.assertEqual(choices[0]["treffer"], selection["schritte"][1]["treffer"])
        # No original private names or full NAS responses are part of the templates.
        original = prepare(values)["g02-drive-mehrfach-download.json"]
        self.assertEqual(original["schritte"][-3]["aktion"], "markiere_mehrere")
        self.assertNotEqual(original["schritte"][-3]["treffer"],
                            plans["g02-drive-mehrfach-download.json"]["schritte"][-3]["treffer"])

    def test_invalid_or_stale_private_phase2_selection_fails_closed(self):
        values = self.values
        refs = [
            {"name": "synthetic-a.txt", "quelle": "drive", "ordner_enthaelt": "Folder-A"},
            {"name": "synthetic-b.pdf", "quelle": "drive", "ordner_enthaelt": "Folder-B"},
        ]
        base = {"version": 1, "schritte": [
            {"aktion": "kennzeichnung",
             "namen": [values["LABEL_A"], values["LABEL_B"]], "verknuepfung": "oder"},
            {"aktion": "markiere_mehrere", "treffer": refs},
        ]}
        import copy
        variants = []
        changed = copy.deepcopy(base)
        changed["schritte"][0]["namen"] = ["other-label", values["LABEL_B"]]
        variants.append(changed)
        changed = copy.deepcopy(base)
        changed["schritte"][1]["treffer"][1] = dict(refs[0])
        variants.append(changed)
        changed = copy.deepcopy(base)
        changed["schritte"].append({"aktion": "aktion", "name": "herunterladen"})
        variants.append(changed)
        changed = copy.deepcopy(base)
        changed["schritte"].append({"aktion": "herunterladen"})
        variants.append(changed)
        for invalid in variants:
            with self.assertRaises(ValueError):
                prepare(values, drive_selection_plan=invalid)

    def test_private_photo_target_is_unambiguous_by_folder_hint(self):
        plans = prepare(self.values)
        for name in ("b01-universal-foto.json", "d-ablage-neustart.json", "e-extern-sichtbelege.json"):
            selections = [s for s in plans[name]["schritte"]
                          if s["aktion"] == "markiere_treffer" and s.get("quelle") == "universal"]
            self.assertTrue(selections)
            self.assertTrue(all(s["ordner_enthaelt"] == self.values["PHOTO_FOLDER_HINT"] for s in selections))

    def test_missing_or_incomplete_private_values_fail_closed(self):
        with self.assertRaises(ValueError):
            prepare({})
        with self.assertRaises(ValueError):
            prepare({**self.values, "PHOTO_FOLDER_HINT": "__ORDNERTEIL_ERGAENZEN__"})

    def test_no_hardcoded_users_in_templates(self):
        for path in (ROOT / "vorlagen").glob("*.json"):
            text = path.read_text(encoding="utf-8")
            for marker in ("C:\\Users\\", "\\\\volume", "192.168.", "@gmail.", "@outlook."):
                self.assertNotIn(marker, text, path.name)

    def test_destination_git_checkout_detection(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            (base / ".git").mkdir()
            self.assertTrue(inside_git(base / "abnahme"))

    def test_new_download_plans_only_read_nas_and_write_local_copies(self):
        plans = prepare(self.values)
        for identifier, count in ((SINGLE, 2), (MULTIPLE, 1)):
            steps = plans[identifier + ".json"]["schritte"]
            self.assertEqual(sum(s.get("name") == "herunterladen" for s in steps), count)
            self.assertFalse(any(s.get("ausfuehren") for s in steps))
            self.assertFalse(any(s["aktion"] in ("bildschirmfoto", "screenshot") for s in steps))

    def test_download_digest_verification_and_privacy(self):
        checksum = "0" * 64
        def entry(name):
            return {"name": name, "groesse": 123, "sha256": checksum}
        def step(*items):
            return {"aktion": "aktion", "parameter": {"name": "herunterladen"},
                    "messwerte": {"heruntergeladen": list(items)}}
        self.assertTrue(assess(SINGLE, {"bestanden": True,
                                       "schritte": [step(entry("Original.pdf")), step(entry("Original (2).pdf"))]})["bestanden"])
        self.assertFalse(assess(SINGLE, {"bestanden": True,
                                        "schritte": [step(entry("Original.pdf")), step(entry("Original.pdf"))]})["bestanden"])
        self.assertTrue(assess(MULTIPLE, {"bestanden": True,
                                         "schritte": [step(entry("A.pdf"), entry("B.txt"))]})["bestanden"])

    def test_summary_never_exposes_private_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan = root / SINGLE
            plan.mkdir()
            (plan / "bericht.json").write_text(json.dumps({"bestanden": False,
                "schritte": [{"aktion": "aktion", "parameter": {"name": "herunterladen"},
                    "messwerte": {"heruntergeladen": [{"name": "SEHR_PRIVATER_NAME.pdf"}]}}]}), encoding="utf-8")
            summary = summarize(root)
            self.assertNotIn("SEHR_PRIVATER_NAME", json.dumps(summary))
            self.assertEqual(summary["fehlgeschlagen"], 2)
            private_folder = root / "geheime-ordnerkennung"
            private_folder.mkdir()
            (private_folder / "bericht.json").write_text('{"bestanden": true}', encoding="utf-8")
            self.assertNotIn("geheime-ordnerkennung", json.dumps(summarize(root)))


if __name__ == "__main__":
    unittest.main()
