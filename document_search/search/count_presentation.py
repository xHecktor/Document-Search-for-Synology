"""Source-scoped counts, never a total inferred from pagination metadata."""
from dataclasses import dataclass

from PySide6.QtCore import QObject

from ..formatting import number


class CountTexts(QObject):
    pass


def file_count(count):
    return CountTexts.tr("%Ln file(s)", "", count)


def folder_count(count):
    return CountTexts.tr("%Ln folder(s)", "", count)


@dataclass(frozen=True)
class CountPresentation:
    files: int
    folders: int
    drive_files: int = 0
    drive_folders: int = 0
    visible: int = 0
    native_file: int | None = None
    count_state: str = 'not_requested'
    count_error: str = ''
    drive_enabled: bool = False
    drive_scope: str = ''
    drive_status: str = ''
    universal_applicable: bool = True
    variants: int = 1
    loading: bool = False
    incomplete: bool = False
    completed: bool = False
    drive_complete: bool = False
    universal_state: str = ''
    drive_state: str = ''
    local_filters: tuple = ()
    related_hidden: int = 0
    # Abnahme S-d, Punkt 9: Zählung mit Schreibweisen gescheitert, normale Zahl plus neue Dateien.
    native_minimum: bool = False

    searched: bool = True
    photos_files: int = 0
    photos_matches: int = 0
    photos_status: str = ''
    native_lower_bound: int | None = None
    universal_open: bool = True
    count_canceled: bool = False

    @property
    def loaded(self):
        return self.files + self.folders + self.drive_files + self.drive_folders + self.photos_files

    @property
    def hidden(self):
        return max(0, self.loaded - self.visible)

    @property
    def counting(self):
        """Runde S-b3 (4): Zählung läuft oder steht noch an; „unbekannt“ erst nach Fehler oder Zeitüberschreitung."""
        return self.count_state == 'pending' or (self.count_state == 'not_requested' and self.loading)

    @property
    def native_text(self):
        if self.native_file is not None:
            text = (CountTexts.tr("At least %1 NAS files found").replace("%1", number(self.native_file))
                    if self.native_minimum else CountTexts.tr("%Ln NAS file(s) found", "", self.native_file))
            return text + self.original_search_suffix()
        reason = (CountTexts.tr("Counting in progress") if self.count_state == 'pending' else
                  CountTexts.tr("Count canceled") if self.count_canceled else
                  CountTexts.tr("Count failed") if self.count_state == 'unavailable' else
                  CountTexts.tr("not requested"))
        return CountTexts.tr("NAS file count unknown (%1)").replace("%1", reason)

    def original_search_suffix(self):
        return CountTexts.tr(" (original search)") if self.variants > 1 else ''

    @property
    def drive_total_text(self):
        if self.drive_complete:
            return CountTexts.tr("Total: %Ln entries (all pages loaded)", "", self.drive_files + self.drive_folders)
        reason = self.drive_status or CountTexts.tr("completion of all pages not confirmed")
        return CountTexts.tr("Total unknown (%1)").replace("%1", reason)

    def lines(self):
        lines = []
        default_state = (CountTexts.tr("in progress") if self.loading else
                         CountTexts.tr("limited") if self.incomplete else
                         CountTexts.tr("complete") if self.completed else
                         CountTexts.tr("not yet confirmed"))
        if self.universal_applicable:
            lines.append(CountTexts.tr("Universal Search: %1").replace("%1", self.native_text))
            lines.append(CountTexts.tr("Universal Search loaded: %1, %2")
                         .replace("%2", folder_count(self.folders)).replace("%1", file_count(self.files)))
            lines.append(CountTexts.tr("Universal Search, loading status: %1")
                         .replace("%1", self.universal_state or default_state))
        if self.drive_enabled or self.drive_files or self.drive_folders:
            scope = self.drive_scope or CountTexts.tr("Shared with me")
            lines.append(CountTexts.tr("%1: %2, %3 loaded")
                         .replace("%3", folder_count(self.drive_folders)).replace("%2", file_count(self.drive_files)).replace("%1", scope))
            lines.append(CountTexts.tr("Drive, %1").replace("%1", self.drive_total_text))
            lines.append(CountTexts.tr("Drive, loading status: %1").replace("%1", self.drive_state or default_state))
        if self.photos_status:
            lines.append(CountTexts.tr("Photos: %Ln result(s), %1", "", self.photos_matches)
                         .replace("%1", self.photos_status))
        lines.append(CountTexts.tr("Loaded: %Ln entries · Displayed: %1 · Hidden: %2", "", self.loaded)
                     .replace("%2", number(self.hidden)).replace("%1", number(self.visible)))
        filters = ', '.join(self.local_filters) if self.local_filters else CountTexts.tr("none")
        lines.append(CountTexts.tr("Local result filters: %1").replace("%1", filters))
        return lines

    def heading(self):
        """Full source details, used in the dialog only."""
        return '\n'.join(self.lines())

    def summary(self, *, compact=False):
        parts = [CountTexts.tr("Displayed: %1 · Loaded: %2")
                 .replace("%2", number(self.loaded)).replace("%1", number(self.visible))]
        if self.universal_applicable and self.searched:
            if self.native_file is not None and not self.native_minimum:
                value = file_count(self.native_file)
            elif self.native_file is not None or self.native_lower_bound is not None:
                count = self.native_file if self.native_file is not None else self.native_lower_bound
                value = CountTexts.tr("at least %1 files").replace("%1", number(count))
            else:
                value = CountTexts.tr("counting …") if self.counting else CountTexts.tr("file count unknown")
            template = (CountTexts.tr("US: %1") if compact else
                        CountTexts.tr("Universal Search: %1"))
            parts.append(template.replace("%1", value + self.original_search_suffix()))
        if self.drive_enabled or self.drive_files or self.drive_folders:
            parts.append(CountTexts.tr("Drive: %1 loaded").replace("%1", number(self.drive_files + self.drive_folders)))
        if self.photos_status:
            photos = number(self.photos_matches) if self.photos_matches else self.photos_status
            parts.append(CountTexts.tr("Photos: %1").replace("%1", photos))
        if self.related_hidden:
            parts.append(CountTexts.tr("%1 hidden by Related terms").replace("%1", number(self.related_hidden)))
        return ' · '.join(parts)

    def percentage_allowed(self, original_files):
        return (self.universal_applicable and not self.drive_enabled and not self.photos_status and self.variants == 1
                and self.native_file is not None and self.native_file > 0
                and 0 <= original_files <= self.native_file and not self.incomplete)
