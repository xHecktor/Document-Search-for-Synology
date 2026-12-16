"""Second half of the text-snapshot isolation tests (see tests/test_snapshot_isolation.py)."""

import unittest

from tests import test_snapshot_isolation as frame


class SnapshotIsolationTests2(frame.SnapshotIsolationCase):
    pass


frame.add_window_tests(SnapshotIsolationTests2, frame.SECOND_HALF)


if __name__ == "__main__":
    unittest.main()
