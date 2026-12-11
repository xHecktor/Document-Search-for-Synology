"""Structure operations exercise positions without Qt, values or NAS access."""

import unittest
from document_search.search.criteria_structure import Group, StructureError, move, group, dissolve, insert, remove, validate


class MoveTests(unittest.TestCase):
    def test_top_level_both_directions_and_whole_groups(self):
        original = (1, Group(10, (2, 3)), 4)
        self.assertEqual(move(original, 4, 0), (4, 1, Group(10, (2, 3))))
        self.assertEqual(move(original, 1, 3), (Group(10, (2, 3)), 4, 1))
        self.assertEqual(move(original, 10, 3), (1, 4, Group(10, (2, 3))))
        self.assertEqual(original, (1, Group(10, (2, 3)), 4))

    def test_member_reordering_does_not_dissolve_a_two_member_group(self):
        original = (Group(10, (1, 2)),)
        self.assertEqual(move(original, 1, 2, 10), (Group(10, (2, 1)),))
        self.assertEqual(move(original, 2, 0, 10), (Group(10, (2, 1)),))
        self.assertEqual(move(original, 1, 1, 10), original)

    def test_enter_leave_and_move_between_groups(self):
        original = (1, Group(10, (2, 3, 4)), Group(20, (5, 6)))
        self.assertEqual(move(original, 1, 1, 10), (Group(10, (2, 1, 3, 4)), Group(20, (5, 6))))
        self.assertEqual(move(original, 2, 3), (1, Group(10, (3, 4)), Group(20, (5, 6)), 2))
        self.assertEqual(move(original, 5, 1, 10), (1, Group(10, (2, 5, 3, 4)), 6))

    def test_two_member_source_collapses_in_place_without_losing_any_row(self):
        original = (9, Group(10, (1, 2)), 3)
        self.assertEqual(move(original, 1, 0), (1, 9, 2, 3))
        self.assertEqual(move(original, 1, 3), (9, 2, 3, 1))
        self.assertEqual(remove(original, 2), (9, 1, 3))

    def test_full_group_accepts_reordering_but_refuses_a_ninth_member(self):
        original = (9, Group(10, tuple(range(1, 9))))
        with self.assertRaises(StructureError):
            move(original, 9, 0, 10)
        self.assertEqual(len(move(original, 1, 8, 10)[1].rows), 8)
        self.assertEqual(original[1].rows, tuple(range(1, 9)))

    def test_sixty_four_rows_may_be_moved_but_not_extended(self):
        original = tuple(range(1, 65))
        self.assertEqual(move(original, 1, 64)[-1], 1)
        with self.assertRaises(StructureError):
            insert(original, 65, 0)
        self.assertEqual(len(group(original, (1, 2), 100)), 63)

    def test_explicit_grouping_keeps_reading_order_and_dissolves(self):
        original = (1, 2, 3, 4)
        combined = group(original, (3, 1), 10)
        self.assertEqual(combined, (Group(10, (1, 3)), 2, 4))
        self.assertEqual(dissolve(combined, 10), (1, 3, 2, 4))
        self.assertEqual(remove(combined, 10), (2, 4))

    def test_invalid_paths_positions_nesting_and_selection_leave_input_untouched(self):
        original = (1, Group(10, (2, 3)), Group(20, (4, 5)))
        for operation in (
            lambda: move(original, 20, 0, 10), lambda: move(original, 1, 0, 2),
            lambda: move(original, 1, -1), lambda: move(original, 1, 99),
            lambda: move(original, 99, 0), lambda: group(original, (1, 2), 30),
            lambda: group(original, (1,), 30), lambda: dissolve(original, 1),
            lambda: validate((Group(10, (1, Group(20, (2, 3)))),)),
            lambda: insert(original, 2, 0),
        ):
            with self.subTest(operation=operation), self.assertRaises(StructureError):
                operation()
        self.assertEqual(original, (1, Group(10, (2, 3)), Group(20, (4, 5))))


if __name__ == "__main__":
    unittest.main()
