"""Every rule of the result filters on its own, the checks of stored values and the counts per dimension."""
import unittest
from dataclasses import replace

from document_search.drive.paths import ResolvedPath
from document_search.errors import ConfigurationError, UserCancelled
from document_search.search.facets import counts
from document_search.search.filters import Filters
from document_search.search.models import SearchHit
from document_search.search.result_filters import OWNER_UNKNOWN, ResultFilters, map_photo_id

HIT = SearchHit("Alpha Beta.pdf", "/team/Alpha/Alpha Beta.pdf", "", False, "PDF", 4096, "2026-06-15",
                metadata=(("Created", "2026-05-01"), ("Taken", "2026-04-01"), ("Owner", "example")),
                match_source="name")
PHOTO = SearchHit("Alpha.jpg", "/home/Photos/Alpha.jpg", "", False, "jpg", 1024, "2026-06-15", from_photos=True,
                  photo_tags=("Alpha", "Beta"), photo_places=("Beta",), photo_people=("Example",),
                  photo_coordinates=(10.0, 20.0), photo_camera=("Alpha",))
DRIVE = replace(HIT, source="drive", labels=("one", "two"), drive_owner="user", share_path="/home/Drive/Alpha.pdf")
LOCAL = ResolvedPath(r"C:\Drive\Alpha.pdf", True)


class RuleTests(unittest.TestCase):
    def check(self, build, cases):
        for hit, values, expected in cases:
            with self.subTest(values=values, hit=hit.share_path):
                self.assertIs(build(**values).matches(hit, None), expected)

    def test_result_filters(self):
        self.check(ResultFilters, (
            (HIT, dict(match_source=("name", "unknown")), True),
            (HIT, dict(match_source=("content", "unknown")), False),
            (replace(HIT, match_source="both"), dict(match_source=("content", "unknown")), True),
            (replace(HIT, match_source="both"), dict(match_source=("both", "unknown")), True),
            (replace(HIT, account_id="a"), dict(account_id=("a", "b")), True),
            (replace(HIT, account_id="c"), dict(account_id=("a", "b")), False),
            (replace(HIT, account_id="c", visible_accounts=(("b", "", ""),)), dict(account_id="b"), True),
            (HIT, dict(owners=("example",)), True),
            (HIT, dict(owners=("user", OWNER_UNKNOWN)), False),
            (PHOTO, dict(owners=(OWNER_UNKNOWN,)), True),
            (DRIVE, dict(drive_labels=("two", "three")), True),
            (DRIVE, dict(drive_labels=("three",)), False),
            (replace(HIT, labels=("two",)), dict(drive_labels=("two",)), False),
            (HIT, dict(photos_only=True), False),
            (PHOTO, dict(photos_only=True), True),
            (PHOTO, dict(photo_tag="ALPH", photo_place="bet", photo_person="exam"), True),
            (PHOTO, dict(photo_tag="Alpha", photo_place="Alpha"), False),
            (PHOTO, dict(photo_tags=("Beta",), photo_camera=("Alpha", "Beta")), True),
            (PHOTO, dict(photo_tags=("Beta",), photo_camera=("Beta",)), False),
            (PHOTO, dict(photo_without_location=True), False),
            (replace(PHOTO, photo_coordinates=None), dict(photo_without_location=True), True),
            (replace(PHOTO, photo_coordinates=None, photo_place_inferred=True), dict(photo_without_location=True), False),
            (HIT, dict(photo_without_location=True), False),
            (PHOTO, dict(map_group=(map_photo_id(PHOTO),)), True),
            (PHOTO, dict(map_group=("0" * 24,)), False),
            (replace(PHOTO, photo_coordinates=None), dict(map_group=(map_photo_id(PHOTO),)), False),
            (PHOTO, dict(map_bounds=(0, 10, 10, 20)), True),
            (PHOTO, dict(map_bounds=(0, 370, 10, 380)), True),
            (PHOTO, dict(map_bounds=(0, 10, 9, 20)), False),
            (PHOTO, dict(map_bounds=(0, 10, 10, 19)), False),
            (HIT, dict(map_bounds=(0, 10, 10, 20)), False),
            (HIT, dict(availability="online"), True),
            (HIT, dict(availability=("local", "smb")), False),
            (HIT, dict(min_bytes=4096, max_bytes=4096), True),
            (HIT, dict(min_kb=4, max_kb=4), True),
            (HIT, dict(min_bytes=4097), False),
            (HIT, dict(max_bytes=4095), False),
            (replace(HIT, size=None), dict(max_bytes=4095), False),
            (replace(HIT, share_path="/team/#Recycle/a.pdf"), {}, False),
            (replace(HIT, share_path="/team/#Recycle/a.pdf"), dict(exclude_recycle=False), True),
            (HIT, dict(excluded_folders=("/team/Alph",)), True),
            (HIT, dict(excluded_folders=("/team/Alpha/",)), False),
            (HIT, dict(excluded_folders=("/team/Alpha/Alpha Beta.pdf",)), False),
            (replace(HIT, variant_index=1), dict(original_only=True), False),
            (HIT, dict(original_only=True), True),
            (HIT, dict(shares=("home", "team")), True),
            (HIT, dict(shares=("home",)), False),
            (HIT, dict(shares=("home",), folders=("/team/Alpha",)), True),
            (HIT, dict(folders=("/team/Alph",)), False),
            (HIT, dict(folders=("/team/Alpha/Alpha Beta.pdf",)), True),
            (HIT, dict(text="BETA team"), True),
            (HIT, dict(text="2026-05 beta"), True),
            (HIT, dict(text="beta gamma"), False),
            (PHOTO, dict(text="example beta"), True),
            (HIT, dict(categories=("documents",)), True),
            (HIT, dict(categories=("images",)), False),
            (HIT, dict(categories=("images",), extensions=".Pdf, doc"), True),
            (HIT, dict(extensions="doc"), False),
            (replace(HIT, is_dir=True), dict(extensions="pdf"), False),
            (replace(HIT, is_dir=True), dict(categories=("directories",)), True),
            (HIT, dict(captured_from="2026-04-01", captured_to="2026-04-01"), True),
            (HIT, dict(captured_from="2026-04-02"), False),
            (HIT, dict(captured_to="2026-03-31"), False),
            (PHOTO, dict(captured_to="2026-03-31"), False),
            (HIT, dict(match_source="name", name_all="beta", date_from="2026-06-15", created_to="2026-05-01"), True),
            (HIT, dict(name_none="beta"), False),
            (HIT, dict(share="home"), False),
        ))

    def test_known_availability_is_not_determined_again(self):
        filters = ResultFilters(availability="local")
        self.assertFalse(filters.matches(HIT, None))
        self.assertTrue(filters.matches(HIT, None, availability_matches=True))
        self.assertFalse(ResultFilters(availability="online").matches(HIT, None, availability_matches=False))

    def test_metadata_filters(self):
        self.check(Filters, (
            (HIT, {}, True),
            (HIT, dict(categories=("documents", "images")), True),
            (HIT, dict(categories=("images",)), False),
            (HIT, dict(availability="online"), True),
            (HIT, dict(availability="local"), False),
            (HIT, dict(share="team"), True),
            (HIT, dict(share="tea"), False),
            (HIT, dict(created_from="2026-05-01", created_to="2026-05-01"), True),
            (HIT, dict(created_from="2026-05-02"), False),
            (HIT, dict(created_to="2026-04-30"), False),
            (PHOTO, dict(created_to="2026-04-30"), False),
            (replace(HIT, match_source="both"), dict(match_source="name"), True),
            (replace(HIT, match_source="both"), dict(match_source="content"), True),
            (replace(HIT, match_source="content"), dict(match_source="name"), False),
            (HIT, dict(match_source="content"), False),
            (HIT, dict(match_source="both"), False),
            (HIT, dict(match_source="unknown"), False),
            (HIT, dict(kind="files"), True),
            (HIT, dict(kind="directories"), False),
            (replace(HIT, is_dir=True), dict(kind="files"), False),
            (replace(HIT, is_dir=True), dict(extensions="pdf"), False),
            (HIT, dict(extensions="doc, .PDF"), True),
            (HIT, dict(extensions="doc"), False),
            (HIT, dict(share_prefix=" /team/Alpha/ "), True),
            (HIT, dict(share_prefix="/team/Alph"), False),
            (HIT, dict(share_prefix="/team/Alpha/Alpha Beta.pdf"), True),
            (HIT, dict(name_all="BETA alpha"), True),
            (HIT, dict(name_all="beta gamma"), False),
            (HIT, dict(name_any="beta gamma"), True),
            (HIT, dict(name_any="gamma"), False),
            (HIT, dict(name_any=" "), True),
            (HIT, dict(name_none="gamma beta"), False),
            (HIT, dict(min_kb=4, max_kb=4), True),
            (HIT, dict(min_kb=5), False),
            (HIT, dict(max_kb=3), False),
            (replace(HIT, size=None), dict(max_kb=3), False),
            (HIT, dict(date_from="2026-06-15", date_to="2026-06-15"), True),
            (HIT, dict(date_from="2026-06-16"), False),
            (HIT, dict(date_to="2026-06-14"), False),
            (replace(HIT, modified=""), dict(date_to="2026-06-14"), False),
            (replace(HIT, modified="2026-06-14T12:00:00Z"), dict(date_to="2026-06-15"), True),
        ))


class StoredValueTests(unittest.TestCase):
    def rejected(self, build, cases):
        for values, message in cases:
            with self.subTest(values=str(values)[:80]), self.assertRaises(ConfigurationError) as caught:
                build(values)
            self.assertEqual(str(caught.exception), message)

    def test_rejected_result_filters(self):
        result, group, area = "Invalid result filter.", "Invalid map group.", "Invalid map area."
        self.rejected(lambda values: ResultFilters(**values), (
            (dict(min_bytes=-1), "Invalid size filter."),
            (dict(max_kb=10**15), "Invalid size filter."),
            (dict(min_bytes=1.5), "Invalid size filter."),
            (dict(captured_from="2026-02-30"), "Invalid capture date."),
            (dict(captured_to=1), "Invalid capture date."),
            (dict(exclude_recycle=1), "Invalid recycle bin filter."),
            (dict(local_only=1), "Invalid availability."),
            (dict(availability="other"), "Invalid availability filter."),
            (dict(folders=("team",)), "Invalid local folder filter."),
            (dict(excluded_folders=(1,)), "Invalid local folder filter."),
            (dict(folders=("/a",) * 60, excluded_folders=("/b",) * 41), "Invalid local folder filter."),
            (dict(folders=("/" + "a" * 2048,)), "Invalid local folder filter."),
            (dict(account_id=1), "Invalid account filter."),
            (dict(account_id=("",)), "Invalid account filter."),
            (dict(account_id=("a" * 129,)), "Invalid account filter."),
            (dict(account_id=("a",) * 101), "Invalid account filter."),
            (dict(text=1), result), (dict(text="a" * 1025), result), (dict(original_only=1), result),
            (dict(shares=("a",) * 101), result), (dict(shares=(1,)), result), (dict(photos_only=1), result),
            (dict(photo_tag=1), result), (dict(photo_person="a" * 513), result),
            (dict(match_source=("name", "other")), "Invalid result source."),
            (dict(match_source="other"), "Invalid result source."),
            (dict(kind="other"), "Invalid result type."),
            (dict(categories=("unknown",)), "Invalid file type categories."),
            (dict(map_group="0" * 24), group), (dict(map_group=("0" * 23,)), group), (dict(map_group=("x" * 24,)), group),
            (dict(map_bounds=(1, 2, 3)), area), (dict(map_bounds=(True, 2, 3, 4)), area),
            (dict(map_bounds=(float("nan"), 2, 3, 4)), area), (dict(map_bounds=(3, 2, 1, 4)), area),
            (dict(map_bounds=(1, 4, 3, 2)), area), (dict(map_bounds=(1, 2, 91, 4)), area),
            (dict(photo_tags="a"), result), (dict(photo_albums=("",)), result), (dict(owners=("a",) * 101), result),
            (dict(drive_labels=("a" * 513,)), result),
        ))
        self.rejected(ResultFilters.from_dict, (
            (None, "Invalid result filters."), (dict(other=1), "Invalid result filters."),
            (dict(shares=1), "Invalid result filters."),
        ))

    def test_normalized_result_filters(self):
        filters = ResultFilters(min_kb=2, account_id=["b", "a", "b"], match_source=["name", "name"], local_only=True,
                                shares=["home"], owners=["a", "a"], map_group=["0" * 24] * 2, map_bounds=[1, 2, 3, 4])
        self.assertEqual((filters.min_bytes, filters.min_kb, filters.account_id, filters.match_source), (2048, 0, ("b", "a"), "name"))
        self.assertEqual((filters.availability, filters.local_only, filters.shares, filters.owners), ("local", False, ("home",), ("a",)))
        self.assertEqual((filters.map_group, filters.map_bounds), (("0" * 24,), (1, 2, 3, 4)))
        self.assertEqual(ResultFilters(match_source=()).match_source, "all")
        self.assertEqual(ResultFilters(match_source=("name", "both")).match_source, ("name", "both"))
        self.assertEqual(ResultFilters(account_id=["a"]).account_id, "a")
        self.assertEqual(ResultFilters.from_dict(filters.to_dict()), filters)

    def test_rejected_metadata_filters(self):
        text, size, date = "Invalid text in search filters.", "Invalid size filters.", "Invalid date filter."
        self.rejected(Filters.from_dict, (
            (None, "Invalid search filters."), (dict(other=1), "Invalid search filters."),
            (dict(kind=1), "Invalid result type."), (dict(extensions=1), text), (dict(content_phrase="a" * 1025), text),
            (dict(min_kb=1.5), size), (dict(max_kb=1000000001), size), (dict(server_filters=1), size),
            (dict(created_to="2026"), date), (dict(syntax="other"), "Invalid search syntax."),
            (dict(match_source="other"), "Invalid result source."),
            (dict(extra_criteria={}), "Use at most 64 additional search filters."),
            (dict(extra_criteria=[{}] * 65), "Use at most 64 additional search filters."),
            (dict(categories="tables"), "Invalid file type categories."),
            (dict(categories=(1,)), "Invalid file type categories."),
            (dict(extra_criteria=[{}]), "Invalid NAS metadata condition."),
            (dict(server_filters=True, min_kb=2, max_kb=1), "The minimum file size is above the maximum."),
            (dict(server_filters=True, date_from="2026-02-01", date_to="2026-01-01"), "The start date is after the end date."),
        ))

    def test_request_clauses_of_metadata_filters(self):
        filters = Filters(content_all="a b", content_any="c d", content_none="e f", content_phrase=" g h ",
                          server_filters=True, kind="files", extensions=".PDF, doc", min_kb=1)
        self.assertEqual(filters.criteria(), [
            {"field": "SYNOMDTextContent", "value": '(a && b) && (c || d) && !e && !f && "g h"'},
            {"field": "SYNOMDIsDir", "value": "N"},
            {"field": "SYNOMDExtension", "value": "pdf OR doc"},
            {"field": "SYNOMDFSSize", "value": "[1024 TO *]"},
        ])
        self.assertEqual(replace(filters, server_filters=False).criteria(), filters.criteria()[:1])
        self.assertEqual(Filters(server_filters=True, kind="directories", max_kb=1).criteria(),
                         [{"field": "SYNOMDIsDir", "value": "Y"}, {"field": "SYNOMDFSSize", "value": "[0 TO 1024]"}])
        until = Filters(server_filters=True, date_to="2026-01-01").criteria()[0]["value"]
        since = Filters(server_filters=True, date_from="2026-01-02").criteria()[0]["value"]
        self.assertTrue(until.startswith("[0 TO ") and since.endswith(" TO 2147483647]"))
        self.assertEqual(int(until[6:-1]) + 1, int(since[1:].split()[0]))


class CountTests(unittest.TestCase):
    def test_counts_of_every_dimension(self):
        rows = [(replace(HIT, account_id="a", visible_accounts=(("b", "", ""),)), None), (PHOTO, LOCAL),
                (replace(DRIVE, match_source="both", metadata=(("Owner", "Example User"),)), LOCAL),
                (replace(HIT, name="Folder", share_path="/team/Alpha/Folder", is_dir=True, extension=""), None),
                (replace(HIT, name="old.txt", share_path="/team/#recycle/old.txt", extension=""), None),
                (replace(HIT, name="none", share_path="/team/none", extension="", match_source="other"), None)]
        found = counts(rows, ResultFilters())
        self.assertEqual({key: dict(value) if isinstance(value, dict) else value for key, value in found.items()
                          if key != "photos"}, {
            "categories": dict(documents=2, images=1, directories=1, other=1),
            "extensions": dict(pdf=2, jpg=1, txt=0),
            "shares": dict(team=3, home=2),
            "folders": {"/team/Alpha": 2, "/home/Photos": 1, "/home/Drive": 1, "/team/Alpha/Folder": 1,
                        "/team/#recycle": 0},
            "recycle": 1,
            "owners": {"example": 3, OWNER_UNKNOWN: 1, "user": 1},
            "owner_names": {"user": "Example User"},
            "drive_labels": dict(one=1, two=1),
            "availability": dict(online=3, synology_pinned=2),
            "sources": dict(all=5, name=3, content=1, both=1, unknown=1),
            "accounts": dict(a=1, b=1),
        })
        self.assertEqual({key: dict(value) for key, value in found["photos"].items() if value},
                         dict(photo_tags=dict(Alpha=1, Beta=1), photo_places=dict(Beta=1), photo_people=dict(Example=1),
                              photo_camera=dict(Alpha=1)))

    def test_no_photo_counts_without_photos_and_cancellation(self):
        from threading import Event
        self.assertNotIn("photos", counts([(HIT, None)], ResultFilters()))
        cancelled = Event()
        cancelled.set()
        with self.assertRaises(UserCancelled):
            counts([(HIT, None)], ResultFilters(), cancelled)


if __name__ == "__main__":
    unittest.main()
