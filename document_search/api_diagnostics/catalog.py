"""Maintained read allowlist; API.Info never supplies method availability."""

from dataclasses import dataclass

AUTH_DOC = "https://global.download.synology.com/download/Document/Software/DeveloperGuide/Os/DSM/All/enu/DSM_Login_Web_API_Guide_enu.pdf"
FS_DOC = "https://global.download.synology.com/download/Document/Software/DeveloperGuide/Package/FileStation/All/enu/Synology_File_Station_API_Guide.pdf"
PROJECT = "Project calls / web resources of Universal Search 1.5.1; docs/architecture.md"
CORE_SOURCE = "https://github.com/N4S4/synology-api/blob/master/synology_api/"


@dataclass(frozen=True)
class Method:
    api: str
    method: str
    version: int  # 0 = advertised maximum, as used in the referenced wrapper
    source: str
    documented: bool = False
    authenticated: bool = True


READ_METHODS = (
    Method("SYNO.API.Info", "query", 1, AUTH_DOC, True, False),
    Method("SYNO.FileStation.List", "list_share", 2, FS_DOC, True),
    Method("SYNO.FileStation.List", "getinfo", 2, FS_DOC, True),
    Method("SYNO.FileStation.Info", "get", 2, FS_DOC, True),
    Method("SYNO.Finder.FileIndexing.Search", "search", 1, PROJECT),
    Method(
        "SYNO.Finder.FileIndexing.Indicate",
        "indicate",
        1,
        "Universal Search 1.9.0-0900 Finder.js: updateIndicatorStatus",
    ),
    Method("SYNO.Finder.FileIndexing.Highlight", "highlight", 1, PROJECT),
    Method("SYNO.Finder.File.Thumbnail", "get", 1, PROJECT),
    Method("SYNO.Finder.UserGrp", "list_user", 1, PROJECT),
    Method("SYNO.Finder.UserGrp", "list_group", 1, PROJECT),
    Method("SYNO.Finder.FileIndexing.Folder", "list", 1, PROJECT),
    Method("SYNO.DSM.Info", "getinfo", 0, CORE_SOURCE + "core_sys_info.py"),
    Method("SYNO.Core.Package", "list", 0, CORE_SOURCE + "core_package.py"),
)
ALLOWED = {(m.api, m.method): m for m in READ_METHODS}
# Method states of the developer report (``runner`` sets the tested states).
DOCUMENTED_UNTESTED, DERIVED_FROM_CODE = "documented_untested", "derived_from_code"
DOCUMENTED_TESTED, EXPERIMENTALLY_CONFIRMED = "documented_tested", "experimentally_confirmed"
NOT_SUPPORTED, METHOD_FAILED = "not_supported", "failed"
AUTH_METHODS = [
    dict(
        api="SYNO.API.Auth",
        method=name,
        version=6,
        source=AUTH_DOC,
        status=DOCUMENTED_UNTESTED,
        mode="separate_auth_confirmation",
    )
    for name in ("login", "logout")
]


def methods():
    return [
        dict(
            api=m.api,
            method=m.method,
            version=m.version,
            source=m.source,
            status=DOCUMENTED_UNTESTED if m.documented else DERIVED_FROM_CODE,
            mode="read_only",
        )
        for m in READ_METHODS
    ] + AUTH_METHODS
