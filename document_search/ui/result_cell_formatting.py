"""Format the result model's display and sorting values."""

from fractions import Fraction
import math
import posixpath

from PySide6.QtCore import QObject, Qt

from ..formatting import datetime_text, exact_size, file_size, number
from ..search.filters import modified_datetime
from ..search.models import META_FIELDS
from .results_filter_proxy import SORT_ROLE

DISPLAY_ROLE = Qt.ItemDataRole.DisplayRole
DECORATION_ROLE = Qt.ItemDataRole.DecorationRole
TOOLTIP_ROLE = Qt.ItemDataRole.ToolTipRole


class ResultCellTexts(QObject):
    pass


class ResultCellFormatting:
    @classmethod
    def headers(cls):
        base = (
            ResultCellTexts.tr("Filename"),
            ResultCellTexts.tr("Type"),
            ResultCellTexts.tr("Location"),
            ResultCellTexts.tr("Size"),
            ResultCellTexts.tr("Modified"),
            ResultCellTexts.tr("Relevance"),
            ResultCellTexts.tr("Open via"),
            ResultCellTexts.tr("Result source"),
            ResultCellTexts.tr("Creation date"),
            ResultCellTexts.tr("Owner"),
            ResultCellTexts.tr("Author"),
        )
        metadata = {
            'Taken': ResultCellTexts.tr("Date taken"),
            'Last used': ResultCellTexts.tr("Last used"),
            'Application': ResultCellTexts.tr("Application"),
            'Title': ResultCellTexts.tr("Title"),
            'Album': ResultCellTexts.tr("Album"),
            'Year': ResultCellTexts.tr("Year"),
            'Genre': ResultCellTexts.tr("Genre"),
            'Duration (seconds)': ResultCellTexts.tr("Duration (seconds)"),
            'Camera': ResultCellTexts.tr("Camera"),
            'Camera model': ResultCellTexts.tr("Camera model"),
            'ISO': ResultCellTexts.tr("ISO"),
            'Exposure time': ResultCellTexts.tr("Exposure time"),
            'Aperture': ResultCellTexts.tr("Aperture"),
            'Width': ResultCellTexts.tr("Width"),
            'Height': ResultCellTexts.tr("Height"),
            'Owner ID': ResultCellTexts.tr("Owner ID"),
            'Group ID': ResultCellTexts.tr("Group ID"),
            'Composer': ResultCellTexts.tr("Composer"),
            'Audio sample rate': ResultCellTexts.tr("Audio sample rate"),
            'Description': ResultCellTexts.tr("Description"),
            'Rating': ResultCellTexts.tr("Rating"),
            'Audio bitrate': ResultCellTexts.tr("Audio bitrate"),
            'Video bitrate': ResultCellTexts.tr("Video bitrate"),
            'Codec': ResultCellTexts.tr("Codec"),
        }
        extras = tuple(metadata[META_FIELDS[field]] for field in cls.EXTRA_FIELDS)
        return base + extras + (ResultCellTexts.tr("Found via"), ResultCellTexts.tr("Account"))

    @classmethod
    def column_category(cls, column):
        key = META_FIELDS.get(cls.COLUMNS[column])
        if key in cls.PHOTO:
            return "photo"
        if key in cls.MEDIA:
            return "media"
        return "metadata" if column >= len(cls.BASE_COLUMNS) else "general"

    @staticmethod
    def category_caption(category):
        return {
            "photo": ResultCellTexts.tr("Photo"),
            "media": ResultCellTexts.tr("Audio and video"),
            "metadata": ResultCellTexts.tr("Documents and administration"),
            "general": ResultCellTexts.tr("General"),
        }[category]

    def folder_text(self, hit):
        parent = posixpath.dirname(hit.share_path).rstrip('/') + '/'
        folder = hit.share_path.rstrip('/') + '/' if hit.is_dir else parent
        common_parent = self._common_folders.get(hit.name)
        if common_parent and (common_parent != parent or hit.name in self._names_with_multiple_folders):
            common = posixpath.commonpath([folder, common_parent]).rstrip('/') + '/'
            if folder.startswith(common) and folder != common:
                return '/…/' + folder[len(common):]
        return folder

    @classmethod
    def metadata_sort(cls, name, value):
        if name in {"Last used","Taken"}:
            date = modified_datetime(value)
            return date.timestamp() if date else -1
        if name in cls.NUMERIC:
            try:
                number = float(Fraction(value.replace(",", ".")))
                return number if math.isfinite(number) else float("-inf")
            except (ValueError, ZeroDivisionError, OverflowError):
                return float("-inf")
        return value.casefold()

    def format_cell(self, hit, path, column, sorting):
        if column == 0:
            return hit.name.casefold() if sorting else ("→ " if hit.variant_index else "") + hit.name
        if column == 1:
            return ResultCellTexts.tr("Folder") if hit.is_dir else hit.extension.upper() or ResultCellTexts.tr("File")
        if column == 2:
            return hit.share_path.casefold() if sorting else self.folder_text(hit)
        if column == 3:
            return (hit.size if hit.size is not None else -1) if sorting else file_size(hit.size)
        if column == 4:
            modified = modified_datetime(hit.modified)
            return (modified.timestamp() if modified else -1) if sorting else (datetime_text(modified) if modified else hit.modified or "—")
        if column == 5:
            return (hit.relevance if hit.relevance is not None else -1) if sorting else (number(hit.relevance, None) if hit.relevance is not None else "—")
        if column == 6:
            from ..storage_status import status_text
            return ResultCellTexts.tr("Not readable") if not hit.readable else ResultCellTexts.tr("NAS recycle bin") if "#recycle" in hit.share_path.split("/") else status_text(path,hit=hit)
        if column == 7:
            return {
                "name": ResultCellTexts.tr("Matching filename"), "content": ResultCellTexts.tr("Full text"),
                "both": ResultCellTexts.tr("Name and full text"), "unknown": ResultCellTexts.tr("Unassigned"),
                "drive": ResultCellTexts.tr("Synology Drive"),
            }.get(hit.match_source, ResultCellTexts.tr("Unassigned"))
        metadata = dict(hit.metadata)
        if column == 8:
            created = modified_datetime(metadata.get("Created", ""))
            return (created.timestamp() if created else -1) if sorting else (datetime_text(created) if created else "—")
        if column == 9:
            return metadata.get("Owner", metadata.get("Owner ID", "—"))
        if column == 10:
            return metadata.get("Author", "—")
        name = META_FIELDS[self.COLUMNS[column]]
        value = metadata.get(name, "")
        if sorting:
            return self.metadata_sort(name, value)
        if name in {"Last used", "Taken"}:
            date = modified_datetime(value)
            return datetime_text(date) if date else value or "—"
        return (value+" px" if value and name in {"Width", "Height"} else value) or "—"

    def account_value(self, hit, role):
        accounts = hit.visible_accounts or tuple(item for item in self.accounts if item[0] == hit.account_id)
        if role == DECORATION_ROLE:
            if accounts:
                from .kit.icons import account_dot
                return account_dot(accounts[0][2])
            return None
        names = ', '.join(item[1] for item in accounts)
        return names.casefold() if role == SORT_ROLE else names or '—'

    def format_role(self, row, hit, path, column, role):
        if column in (0, 1) and row in self.photo_companions:
            if role == DISPLAY_ROLE:
                return posixpath.splitext(hit.name)[0] + ' · JPG + DNG' if column == 0 else 'JPG + DNG'
            if role == TOOLTIP_ROLE:
                return ResultCellTexts.tr("JPG and DNG of the same shot")
        if column == 7 and hit.from_photos and role in (DISPLAY_ROLE, SORT_ROLE):
            return ResultCellTexts.tr("Photos") if hit.source == 'photos' else ResultCellTexts.tr("Universal Search and Photos")
        if role == TOOLTIP_ROLE:
            return exact_size(hit.size) if column == 3 else None
        return self.format_cell(hit, path, column, role == SORT_ROLE)
