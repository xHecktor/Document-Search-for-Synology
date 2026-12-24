"""Load step and memory limit for results, without Qt.

Memory: for each result the app estimates the length of name, paths, snippets and metadata in characters
times 2 plus ``FIXED_BYTES`` (measured with ``SearchHit.from_payload``: 2.4 KB without, 3.4 KB with 3,
5.7 KB with 10 snippets, only the result object; for everything the app keeps per result see
``FIXED_BYTES``). ``ResultMemory`` adds up all sources per search start
(Universal Search, Drive, spellings in filename and content); Drive counts in its own thread, hence the lock.

Load step: ``load_step`` 0 loads everything; with N the app loads N results (main search, similar terms and
all accounts together) and stops. The first page is ``page_size`` (fixed at 20), then pages of ``PAGE``, the
last one sized so that N is reached exactly.
"""
from __future__ import annotations

import threading

# Measured in a fresh process (``main.py --memory-measurement 20000 3``): besides the result object the app keeps
# row data, identifiers and paths per result; growth 7.6 KB per result with 3 snippets, but only 3.6 KB
# estimated with 2,000 bytes (factor 2.1). So the fixed part is 6,000 instead of 2,000.
FIXED_BYTES = 6000
HIT_KB_FOR_DISPLAY = 10  # "enough for about N results" (10 KB per result)
MINIMUM_DEFAULT_MB = 512
PAGE = 100
MAX_MEMORY_MB = 1024 * 1024
MAX_LOAD_STEP = 1_000_000
NAS_END_MINIMUM = 1000  # from this many results of one source on, the NAS ends the loading

_TEXT_FIELDS = ('name', 'share_path', 'nas_path', 'extension', 'modified', 'doc_id', 'highlight_keyword',
                'variant_text', 'spelling', 'spelling_found', 'spelling_detail', 'account_username',
                'account_id', 'merged_identity', 'drive_owner', 'drive_path', 'photo_taken', 'owner_username')


def _chars(value):
    if isinstance(value, str):
        return len(value)
    if isinstance(value, (tuple, list)):
        return sum(_chars(item) for item in value)
    return 0


def estimate_hit(hit) -> int:
    """Estimated bytes of a result: characters times 2 plus a fixed part."""
    chars = sum(_chars(getattr(hit, name, '')) for name in _TEXT_FIELDS)
    chars += _chars(getattr(hit, 'snippets', ())) + _chars(getattr(hit, 'metadata', ()))
    chars += _chars(getattr(hit, 'labels', ())) + _chars(getattr(hit, 'visible_accounts', ()))
    return chars * 2 + FIXED_BYTES


def estimate_rows(rows) -> int:
    return sum(estimate_hit(row[0] if isinstance(row, tuple) else row) for row in rows)


def default_memory_mb(total_memory_mb) -> int:
    """Default: 25 % of the RAM, at least 512 MB."""
    return max(MINIMUM_DEFAULT_MB, int(total_memory_mb or 0) // 4)


def effective_memory_mb(config, total_memory_mb=None) -> int:
    chosen = getattr(config, 'result_memory_mb', None)
    if chosen:
        return int(chosen)
    if total_memory_mb is None:
        from ..ocr.capacity import specs

        total_memory_mb = specs()[1]
    return default_memory_mb(total_memory_mb)


def hits_for_memory(memory_mb) -> int:
    """Number of results for "enough for about N results" (two digits, rounded down)."""
    hits = int(memory_mb) * 1000 // HIT_KB_FOR_DISPLAY
    if hits < 100:
        return hits
    scale = 10 ** (len(str(hits)) - 2)
    return hits // scale * scale


class ResultMemory:
    """Estimated memory of the loaded results of one search start, per source."""

    def __init__(self, limit_mb):
        self.limit_bytes = max(1, int(limit_mb)) * 1024 * 1024
        self.lock = threading.Lock()
        self.by_source = {}

    def add_rows(self, rows):
        added = {}
        for row in rows:
            hit = row[0] if isinstance(row, tuple) else row
            source = getattr(hit, 'source', 'universal')
            added[source] = added.get(source, 0) + estimate_hit(hit)
        with self.lock:
            for source, value in added.items():
                self.by_source[source] = self.by_source.get(source, 0) + value
        return sum(added.values())

    @property
    def used(self):
        with self.lock:
            return sum(self.by_source.values())

    def used_except(self, source):
        with self.lock:
            return sum(value for key, value in self.by_source.items() if key != source)

    @property
    def reached(self):
        return self.used >= self.limit_bytes

    def drive_stop(self):
        """Check for Drive in its own thread: its own results that are not taken over yet count too."""
        own = [0]

        def stop(hits):
            own[0] += estimate_rows(hits)
            return self.used_except('drive') + own[0] >= self.limit_bytes

        return stop


def page_size(offset, *, first_page, loaded_in_step, load_step, remaining=None):
    """Size of the next page; ``None`` when the load step is reached."""
    size = first_page if offset == 0 else PAGE
    if load_step:
        left = load_step - loaded_in_step
        if left <= 0:
            return None
        size = min(size, left)
    if remaining is not None:
        if remaining <= 0:
            return None
        size = min(size, remaining)
    return size
