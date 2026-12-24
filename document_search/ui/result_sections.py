"""When a section of the result list without rows shows a header."""
from ..photos.search import NO_MATCHING_PHOTOS

# Without rows a section is dropped only when its state is final.
# Error and intermediate states ("failed", "Universal Search reported error 1600", "not available",
# "canceled", "limited", "in progress"/"running", "not yet confirmed", "incomplete …",
# "Loading failed") keep the header. Sources: drive_controller.outcome,
# search_presentation.universal_state, search_progress.photos_status.
FINISHED_SECTION_STATES = frozenset({'', 'vollständig', 'noch nicht angefragt', NO_MATCHING_PHOTOS})


def section_visible(rows, status):
    """Show the header of a section: always with rows, without rows only for an open or failed state."""
    return bool(rows) or (status or '') not in FINISHED_SECTION_STATES
