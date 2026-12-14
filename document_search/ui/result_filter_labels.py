"""Display names shared by the result-filter sidebar and its removable chips.

The keys are the field names of ``ResultFilters`` and the category keys of
``search.facets.CATEGORIES``; the captions are translated when they are shown.
"""

import re

from PySide6.QtCore import QObject


class ResultFilterLabelTexts(QObject):
    pass


# Result-source keys in display order; captions come from source_labels().
SOURCE_KEYS = ('name', 'content', 'unknown', 'both')


_PLACEHOLDER = re.compile(r"%([1-9])")


def fill(text, *values):
    """Replace %1, %2 … of a translated text in one pass, so values may contain "%"."""
    return _PLACEHOLDER.sub(lambda match: str(values[int(match[1]) - 1]), text)


def filter_labels():
    """Captions of the result-filter fields, in the current interface language."""
    return {
        "owners": ResultFilterLabelTexts.tr("Owner"),
        "map_group": ResultFilterLabelTexts.tr("Map group"),
        "drive_labels": ResultFilterLabelTexts.tr("Labels"),
        "account_id": ResultFilterLabelTexts.tr("Account"),
        "photos_only": ResultFilterLabelTexts.tr("Photos"),
        "photo_tag": ResultFilterLabelTexts.tr("Photo tag"),
        "photo_place": ResultFilterLabelTexts.tr("Photo place"),
        "photo_person": ResultFilterLabelTexts.tr("Photo person"),
        "photo_tags": ResultFilterLabelTexts.tr("Tag"),
        "photo_places": ResultFilterLabelTexts.tr("Place"),
        "photo_people": ResultFilterLabelTexts.tr("Person"),
        "photo_concepts": ResultFilterLabelTexts.tr("Topic"),
        "photo_albums": ResultFilterLabelTexts.tr("Album"),
        "photo_camera": ResultFilterLabelTexts.tr("Camera"),
        "photo_lens": ResultFilterLabelTexts.tr("Lens"),
        "photo_focal_length": ResultFilterLabelTexts.tr("Focal length"),
        "photo_exposure": ResultFilterLabelTexts.tr("Exposure time"),
        "photo_aperture": ResultFilterLabelTexts.tr("Aperture"),
        "photo_iso": ResultFilterLabelTexts.tr("ISO"),
        "categories": ResultFilterLabelTexts.tr("Type"),
        "extensions": ResultFilterLabelTexts.tr("Extension"),
        "shares": ResultFilterLabelTexts.tr("Storage location"),
        "folders": ResultFilterLabelTexts.tr("Folder"),
        "text": ResultFilterLabelTexts.tr("Results"),
        "share_prefix": ResultFilterLabelTexts.tr("Folder"),
        "date_from": ResultFilterLabelTexts.tr("Modified from"),
        "date_to": ResultFilterLabelTexts.tr("Modified until"),
        "created_from": ResultFilterLabelTexts.tr("Created from"),
        "created_to": ResultFilterLabelTexts.tr("Created until"),
        "min_bytes": ResultFilterLabelTexts.tr("Size from"),
        "max_bytes": ResultFilterLabelTexts.tr("Size up to"),
        "name_all": ResultFilterLabelTexts.tr("Name contains all"),
        "name_any": ResultFilterLabelTexts.tr("Name contains any"),
        "name_none": ResultFilterLabelTexts.tr("Name without"),
        "match_source": ResultFilterLabelTexts.tr("Result source"),
        "availability": ResultFilterLabelTexts.tr("Availability"),
        "original_only": ResultFilterLabelTexts.tr("Original search"),
        "kind": ResultFilterLabelTexts.tr("Result type"),
        "local_only": ResultFilterLabelTexts.tr("Local"),
    }


def category_labels():
    """Captions of the file-type groups, keyed like ``search.facets.CATEGORIES``."""
    return {
        "documents": ResultFilterLabelTexts.tr("Documents"),
        "tables": ResultFilterLabelTexts.tr("Spreadsheets"),
        "presentations": ResultFilterLabelTexts.tr("Presentations"),
        "images": ResultFilterLabelTexts.tr("Images"),
        "audio": ResultFilterLabelTexts.tr("Audio"),
        "video": ResultFilterLabelTexts.tr("Video"),
        "other": ResultFilterLabelTexts.tr("Other files"),
        "directories": ResultFilterLabelTexts.tr("Folders"),
    }


def source_labels():
    """Captions of the result sources (where the search word was found)."""
    return {
        "name": ResultFilterLabelTexts.tr("File name"),
        "content": ResultFilterLabelTexts.tr("File content"),
        "unknown": ResultFilterLabelTexts.tr("Not assigned"),
        "both": ResultFilterLabelTexts.tr("Name and full text"),
    }


# Format names stay as they are in every language.
EXTENSION_LABELS = {"pdf": "PDF", "doc": "Word (DOC)", "docx": "Word (DOCX)", "odt": "OpenDocument (ODT)"}


def extension_label(ending):
    return EXTENSION_LABELS.get(ending, ending.upper())
