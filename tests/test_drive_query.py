import unittest
from document_search.drive.api import DriveApi, DriveResult
from document_search.drive.query import translate, execute
from document_search.search.nas_query import NasQuery
from tests.test_drive_api import to_hit, item, api


def condition(field, operator, value, end=""):
    return dict(field=field, operator=operator, value=value, end=end)


class Engine(DriveApi):
    def __init__(self):
        super().__init__(None)
        self.calls = []
        self.complete = True
    def request(self, *args, **kwargs):
        pass
    def search_pages(self, values, **kwargs):
        self._consume_request()
        self.calls.append(values)
        if "Rechnung" in values["keyword"]:
            return DriveResult((to_hit(item(2)),), self.complete, "Grenze" if not self.complete else "")
        return DriveResult(tuple(to_hit(item(i)) for i in (1, 2, 3)))


class DriveQueryTests(unittest.TestCase):
    def run_query(self, query, engine=None, directory=None):
        translated = translate(query, directory)
        engine = engine or Engine()
        result = execute(engine, translated, dict(location="shared_with_me"))
        return engine.calls, result, translated

    def test_parenthesized_and_or_and_phrase_warning(self):
        calls, _, _ = self.run_query(NasQuery(text="Urlaub OR Reise AND Plan"))
        self.assertEqual(calls[0]["keyword"], "(Urlaub OR (Reise AND Plan))")
        calls, _, translation = self.run_query(NasQuery(text='"zwei Wörter"'))
        self.assertNotIn('"', calls[0]["keyword"])
        self.assertIn("AND", calls[0]["keyword"])
        self.assertIn("not exact", translation.warnings[0])

    def test_exclusion_uses_two_positive_queries_and_ids(self):
        for text in ("Urlaub -Rechnung", "Urlaub NOT Rechnung", "Urlaub !Rechnung"):
            calls, result, _ = self.run_query(NasQuery(text=text))
            self.assertEqual(len(calls), 2)
            self.assertEqual({h.doc_id for h in result.hits}, {"drive:1", "drive:3"})
            self.assertTrue(result.complete)
            self.assertFalse(any("NOT" in c["keyword"] or "!" in c["keyword"] for c in calls))
        engine = Engine()
        engine.complete = False
        _, result, _ = self.run_query(NasQuery(text="Urlaub -Rechnung"), engine)
        self.assertFalse(result.complete)
        self.assertTrue(result.reason)

    def test_standalone_not_uses_bounded_baseline(self):
        calls, result, _ = self.run_query(NasQuery(text="-Rechnung"))
        self.assertEqual(calls[0]["keyword"], "")
        self.assertEqual(len(result.hits), 2)

    def test_extensions_union_and_compound_filters_on_top_level(self):
        query = NasQuery(text="Urlaub", extensions="pdf,docx", min_kb=1024, date_from="2025-01-01")
        calls, result, translated = self.run_query(query)
        self.assertEqual(len(calls), 2)
        self.assertEqual({c["custom_file_type"] for c in calls}, {"pdf", "docx"})
        self.assertTrue(all(c["min_size"] == 1048576 and c["time"] == "modified_time" and isinstance(c["start_date"], int) for c in calls))
        self.assertEqual(len(result.hits), 3)
        self.assertTrue(translated.warnings)

    def test_unsupported_field_blocks_all_drive_and_owner_requires_directory(self):
        for row in (condition("SYNOMDTitle", "contains", "Titel"), condition("SYNOMDOwnerUserID", "synology", "123")):
            calls, result, _ = self.run_query(NasQuery(text="Urlaub", extra_criteria=(row,)))
            self.assertFalse(calls)
            self.assertFalse(result.complete)
            self.assertIn("results hidden", result.reason)
        calls, _, _ = self.run_query(NasQuery(text="Urlaub", extra_criteria=(condition("SYNOMDOwnerUserID", "synology", "123"),)), directory=dict(users=[dict(uid=123, name="Beispielnutzer")]))
        self.assertEqual(calls[0]["custom_owner"], dict(type="user", name="Beispielnutzer"))

    def test_kind_category_created_and_unsupported_date(self):
        for kind, expected in (("files", "file"), ("directories", "folder")):
            calls, _, _ = self.run_query(NasQuery(text="Urlaub", kind=kind))
            self.assertEqual(calls[0]["file_type"], expected)
        calls, _, _ = self.run_query(NasQuery(text="Urlaub", extra_criteria=(condition("SYNOMDExtension", "synology", "image"), condition("SYNOMDFSCreationDate", "range", "2025-01-01", "2025-12-31"))))
        self.assertEqual((calls[0]["file_type"], calls[0]["time"]), ("image", "created_time"))
        calls, _, translated = self.run_query(NasQuery(text="Urlaub", extra_criteria=(condition("SYNOMDLastUsedDate", "atleast", "2025-01-01"),)))
        self.assertFalse(calls)
        self.assertTrue(translated.unsupported)

    def test_date_filters_always_send_both_native_boundaries(self):
        for field, time in (("SYNOMDFSCreationDate", "created_time"),
                            ("SYNOMDContentModificationDate", "modified_time")):
            for operator, value, end in (("atleast", "2025-01-01", ""),
                                         ("atmost", "2025-12-31", ""),
                                         ("range", "2025-01-01", "2025-12-31")):
                with self.subTest(field=field, operator=operator):
                    calls, _, _ = self.run_query(NasQuery(text="Reise", extra_criteria=(condition(field, operator, value, end),)))
                    wire = calls[0]
                    self.assertEqual(wire["time"], time)
                    self.assertIsInstance(wire["start_date"], int)
                    self.assertIsInstance(wire["end_date"], int)
                    if operator == "atleast":
                        self.assertEqual(wire["end_date"], 2147483647)
                        self.assertGreater(wire["start_date"], 0)
                    if operator == "atmost":
                        self.assertEqual(wire["start_date"], 0)
                        self.assertLess(wire["end_date"], 2147483647)

    def test_budget_counts_pages_and_subqueries_without_replacing_request(self):
        drive = api([dict(items=[item(1)]), dict(items=[item(2)])])
        original = drive.request
        result = execute(drive, translate(NasQuery(text="Reise -Rechnung")),
                         dict(location="shared_with_me", limit=1), max_requests=2)
        self.assertEqual(drive.request, original)
        self.assertNotIn("request", drive.__dict__)
        self.assertEqual(drive.request_count, 2)
        self.assertEqual(len(drive.client.transport.calls), 2)
        self.assertFalse(result.complete)
        self.assertIn("Request limit", result.reason)
        self.assertEqual({h.doc_id for h in result.hits}, {"drive:1", "drive:2"})
        self.assertIsNone(drive._request_limit)
