"""Categories over returned metadata only; no document content/index inspection."""

from functools import lru_cache

CATEGORIES = {
    "documents": (
        "Dokumente",
        {"pdf", "doc", "docx", "odt", "rtf", "txt", "md", "epub"},
    ),
    "tables": ("Tabellen", {"xls", "xlsx", "ods", "csv", "tsv"}),
    "presentations": ("Präsentationen", {"ppt", "pptx", "odp", "key"}),
    "images": (
        "Bilder",
        {
            "jpg",
            "jpeg",
            "png",
            "webp",
            "gif",
            "bmp",
            "tif",
            "tiff",
            "heic",
            "raw",
            "dng",
            "svg",
        },
    ),
    "audio": ("Audio", {"mp3", "wav", "flac", "aac", "m4a", "ogg", "wma"}),
    "video": ("Video", {"mp4", "mkv", "mov", "avi", "wmv", "webm", "m4v"}),
    "other": ("Weitere Dateien", set()),
    "directories": ("Ordner", set()),
}


@lru_cache(maxsize=512)
def extension_category(extension):
    return next((key for key,(_,values) in CATEGORIES.items() if extension in values),"other")


def category(hit):
    if hit.is_dir:
        return "directories"
    extension = (
        hit.extension.lstrip(".").casefold() or hit.name.rsplit(".", 1)[-1].casefold()
    )
    return extension_category(extension)


# Synology category -> the sidebar groups it corresponds to (round 2, 3.5).
SYNOLOGY_GROUPS = {
    "document": ("documents", "tables", "presentations"),
    "image": ("images",),
    "audio": ("audio",),
    "video": ("video",),
}
SYNOLOGY_NAMES = {"document": "Dokument", "image": "Bild", "audio": "Audio", "video": "Video"}


def synology_gaps(category):
    """Endings the sidebar groups count but Synology's category does not.

    Computed from both lists, never hard coded: for "image" today heic, svg
    and webp, for "video" webm.
    """
    from .synology_data import CATEGORIES as NATIVE

    if category not in SYNOLOGY_GROUPS:
        return ()
    ours = set().union(*(CATEGORIES[key][1] for key in SYNOLOGY_GROUPS[category]))
    return tuple(sorted(ours - set(NATIVE[category])))


def counts(rows, filters, cancelled=None):
    """Self-excluding facets; each dimension is OR, different dimensions are AND."""
    from collections import Counter
    from dataclasses import replace

    types = replace(filters, categories=(), extensions="", kind="all")
    locations = replace(filters, shares=(), folders=(), share="", share_prefix="",excluded_folders=())
    result = {
        "categories": Counter(),
        "extensions": Counter(),
        "shares": Counter(),
        "folders": Counter(),
        "recycle": 0,
    }
    from .result_filters import OWNER_UNKNOWN, PHOTO_FACETS, is_recycle
    owners = replace(filters, owners=()) if filters.owners else filters
    result['owners'] = Counter()
    result['owner_names'] = {}
    drive_labels = replace(filters, drive_labels=()) if filters.drive_labels else filters
    result['drive_labels'] = Counter()
    photo_counts = {key: Counter() for key in PHOTO_FACETS}
    photo_filters = {key: replace(filters, **{key: ()}) if getattr(filters, key) else filters for key in PHOTO_FACETS}
    including_recycle=replace(filters,exclude_recycle=False)
    availability=replace(filters,availability="all")
    result["availability"]=Counter()
    sources=replace(filters,match_source="all")
    result["sources"] = Counter(all=0,name=0,content=0,both=0,unknown=0)
    accounts = replace(filters, account_id='') if filters.account_id else filters
    result['accounts'] = Counter()
    same_types = types == filters
    same_locations = locations == filters
    same_sources = sources == filters
    same_availability=availability==filters
    from ..storage_status import storage_status
    for hit, path in rows:
        if cancelled is not None and cancelled.is_set():
            from ..errors import UserCancelled
            raise UserCancelled()
        if is_recycle(hit) and including_recycle.matches(hit,path):
            result["recycle"] += 1
        common = filters.matches(hit,path) if same_types or same_locations or same_sources or same_availability else False
        if common if same_availability else availability.matches(hit,path):
            status=storage_status(path,hit)
            key=({'online_cloud':'online','smb_network':'smb'}.get(status.icon,status.icon) if status else 'unknown')
            result['availability'][key]+=1
        type_match = common if same_types else types.matches(hit,path)
        location_match = common if same_locations else locations.matches(hit,path)
        source_match = common if same_sources else sources.matches(hit,path)
        # Keep the search universe even where the other dimensions yield zero.
        result['categories'][category(hit)] += int(type_match)
        extension = hit.extension.casefold().lstrip('.') or (hit.name.rsplit('.',1)[-1].casefold() if '.' in hit.name else '')
        if not hit.is_dir and extension:
            result['extensions'][extension] += int(type_match)
        parts = hit.share_path.split('/')
        if len(parts)>1:
            result['shares'][parts[1]] += int(location_match)
            limit = len(parts) if hit.is_dir else len(parts)-1
            for depth in range(2,min(limit,22)):
                result['folders']['/'.join(parts[:depth+1])] += int(location_match)
        owner = hit.result_owner[:512] or OWNER_UNKNOWN
        result['owners'][owner] += int(common if owners is filters and (
            same_types or same_locations or same_sources or same_availability) else owners.matches(hit, path))
        if hit.source == 'drive' and owner != OWNER_UNKNOWN:
            display = next((value for label, value in hit.metadata if label == 'Besitzer'), '')
            if display and display != owner:
                result['owner_names'][owner] = display
        if hit.source == 'drive' and hit.labels:
            label_match = common if drive_labels is filters and (
                same_types or same_locations or same_sources or same_availability) else drive_labels.matches(hit, path)
            for label in set(hit.labels):
                if label and len(label) <= 512:
                    result['drive_labels'][label] += int(label_match)
        if hit.from_photos:
            computed = {}
            for key, scoped in photo_filters.items():
                values = getattr(hit, key)
                if values:
                    if id(scoped) not in computed:
                        computed[id(scoped)] = scoped.matches(hit, path)
                    for value in values:
                        photo_counts[key][value] += int(computed[id(scoped)])
        if hit.account_id and (common if accounts is filters and (same_types or same_locations or same_sources or same_availability)
                               else accounts.matches(hit, path)):
            result['accounts'].update({hit.account_id, *(identifier for identifier, _, _ in hit.visible_accounts)})
        if source_match:
            result['sources']['all'] += 1
            if hit.match_source == 'both':
                result['sources']['both'] += 1
                result['sources']['name'] += 1
                result['sources']['content'] += 1
            elif hit.match_source in {'name','content','unknown'}:
                result['sources'][hit.match_source] += 1
    if any(photo_counts.values()):
        result['photos'] = photo_counts
    return result
