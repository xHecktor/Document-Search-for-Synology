"""Default-deny values, bounded structural schemas and credential removal."""

import hashlib
import json
import re
from ..search.criteria import FIELDS

KEYS = set(FIELDS) | {
    "success",
    "error",
    "code",
    "data",
    "hits",
    "total",
    "from",
    "size",
    "offset",
    "limit",
    "has_error",
    "unavail",
    "path",
    "minVersion",
    "maxVersion",
    "requestFormat",
    "sid",
    "did",
    "name",
    "id",
    "version",
    "version_string",
    "major",
    "minor",
    "build",
    "buildnumber",
    "packages",
    "shares",
    "folder",
    "users",
    "groups",
    "uid",
    "gid",
    "additional",
    "doc_id",
    "keyword",
    "highlight",
    "SYNOMDPath",
    "SYNOMDSharePath",
    "SYNOMDFSName",
    "SYNOMDIsDir",
    "readable",
    "relevance",
    "criteria_list",
    "field",
    "value",
    "agent",
    "query_id",
    "query_serial",
    "indice",
    "search_weight_list",
    "sorter_field",
    "sorter_direction",
    "file_type",
    "file",
    "document",
    "image",
    "audio",
    "video",
    "orig_keyword",
    "sorter_show_directory_first",
    "sorter_use_nature_sort",
    "weight",
    "num_fragments",
    "frag_length",
    "api",
    "method",
    "fields",
    "sorter_direction",
    "enable_device_token",
    "device_name",
    "device_id",
    "passwd",
    "password",
    "otp_code",
    "_sid",
    "synotoken",
    "hostname",
    "model",
    "is_manager",
    "support_sharing",
    "support_virtual_protocol",
}
COUNTERS = {
    "file",
    "document",
    "image",
    "audio",
    "video",
    "total",
    "from",
    "size",
    "offset",
    "limit",
    "code",
    "minVersion",
    "maxVersion",
    "query_serial",
    "weight",
    "num_fragments",
    "frag_length",
}
SECRET = re.compile(
    r"password|passwd|otp|(^|_)sid$|(^|_)did$|device|syno.?token|cookie|authorization|access.?token|token|session.?id|auth.?header|secret",
    re.I,
)
API_NAME = re.compile(r"SYNO\.[A-Za-z0-9_.]{1,180}\Z")
CGI_PATH = re.compile(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+\.cgi\Z")


def key_name(key):
    key = str(key)
    if re.fullmatch(r"unknown-key:[0-9a-f]{12}", key):
        return key  # safe reports remain stable when cleaned again on import
    if key in KEYS or API_NAME.fullmatch(key):
        return key
    return "unknown-key:" + hashlib.sha256(key.encode()).hexdigest()[:12]


def schema(value, depth=0):
    if depth > 10:
        return {"type": "depth-limit"}
    if isinstance(value, dict):
        return {
            "type": "object",
            "keys": {
                key_name(k): schema(v, depth + 1) for k, v in list(value.items())[:2000]
            },
        }
    if isinstance(value, list):
        # Preserve schema alternatives, not document values or identifiers.
        alternatives = {}
        for item in value[:100]:
            item_schema = schema(item, depth + 1)
            alternatives[json.dumps(item_schema, sort_keys=True)] = item_schema
        return {
            "type": "array",
            "items": [alternatives[k] for k in sorted(alternatives)][:50],
        }
    return {
        "type": (
            "null"
            if value is None
            else (
                "boolean"
                if type(value) is bool
                else (
                    "integer"
                    if type(value) is int
                    else "number" if type(value) is float else "string"
                )
            )
        )
    }


def clean(value, key="", depth=0):
    if depth > 10:
        return "[begrenzt]"
    if SECRET.search(key):
        return "[entfernt]"
    if isinstance(value, dict):
        return {
            key_name(k): clean(v, str(k), depth + 1)
            for k, v in list(value.items())[:2000]
        }
    if isinstance(value, list):
        return [clean(v, key, depth + 1) for v in value[:100]]
    if type(value) is bool or value is None:
        return value
    if type(value) in (int, float) and key in COUNTERS:
        return value
    if (
        key in {"field", "fields"}
        and isinstance(value, str)
        and value
        in set(FIELDS)
        | {
            "SYNOMDIsDir",
            "SYNOMDTextContent",
            "SYNOMDFSName",
            "SYNOMDSharePath",
            "SYNOMDPath",
        }
    ):
        return value
    if key == "agent" and value == "sus":
        return value
    if key == "sorter_field" and value == "relevance":
        return value
    if key == "file_type" and value == "":
        return value
    if key == "sorter_direction" and value in ("asc", "desc"):
        return value
    if key == "requestFormat" and value in ("JSON", "FORM"):
        return value
    if (
        key == "path"
        and isinstance(value, str)
        and CGI_PATH.fullmatch(value)
        and ".." not in value
    ):
        return value
    return "[anonymisiert]"


def parameters(values):
    result = {}
    for key, value in values.items():
        if SECRET.search(key):
            continue
        if key in {"api", "method", "version"}:
            result[key] = value
            continue
        try:
            decoded = json.loads(value) if isinstance(value, str) else value
        except ValueError:
            decoded = value
        result[key_name(key)] = clean(decoded, key)
    return result


def credential_free(value, secrets=(), depth=0):
    """Extended encrypted captures still never keep authentication material."""
    if depth > 12:
        return "[begrenzt]"
    if isinstance(value, dict):
        return {
            str(k): (
                "[entfernt]"
                if SECRET.search(str(k))
                else credential_free(v, secrets, depth + 1)
            )
            for k, v in list(value.items())[:3000]
        }
    if isinstance(value, list):
        return [credential_free(v, secrets, depth + 1) for v in value[:100]]
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[entfernt]")
        return value[:16000]
    return value


# „Diagnose teilen“ (Auftrag 45 P5): bereinigt, bevor Text das Gerät verlässt.
FILE_EXTENSIONS = (
    "pdf|docx?|xlsx?|pptx?|odt|ods|odp|rtf|txt|md|csv|json|xml|html?|eml|msg|zip|7z|rar|"
    "jpe?g|png|gif|bmp|tiff?|heic|webp|svg|mp[34]|mov|avi|mkv|wav|ini|log|db|sqlite|py|exe|msi|lnk"
)
URL = re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]{1,15}://[^\s\"'<>]+")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_SEGMENT = r"[^\\/\n\t\"'<>|]"
PATH = re.compile(
    r"(?:(?<![\w])[A-Za-z]:(?=[\\/])|\\\\[^\s\\/\"'<>|]*|(?<![\w.:/\[<>~])(?=/[^\s/]))"
    r"(?:[\\/]+" + _SEGMENT + r"*(?=[\\/]))*"
    r"(?:[\\/]+(?:" + _SEGMENT + r"*?\.[A-Za-z0-9]{1,6}(?=$|[\s\"'<>|),;])|[^\s\\/\"'<>|]*))?"
)
FILE = re.compile(r"(?<![\w.\[])[^\s\\/\"'<>|:;,()\[\]]+\.(?:" + FILE_EXTENSIONS + r")\b", re.IGNORECASE)
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
HOST = re.compile(r"(?<![\w.@\[-])(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}(?![\w.-])")
QUOTED = re.compile(r"„[^“”\n]*[“”]|“[^”\n]*”|\"[^\"\n]*\"|(?<!\w)'[^'\n]*'(?!\w)")
KEEP = re.compile(r"SYNO\.[A-Za-z0-9_.]+|[A-Za-z0-9_.-]+\.cgi\b|\[[A-Za-z-]+\]")


def _terms(values, minimum=2):
    terms = set()
    for value in values or ():
        for term in re.split(r"[\s\"'„“”()]+", str(value or "")):
            term = term.strip(".,;:!?*")
            if len(term) >= minimum and term.upper() not in {"AND", "OR", "NOT", "UND", "ODER", "NICHT"}:
                terms.add(term)
    return sorted(terms, key=len, reverse=True)


def share_text(text, *, full=False, words=(), users=(), hosts=()):
    """Text für „Diagnose teilen“: ohne Wahl ``full`` ohne Dateinamen, Pfade, Suchwörter, Hosts und Benutzer.

    Zugangsdaten fehlen immer, auch bei ``full``. Was ersetzt wird, steht in eckigen Klammern
    (``[Pfad]``, ``[Datei]``, ``[Host]``, ``[Adresse]``, ``[E-Mail]``, ``[Benutzer]``, ``[Suchwort]``, ``[Text]``).
    """
    text = str(text or "")
    text = re.sub(r"(?i)\b(passwor[dt]|kennwort|token|otp|sid|secret|_sid|synotoken|did)\b(\s*[:=]\s*)\S+", r"\1\2[entfernt]", text)
    if full:
        return text
    kept = []

    def hold(match):
        kept.append(match.group(0))
        return f"\x00{len(kept) - 1}\x00"

    text = KEEP.sub(hold, text)
    text = URL.sub("[Adresse]", text)
    text = EMAIL.sub("[E-Mail]", text)
    text = PATH.sub("[Pfad]", text)
    text = QUOTED.sub(lambda match: match.group(0)[0] + "[Text]" + match.group(0)[-1], text)
    text = IPV4.sub("[Adresse]", text)
    text = FILE.sub("[Datei]", text)
    for host in _terms(hosts, 3):
        text = re.sub(r"(?<![\w-])" + re.escape(host) + r"(?![\w-])", "[Host]", text, flags=re.IGNORECASE)
    text = HOST.sub("[Host]", text)
    for user in _terms(users):
        text = re.sub(r"(?<![\w\[])" + re.escape(user) + r"(?![\w\]])", "[Benutzer]", text, flags=re.IGNORECASE)
    for word in _terms(words, 3):
        text = re.sub(r"(?<![\w\[])" + re.escape(word) + r"(?![\w\]])", "[Suchwort]", text, flags=re.IGNORECASE)
    return re.sub("\x00(\\d+)\x00", lambda match: kept[int(match.group(1))], text)
