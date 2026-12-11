"""Round 2, section 4: fast path with OR groups never raises (R2)."""

import unittest

from document_search.search.local_match import narrowing
from document_search.search.nas_query import NasQuery, freeze

A = dict(field="SYNOMDAuthors", operator="contains", value="Müller", end="")
B = dict(field="SYNOMDTitle", operator="contains", value="Müller", end="")
C = dict(field="SYNOMDExtension", operator="exact", value="pdf", end="")


def query(*conditions):
    return NasQuery(text="Urlaub", extra_criteria=tuple(freeze(c) for c in conditions))


class NarrowingWithGroupsTests(unittest.TestCase):
    def test_grouping_two_conditions_is_not_narrowing(self):
        self.assertIsNone(narrowing(query(A, B), query({"group": [A, B]})))

    def test_removing_a_group_is_not_narrowing(self):
        self.assertIsNone(narrowing(query({"group": [A, B]}), query(A, B)))
        self.assertIsNone(narrowing(query({"group": [A, B]}), query()))

    def test_changing_a_group_is_not_narrowing(self):
        self.assertIsNone(
            narrowing(query({"group": [A, B]}), query({"group": [A, C]}))
        )

    def test_new_group_next_to_old_conditions_asks_the_nas(self):
        self.assertIsNone(narrowing(query(C), query(C, {"group": [A, B]})))

    def test_unchanged_group_still_allows_a_narrower_plain_condition(self):
        delta = narrowing(query({"group": [A, B]}), query({"group": [A, B]}, C))
        self.assertEqual(delta, [C])
