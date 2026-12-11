"""Format the result model's display and sorting values."""

from fractions import Fraction
import math
import posixpath

from PySide6.QtCore import Qt

from ..formatting import exact_size, file_size
from ..search.filters import modified_datetime
from .results_filter_proxy import SORT_ROLE

DISPLAY_ROLE = Qt.ItemDataRole.DisplayRole
DECORATION_ROLE = Qt.ItemDataRole.DecorationRole
TOOLTIP_ROLE = Qt.ItemDataRole.ToolTipRole


class ResultCellFormatting:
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
        if name in {"Zuletzt verwendet","Aufgenommen"}:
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
            return "Ordner" if hit.is_dir else hit.extension.upper() or "Datei"
        if column == 2:
            return hit.share_path.casefold() if sorting else self.folder_text(hit)
        if column == 3:
            return (hit.size if hit.size is not None else -1) if sorting else file_size(hit.size)
        if column == 4:
            modified = modified_datetime(hit.modified)
            return (modified.timestamp() if modified else -1) if sorting else (modified.strftime("%d.%m.%Y %H:%M") if modified else hit.modified or "—")
        if column == 5:
            return (hit.relevance if hit.relevance is not None else -1) if sorting else (str(hit.relevance) if hit.relevance is not None else "—")
        if column == 6:
            from ..storage_status import status_text
            return "Nicht lesbar" if not hit.readable else "Papierkorb der NAS" if "#recycle" in hit.share_path.split("/") else status_text(path,hit=hit)
        if column == 7:
            return {
                "name": "Dateiname passend", "content": "Volltext",
                "both": "Name und Volltext", "unknown": "Nicht zugeordnet",
                "drive": "Synology Drive",
            }.get(hit.match_source, "Nicht zugeordnet")
        metadata = dict(hit.metadata)
        if column == 8:
            created = modified_datetime(metadata.get("Erstellt", ""))
            return (created.timestamp() if created else -1) if sorting else (created.strftime("%d.%m.%Y %H:%M") if created else "—")
        if column == 9:
            return metadata.get("Besitzer", metadata.get("Besitzer-ID", "—"))
        if column == 10:
            return metadata.get("Autor", "—")
        name = self.HEADERS[column]
        value = metadata.get(name, "")
        if sorting:
            return self.metadata_sort(name, value)
        if name in {"Zuletzt verwendet", "Aufgenommen"}:
            date = modified_datetime(value)
            return date.strftime("%d.%m.%Y %H:%M") if date else value or "—"
        return (value+" px" if value and name in {"Breite", "Höhe"} else value) or "—"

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
                return 'JPG und DNG derselben Aufnahme'
        if column == 7 and hit.from_photos and role in (DISPLAY_ROLE, SORT_ROLE):
            return 'Fotos' if hit.source == 'photos' else 'Universal Search und Fotos'
        if role == TOOLTIP_ROLE:
            return exact_size(hit.size) if column == 3 else None
        return self.format_cell(hit, path, column, role == SORT_ROLE)
