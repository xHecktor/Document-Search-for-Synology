from dataclasses import replace
import tempfile
from pathlib import Path
import unittest
from document_search.search.expansion import SearchExpansionPlanner
from document_search.search.nas_query import NasQuery
from document_search.search.suggestions import spelling, SearchHistory


class ExpansionTests(unittest.TestCase):
    def test_original_first_and_fixed_names_all_variants_preserved_bounded(self):
        planner = SearchExpansionPlanner()
        query = NasQuery(text='"Erika" Impfung', expand=True)
        variants = planner.plan(query)
        self.assertEqual(variants[0].query, query)
        self.assertLessEqual(len(variants), 8)
        self.assertTrue(all("Erika" in item.query.text for item in variants))
        self.assertTrue(any("Impfnachweis" in item.query.text for item in variants))
        self.assertTrue(all(item.limit == 1000 for item in variants[1:]))
        self.assertEqual(len(planner.plan(replace(query, expand=False))), 1)
        self.assertEqual(
            len(planner.plan(replace(query, exact_terms=("Impfung",)))), 1
        )
        self.assertEqual(len(planner.plan(replace(query, text='"Erika Impfungen"'))), 1)
        self.assertEqual(
            len(
                planner.plan(
                    replace(query, text="Erika AND Impfungen", syntax="boolean")
                )
            ),
            1,
        )

    def test_custom_groups_and_no_cartesian_explosion(self):
        groups = (tuple("Begriff" + str(i) for i in range(20)),)
        variants = SearchExpansionPlanner(groups).plan(
            NasQuery(text='"Erika" Begriff0', expand=True)
        )
        self.assertEqual(len(variants), 8)
        self.assertTrue(all("Erika" in item.query.text for item in variants))

    def test_spelling_is_explicit_offline_and_names_not_replaced(self):
        self.assertIn(
            ("Erika Impfungen", "Rechtschreibung"), spelling("Erika Impfugen")
        )
        self.assertEqual(spelling("Erika Musterfrau"), [])
        self.assertEqual(spelling("Impfpass"), [])
        self.assertEqual(spelling("abc"), [])

    def test_history_limit_disable_and_clear(self):
        with tempfile.TemporaryDirectory() as directory:
            history = SearchHistory(Path(directory) / "history.json",limit=20)
            for i in range(25):
                history.add("Büro " + str(i))
            self.assertEqual(len(history.load()), 20)
            history.enabled = False
            history.add("not written")
            self.assertEqual(history.load(), [])
            history.enabled = True
            self.assertNotIn("not written", history.load())
            history.clear()
            self.assertFalse(history.path.exists())

    def test_expansion_near_query_limit_keeps_valid_original(self):
        query = NasQuery(text="X" * 1014 + " Impfung", expand=True)
        variants = SearchExpansionPlanner().plan(query)
        self.assertEqual(variants[0].query, query)
        self.assertTrue(all(len(item.query.text) <= 1024 for item in variants))
