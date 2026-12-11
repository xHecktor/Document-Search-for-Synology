"""Source-scoped counts, never a total inferred from pagination metadata."""
from dataclasses import dataclass


def number(value):
    return f'{value:,}'.replace(',', '.')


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
    drive_scope: str = 'Für mich freigegeben'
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
            return ('mindestens ' if self.native_minimum else '') + f'{number(self.native_file)} NAS-Dateien gefunden' + (' (Ursprungssuche)' if self.variants > 1 else '')
        reason = 'Zählung läuft' if self.count_state == 'pending' else (
            'Zählung abgebrochen' if 'abgebrochen' in self.count_error.casefold() else
            'Zählung fehlgeschlagen' if self.count_state == 'unavailable' else 'nicht angefragt')
        return f'NAS-Dateizahl unbekannt ({reason})'

    @property
    def drive_total_text(self):
        if self.drive_complete:
            return f'Gesamtzahl: {number(self.drive_files + self.drive_folders)} Einträge (vollständig paginiert)'
        reason = self.drive_status or 'vollständige Paginierung nicht bestätigt'
        return 'Gesamtzahl unbekannt (' + reason + ')'

    def lines(self):
        lines = []
        default_state = 'laufend' if self.loading else 'begrenzt' if self.incomplete else 'vollständig' if self.completed else 'noch nicht bestätigt'
        if self.universal_applicable:
            lines.append('Universal Search: ' + self.native_text)
            lines.append(f'Universal Search geladen: {number(self.files)} Dateien, {number(self.folders)} Ordner')
            lines.append('Universal Search, Abrufstatus: ' + (self.universal_state or default_state))
        if self.drive_enabled or self.drive_files or self.drive_folders:
            lines.append(f'{self.drive_scope}: {number(self.drive_files)} Dateien, {number(self.drive_folders)} Ordner geladen')
            lines.append('Drive, ' + self.drive_total_text)
            lines.append('Drive, Abrufstatus: ' + (self.drive_state or default_state))
        if self.photos_status:
            lines.append(f'Fotos: {number(self.photos_matches)} Treffer, {self.photos_status}')
        lines.append(f'Geladen: {number(self.loaded)} Einträge · Angezeigt: {number(self.visible)} · Ausgeblendet: {number(self.hidden)}')
        lines.append('Lokale Ergebnisfilter: ' + (', '.join(self.local_filters) if self.local_filters else 'keine'))
        return lines

    def heading(self):
        """Full source details, used in the dialog only."""
        return '\n'.join(self.lines())

    def summary(self, *, compact=False):
        parts = [f'Angezeigt: {number(self.visible)}', f'Geladen: {number(self.loaded)}']
        if self.universal_applicable and self.searched:
            label = 'US' if compact else 'Universal Search'
            if self.native_file is not None:
                value = ('mindestens ' if self.native_minimum else '') + f'{number(self.native_file)} Dateien'
            elif self.native_lower_bound is not None:
                value = f'mindestens {number(self.native_lower_bound)} Dateien'
            else:
                value = 'wird gezählt …' if self.counting else 'Dateizahl unbekannt'
            parts.append(label + ': ' + value + (' (Ursprungssuche)' if self.variants > 1 else ''))
        if self.drive_enabled or self.drive_files or self.drive_folders:
            parts.append(f'Drive: {number(self.drive_files + self.drive_folders)} geladen')
        if self.photos_status:
            parts.append(f'Fotos: {number(self.photos_matches)}' if self.photos_matches else 'Fotos: ' + self.photos_status)
        if self.related_hidden:
            parts.append(f'{number(self.related_hidden)} ausgeblendet durch Ähnliche Begriffe')
        return ' · '.join(parts)

    def percentage_allowed(self, original_files):
        return (self.universal_applicable and not self.drive_enabled and not self.photos_status and self.variants == 1
                and self.native_file is not None and self.native_file > 0
                and 0 <= original_files <= self.native_file and not self.incomplete)
