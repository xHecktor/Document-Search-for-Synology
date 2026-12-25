"""Categories over returned metadata only; no document content/index inspection."""

from collections import Counter
from dataclasses import replace
from functools import lru_cache

from ..errors import UserCancelled

CATEGORIES = {
    "documents": (
        "Documents",
        {"pdf", "doc", "docx", "odt", "rtf", "txt", "md", "epub"},
    ),
    "tables": ("Tables", {"xls", "xlsx", "ods", "csv", "tsv"}),
    "presentations": ("Presentations", {"ppt", "pptx", "odp", "key"}),
    "images": (
        "Images",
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
    "other": ("Other files", set()),
    "directories": ("Folders", set()),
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


# Synology category -> the sidebar groups it corresponds to.
SYNOLOGY_GROUPS = {
    "document": ("documents", "tables", "presentations"),
    "image": ("images",),
    "audio": ("audio",),
    "video": ("video",),
}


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


# Storage icon -> key of the availability filter, where they differ.
AVAILABILITY_KEYS = {"online_cloud": "online", "smb_network": "smb"}
# A result found in name and content counts for both.
COUNTED_SOURCES = {
    "name": ("all", "name"),
    "content": ("all", "content"),
    "both": ("all", "both", "name", "content"),
    "unknown": ("all", "unknown"),
}


def counts(rows, filters, cancelled=None):
    """Self-excluding facets; each dimension is OR, different dimensions are AND.

    A dimension counts with its own filter opened and all others applied. Values that match nothing are kept
    with zero, so a choice stays visible while the other dimensions exclude it."""
    from ..storage_status import storage_status
    from .result_filters import OWNER_UNKNOWN, PHOTO_FACETS, is_recycle

    def opened(**changes):
        """The filters with one dimension opened; the same object when it was not set."""
        scope = replace(filters, **changes)
        return filters if scope == filters else scope

    types = opened(categories=(), extensions="", kind="all")
    locations = opened(shares=(), folders=(), share="", share_prefix="", excluded_folders=())
    owners = opened(owners=())
    drive_labels = opened(drive_labels=())
    availability = opened(availability="all")
    sources = opened(match_source="all")
    accounts = opened(account_id="")
    including_recycle = opened(exclude_recycle=False)
    photo_scopes = {key: opened(**{key: ()}) if getattr(filters, key) else filters for key in PHOTO_FACETS}
    result = {
        "categories": Counter(),
        "extensions": Counter(),
        "shares": Counter(),
        "folders": Counter(),
        "recycle": 0,
        "owners": Counter(),
        "owner_names": {},
        "drive_labels": Counter(),
        "availability": Counter(),
        "sources": Counter(all=0, name=0, content=0, both=0, unknown=0),
        "accounts": Counter(),
    }
    photo_counts = {key: Counter() for key in PHOTO_FACETS}
    for hit, path in rows:
        if cancelled is not None and cancelled.is_set():
            raise UserCancelled()
        if is_recycle(hit) and including_recycle.matches(hit, path):
            result["recycle"] += 1
        # Most dimensions are not set: their result is that of all filters.
        common = filters.matches(hit, path)
        if common if availability is filters else availability.matches(hit, path):
            status = storage_status(path, hit)
            result["availability"][AVAILABILITY_KEYS.get(status.icon, status.icon) if status else "unknown"] += 1
        _count_type(result, hit, common if types is filters else types.matches(hit, path))
        _count_location(result, hit, common if locations is filters else locations.matches(hit, path))
        _count_owner(result, hit, OWNER_UNKNOWN, common if owners is filters else owners.matches(hit, path))
        if hit.source == "drive" and hit.labels:
            matched = common if drive_labels is filters else drive_labels.matches(hit, path)
            for label in set(hit.labels):
                if label and len(label) <= 512:
                    result["drive_labels"][label] += int(matched)
        if hit.from_photos:
            for key, scope in photo_scopes.items():
                values = getattr(hit, key)
                if values:
                    matched = common if scope is filters else scope.matches(hit, path)
                    for value in values:
                        photo_counts[key][value] += int(matched)
        if hit.account_id and (common if accounts is filters else accounts.matches(hit, path)):
            result["accounts"].update({hit.account_id, *(identifier for identifier, _, _ in hit.visible_accounts)})
        if common if sources is filters else sources.matches(hit, path):
            for source in COUNTED_SOURCES.get(hit.match_source, ("all",)):
                result["sources"][source] += 1
    if any(photo_counts.values()):
        result["photos"] = photo_counts
    return result


def _count_type(result, hit, matched):
    result["categories"][category(hit)] += int(matched)
    extension = hit.extension.casefold().lstrip(".") or (
        hit.name.rsplit(".", 1)[-1].casefold() if "." in hit.name else "")
    if not hit.is_dir and extension:
        result["extensions"][extension] += int(matched)


def _count_location(result, hit, matched):
    """The share and every folder above the result, at most 20 levels deep."""
    parts = hit.share_path.split("/")
    if len(parts) < 2:
        return
    result["shares"][parts[1]] += int(matched)
    limit = len(parts) if hit.is_dir else len(parts) - 1
    for depth in range(2, min(limit, 22)):
        result["folders"]["/".join(parts[:depth + 1])] += int(matched)


def _count_owner(result, hit, unknown, matched):
    owner = hit.result_owner[:512]
    result["owners"][owner or unknown] += int(matched)
    if hit.source == "drive" and owner:
        display = next((value for label, value in hit.metadata if label == "Owner"), "")
        if display and display != owner:
            result["owner_names"][owner] = display
