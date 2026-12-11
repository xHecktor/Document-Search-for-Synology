"""Browser links never contain credentials. Identity lookup stays server-side."""
from urllib.parse import quote, urlencode
from ..api.transport import normalize_url

OFFICE = {"odoc", "osheet", "oslides"}


def is_office(hit):
    return hit.extension.casefold() in OFFICE or hit.name.rsplit(".", 1)[-1].casefold() in OFFICE


def drive_url(config, file_id):
    base = normalize_url(config.drive_web_url or config.dsm_url).rstrip("/") + "/"
    return base + "?" + urlencode({"launchApp": "SYNO.SDS.Drive.Application",
                                   "launchParam": "file_id=" + file_id}, quote_via=quote)


def file_station_url(config, path):
    return normalize_url(config.file_station_web_url or config.dsm_url).rstrip("/") + "/?" + urlencode(dict(launchApp="SYNO.SDS.App.FileStation3.Instance", launchParam="openfile=" + path), quote_via=quote)
