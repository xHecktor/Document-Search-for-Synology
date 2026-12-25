"""Keys the PDF check stores instead of display texts; no Qt import for the check process."""

from ..errors import ConfigurationError
from ..config.legacy_names import LEGACY_NOTES, LEGACY_REASONS


# Keys of PdfResult.reason for files the check could not inspect.
REASONS = (
    "placeholder", "too_large", "invalid", "certificate", "password", "xfa", "collection", "pages",
    "text_limit", "damaged", "timeout", "worker_failed", "link", "outside", "network", "changed",
    "unreachable", "memory_limit", "preparation_failed", "not_local", "smb_not_confirmed",
)
PROTECTIONS = ("none", "password", "permissions", "signature", "encrypted", "certificate", "unknown")
# Keys of PdfResult.comparison_note when the image comparison could not run.
NOTES = ("tesseract_missing", "languages_missing", "incomplete")



def stored_reason(value):
    """The key for a reason read from the cache; older entries hold German text."""
    return LEGACY_REASONS.get(value, value)


def stored_note(value):
    return LEGACY_NOTES.get(value, value)


class AuditConfigurationError(ConfigurationError):
    """A folder the check refuses; ``key`` selects the displayed text (see ``error_text``)."""

    def __init__(self, key):
        super().__init__(key)
        self.key = key
