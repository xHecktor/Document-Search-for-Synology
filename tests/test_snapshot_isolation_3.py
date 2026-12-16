"""Part 3 of the text-snapshot isolation tests (see tests/test_snapshot_isolation.py)."""

import unittest

from tests import test_snapshot_isolation as frame


class SnapshotIsolationTests3(frame.SnapshotIsolationCase):
    pass


frame.add_window_tests(SnapshotIsolationTests3, frame.PARTS[2])


if __name__ == "__main__":
    unittest.main()
