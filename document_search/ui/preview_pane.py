"""Public name for the preview shared by the main window and PDF inspection."""

from importlib import import_module

# Load the shared module explicitly. PySide 6.10 inspects source on the normal
# import hook path to detect optional naming features. This module uses the
# standard Qt API, so a source read is unnecessary when loading it.
_preview = import_module('.document_preview', __package__)
DocumentPreview = PreviewPane = _preview.DocumentPreview
SOURCE_LABELS = _preview.SOURCE_LABELS
