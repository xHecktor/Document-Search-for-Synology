"""Offline tests; no Synology connection and no third-party packages required."""
import json
from pathlib import Path
import tempfile
import unittest

from render_plans import ROOT, SLOT, prepare, inside_git
from check_reports import SINGLE, MULTIPLE, assess, summarize


class PublicPlansTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.values = json.loads((ROOT / "values.example.json").read_text(encoding="utf-8"))

    def test_all_templates_resolve_without_private_data(self):
        plans = prepare(self.values)
        self.assertEqual(len(plans), 17)
        for name, data in plans.items():
            self.assertEqual(data["version"], 1, name)
            self.assertEqual(data["on_error"], "continue", name)
            self.assertTrue(data["steps"], name)
            self.assertFalse(SLOT.search(json.dumps(data, ensure_ascii=False)), name)

    def test_drive_unsupported_filters_are_expected_partial(self):
        plans = prepare(self.values)
        for prefix in ("a04", "a05", "a06", "a07", "a08"):
            found = [p for name, p in plans.items() if name.startswith(prefix)][0]
            waits = [s for s in found["steps"] if s["action"] == "wait_until"]
            self.assertTrue(waits)
            self.assertTrue(all(s["state"] == "incomplete" and s["reason_contains"] for s in waits))

    def test_external_actions_disabled_unless_explicit(self):
        regular = prepare(self.values)["e-external-screenshots.json"]["steps"]
        enabled = prepare(self.values, external_actions=True)["e-external-screenshots.json"]["steps"]
        self.assertFalse(any(s.get("run") for s in regular))
        self.assertFalse(any(s["action"] == "desktop_screenshot" for s in regular))
        self.assertEqual(sum(bool(s.get("run")) for s in enabled), 2)

    def test_c_mass_search_tests_views_without_waiting_for_entire_index(self):
        steps = prepare(self.values)["c-view-cache.json"]["steps"]
        searches = [index for index, step in enumerate(steps) if step["action"] == "search"]
        self.assertEqual(len(searches), 3)
        mass = steps[searches[0] + 1:searches[1]]
        self.assertFalse(any(step["action"] == "wait_until"
                             and step.get("state") == "done" for step in mass))
        self.assertGreaterEqual(sum(step["action"] == "view" for step in mass), 4)
        self.assertGreaterEqual(sum(step["action"] == "scroll" for step in mass), 4)
        self.assertTrue(any(step["action"] == "wait_until"
                            and step.get("results_min", 0) >= 100 for step in mass))
        # The bounded follow-up searches must still reach idle after
        # cancellation of the mass prefetch.
        for first, end in ((searches[1], searches[2]), (searches[2], len(steps))):
            self.assertTrue(any(step["action"] == "wait_until"
                                and step.get("state") == "done"
                                for step in steps[first + 1:end]))

    def test_private_phase2_selection_overrides_both_drive_plans(self):
        values = self.values
        selection = {"version": 1, "steps": [
            {"action": "label",
             "names": [values["LABEL_A"], values["LABEL_B"]], "link": "or"},
            {"action": "mark_several", "results": [
                {"name": "synthetic-a.txt", "source": "drive", "folder_contains": "Folder-A"},
                {"name": "synthetic-b.pdf", "source": "drive", "folder_contains": "Folder-B"},
            ]},
        ]}
        plans = prepare(values, drive_selection_plan=selection)
        for name in ("b04-drive-recycle-bin-multiple.json",
                     "g02-drive-multiple-download.json"):
            choices = [step for step in plans[name]["steps"]
                       if step["action"] == "mark_several"]
            self.assertEqual(len(choices), 1)
            self.assertEqual(choices[0]["results"], selection["steps"][1]["results"])
        # No original private names or full NAS responses are part of the templates.
        original = prepare(values)["g02-drive-multiple-download.json"]
        self.assertEqual(original["steps"][-3]["action"], "mark_several")
        self.assertNotEqual(original["steps"][-3]["results"],
                            plans["g02-drive-multiple-download.json"]["steps"][-3]["results"])

    def test_invalid_or_stale_private_phase2_selection_fails_closed(self):
        values = self.values
        refs = [
            {"name": "synthetic-a.txt", "source": "drive", "folder_contains": "Folder-A"},
            {"name": "synthetic-b.pdf", "source": "drive", "folder_contains": "Folder-B"},
        ]
        base = {"version": 1, "steps": [
            {"action": "label",
             "names": [values["LABEL_A"], values["LABEL_B"]], "link": "or"},
            {"action": "mark_several", "results": refs},
        ]}
        import copy
        variants = []
        changed = copy.deepcopy(base)
        changed["steps"][0]["names"] = ["other-label", values["LABEL_B"]]
        variants.append(changed)
        changed = copy.deepcopy(base)
        changed["steps"][1]["results"][1] = dict(refs[0])
        variants.append(changed)
        changed = copy.deepcopy(base)
        changed["steps"].append({"action": "action", "name": "download"})
        variants.append(changed)
        changed = copy.deepcopy(base)
        changed["steps"].append({"action": "download"})
        variants.append(changed)
        for invalid in variants:
            with self.assertRaises(ValueError):
                prepare(values, drive_selection_plan=invalid)

    def test_private_photo_target_is_unambiguous_by_folder_hint(self):
        plans = prepare(self.values)
        for name in ("b01-universal-photo.json", "d-storage-restart.json", "e-external-screenshots.json"):
            selections = [s for s in plans[name]["steps"]
                          if s["action"] == "mark_results" and s.get("source") == "universal"]
            self.assertTrue(selections)
            self.assertTrue(all(s["folder_contains"] == self.values["PHOTO_FOLDER_HINT"] for s in selections))

    def test_missing_or_incomplete_private_values_fail_closed(self):
        with self.assertRaises(ValueError):
            prepare({})
        with self.assertRaises(ValueError):
            prepare({**self.values, "PHOTO_FOLDER_HINT": "__ADD_FOLDER_PART__"})

    def test_no_hardcoded_users_in_templates(self):
        for path in (ROOT / "templates").glob("*.json"):
            text = path.read_text(encoding="utf-8")
            for marker in ("C:\\Users\\", "\\\\volume", "192.168.", "@gmail.", "@outlook."):
                self.assertNotIn(marker, text, path.name)

    def test_destination_git_checkout_detection(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            (base / ".git").mkdir()
            self.assertTrue(inside_git(base / "acceptance"))

    def test_new_download_plans_only_read_nas_and_write_local_copies(self):
        plans = prepare(self.values)
        for identifier, count in ((SINGLE, 2), (MULTIPLE, 1)):
            steps = plans[identifier + ".json"]["steps"]
            self.assertEqual(sum(s.get("name") == "download" for s in steps), count)
            self.assertFalse(any(s.get("run") for s in steps))
            self.assertFalse(any(s["action"] in ("desktop_screenshot", "screenshot") for s in steps))

    def test_download_digest_verification_and_privacy(self):
        checksum = "0" * 64
        def entry(name):
            return {"name": name, "size": 123, "sha256": checksum}
        def step(*items):
            return {"action": "action", "parameter": {"name": "download"},
                    "values": {"downloaded": list(items)}}
        self.assertTrue(assess(SINGLE, {"passed": True,
                                       "steps": [step(entry("Original.pdf")), step(entry("Original (2).pdf"))]})["passed"])
        self.assertFalse(assess(SINGLE, {"passed": True,
                                        "steps": [step(entry("Original.pdf")), step(entry("Original.pdf"))]})["passed"])
        self.assertTrue(assess(MULTIPLE, {"passed": True,
                                         "steps": [step(entry("A.pdf"), entry("B.txt"))]})["passed"])

    def test_summary_never_exposes_private_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan = root / SINGLE
            plan.mkdir()
            (plan / "report.json").write_text(json.dumps({"passed": False,
                "steps": [{"action": "action", "parameter": {"name": "download"},
                    "values": {"downloaded": [{"name": "SEHR_PRIVATER_NAME.pdf"}]}}]}), encoding="utf-8")
            summary = summarize(root)
            self.assertNotIn("SEHR_PRIVATER_NAME", json.dumps(summary))
            self.assertEqual(summary["failed"], 2)
            private_folder = root / "geheime-ordnerkennung"
            private_folder.mkdir()
            (private_folder / "report.json").write_text('{"passed": true}', encoding="utf-8")
            self.assertNotIn("geheime-ordnerkennung", json.dumps(summarize(root)))


if __name__ == "__main__":
    unittest.main()
