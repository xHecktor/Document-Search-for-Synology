"""Small DSM Auth v6 / Finder Search v1 client; no local search index."""

import json
import time
import secrets
from dataclasses import replace
from typing import Callable

from ..auth.session import Session
from ..search.models import SearchHit, SearchPage
from ..search.models import META_FIELDS
from ..search.highlights import START

from ..errors import ApiError, AuthenticationError, ProtocolError, SessionExpired
from ..diagnostics import event
from PySide6.QtCore import QObject


class ClientTexts(QObject):
    pass


SEARCH_API = "SYNO.Finder.FileIndexing.Search"
INDICATE_API = "SYNO.Finder.FileIndexing.Indicate"
AUTH_API = "SYNO.API.Auth"
# Backwards-compatible default for the existing Universal Search / FileStation client.
# The integrated Drive client reuses this same session. Alternative session
# profiles are retained for the separate laboratory, never an extra app login.
SESSION_NAME = "FileStation"
SESSION_ERRORS = {106, 107, 119}
FIELDS = [
    "SYNOMDPath",
    "SYNOMDSharePath",
    "SYNOMDFSName",
    "SYNOMDIsDir",
    "SYNOMDExtension",
    "SYNOMDFSSize",
    "SYNOMDContentModificationDate",
]
FIELDS += list(META_FIELDS)
WEIGHTS = {
    "name": [
        {"field": "SYNOMDSearchFileName", "weight": 8.5, "trailing_wildcard": True}
    ],
    "content": [{"field": "SYNOMDTextContent", "weight": 1}],
    "all": [
        {"field": "SYNOMDWildcard", "weight": 1},
        {"field": "SYNOMDTextContent", "weight": 1},
        {"field": "SYNOMDSearchFileName", "weight": 8.5, "trailing_wildcard": True},
    ],
}


def _data(response: dict, *, authentication: bool = False) -> dict:
    if not isinstance(response, dict) or not isinstance(response.get("success"), bool):
        raise ProtocolError(lambda: ClientTexts.tr("The DSM response has no valid status."))
    if not response["success"]:
        error = response.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        if type(code) is not int:
            raise ProtocolError(lambda: ClientTexts.tr("The DSM error response has no error code."))
        event(
            "api_error", code=code, kind="authentication" if authentication else "api"
        )
        if authentication:
            raise AuthenticationError(code)
        if code in SESSION_ERRORS:
            raise SessionExpired(code)
        raise ApiError(code)
    data = response.get("data")
    if not isinstance(data, dict):
        raise ProtocolError(lambda: ClientTexts.tr("The data part of the DSM response is invalid."))
    return data


def numeric_doc_id(value):
    """Return a ``doc_id`` made of digits as a number, everything else unchanged."""
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    return value


def _is_folder_of(parent, row):
    if not isinstance(row, dict) or row.get("isdir") is not True:
        return False
    name = row.get("name")
    if not isinstance(name, str) or name in {"", ".", ".."} or any(char in name for char in "/\\\x00"):
        return False
    return row.get("path") == parent + "/" + name


class DsmClient:
    def __init__(
        self,
        transport,
        *,
        session: Session | None = None,
        session_seconds: int = 900,
        clock: Callable[[], float] = time.time,
        renew_session: Callable[[], Session] | None = None,
        session_name: str | None = SESSION_NAME,
    ):
        if not 60 <= session_seconds <= 3600:
            raise ValueError("session_seconds must be between 60 and 3600")
        if session_name is not None and (
            not isinstance(session_name, str)
            or not session_name.strip()
            or len(session_name) > 128
        ):
            raise ValueError("session_name must be a non-empty string or None")
        from .metadata_cache import SessionCatalog
        self.api_catalog = SessionCatalog()
        self.transport = transport
        self.session = session
        self.session_name = session_name
        self.session_seconds = session_seconds
        self.clock = clock
        self.renew_session = renew_session
        self.query_id = secrets.token_hex(8)
        from ..search.encoding import ZipEncodingDiagnostics
        self.snippet_diagnostics = ZipEncodingDiagnostics()
        self.query_serial = 0
        self.account_username = ""

    def login(
        self,
        username: str,
        password: str,
        otp: str | None = None,
        *,
        register_device=False,
        device_name=None,
        device_id=None,
    ) -> Session:
        if not username or not password:
            raise AuthenticationError(400)
        if otp is not None and (
            len(otp) != 6 or not otp.isascii() or not otp.isdigit()
        ):
            raise AuthenticationError(404)
        parameters = {
            "api": AUTH_API,
            "version": "6",
            "method": "login",
            "account": username,
            "passwd": password,
            "format": "sid",
        }
        if self.session_name is not None:
            parameters["session"] = self.session_name
        if otp is not None:
            parameters["otp_code"] = otp
        self.device_token = None
        if register_device:
            if not device_name or device_id:
                raise ValueError("Device registration requires a new device name")
            parameters.update(enable_device_token="yes", device_name=device_name)
        elif device_id:
            if not device_name:
                raise ValueError("Device name required")
            parameters.update(device_name=device_name, device_id=device_id)
        self.session = None
        data = _data(self.transport.post(parameters), authentication=True)
        sid = data.get("sid")
        if not isinstance(sid, str) or not sid:
            raise ProtocolError(lambda: ClientTexts.tr("DSM did not return a valid session."))
        did = data.get("did")
        if register_device and isinstance(did, str) and 0 < len(did) <= 512:
            self.device_token = did
        self.session = Session(sid, self.clock() + self.session_seconds, True)
        return self.session

    def check_connection(self) -> dict:
        data = _data(
            self.transport.post(
                {
                    "api": "SYNO.API.Info",
                    "version": "1",
                    "method": "query",
                    "query": AUTH_API + "," + SEARCH_API,
                }
            )
        )
        for api, version in ((AUTH_API, 6), (SEARCH_API, 1)):
            info = data.get(api)
            if (
                not isinstance(info, dict)
                or not isinstance(info.get("minVersion"), int)
                or not isinstance(info.get("maxVersion"), int)
            ):
                raise ProtocolError(lambda: ClientTexts.tr("DSM returns no matching API information."))
            if not info["minVersion"] <= version <= info["maxVersion"]:
                raise ProtocolError(lambda: ClientTexts.tr("DSM does not support the required API version."))
        return data

    def _session(self) -> Session:
        if self.session is None or (
            not self.session.server_managed and self.session.expires_at <= self.clock()
        ):
            self.session = None
            raise SessionExpired()
        return self.session

    @staticmethod
    def validate_query(keyword, mode, criteria):
        from ..search.criteria import FIELDS as CRITERIA_FIELDS

        allowed_fields = set(CRITERIA_FIELDS) | {
            "SYNOMDTextContent",
            "SYNOMDIsDir",
            "SYNOMDExtension",
            "SYNOMDFSSize",
            "SYNOMDContentModificationDate",
            # Condition of the search for spellings in the filename.
            "SYNOMDSearchFileName",
        }
        compound_fields = allowed_fields | {
            "SYNOMDFSCreationDate",
            "SYNOMDLastUsedDate",
            "SYNOMDSearchFileName",
            "SYNOMDWildcard",
        }

        def simple(clause, fields):
            return (
                isinstance(clause, dict)
                and set(clause) == {"field", "value"}
                and clause["field"] in fields
                and isinstance(clause["value"], str)
                and 1 <= len(clause["value"]) <= 8192
            )

        def valid(clause):
            # Native date rewriting adds OR-compounds of plain clauses (one level).
            if isinstance(clause, dict) and set(clause) == {"compound"}:
                items = clause["compound"]
                return (
                    isinstance(items, list)
                    and 1 <= len(items) <= 8
                    and all(simple(item, compound_fields) for item in items)
                )
            return simple(clause, allowed_fields)

        if (
            not isinstance(criteria, (list, tuple))
            or len(criteria) > 66
            or not all(valid(clause) for clause in criteria)
        ):
            raise ValueError("Invalid search criteria")
        if (
            not isinstance(keyword, str)
            or not (keyword.strip() or criteria)
            or len(keyword) > 8192
        ):
            raise ValueError("Search keyword must contain 1 to 1024 characters")
        if mode not in WEIGHTS:
            raise ValueError("Invalid search mode")

    def indicate(self, keyword, *, mode="all", criteria=()):
        """Original parameters; HTTPS transport applies a separate bounded count timeout.

        Retry coordination belongs to DocumentService, never this API encoder.
        """
        from ..search.counts import NativeCounts, CATEGORIES

        self.validate_query(keyword, mode, criteria)
        values = dict(
            file_type=list(CATEGORIES),
            keyword=keyword,
            criteria_list=list(criteria),
            search_weight_list=WEIGHTS[mode],
        )
        parameters = {
            key: json.dumps(value, ensure_ascii=False) for key, value in values.items()
        }
        parameters.update(
            api=INDICATE_API, version="1", method="indicate", _sid=self._session().sid
        )
        return NativeCounts.parse(_data(self.transport.post(parameters)))

    def search(
        self,
        keyword: str,
        *,
        mode: str = "all",
        offset: int = 0,
        size: int = 20,
        directories_first: bool = False,
        criteria=(),
        orig_keyword=None,
        query_id=None,
        query_serial=None,
        sort_field="relevance",
        sort_direction="asc",
    ) -> SearchPage:
        self.validate_query(keyword, mode, criteria)
        if (
            mode not in WEIGHTS
            or type(offset) is not int
            or offset < 0
            or type(size) is not int
            or not 1 <= size <= 100
        ):
            raise ValueError("Invalid search mode, offset, or page size")
        if type(directories_first) is not bool:
            raise ValueError("directories_first must be boolean")
        if sort_field not in {"relevance"} or sort_direction not in {"asc", "desc"}:
            raise ValueError("Unsupported NAS sorting")
        self.query_serial += 1
        values = {
            "agent": "sus",
            "query_id": query_id or self.query_id,
            "query_serial": self.query_serial if query_serial is None else query_serial,
            "indice": [],
            "keyword": keyword,
            "orig_keyword": keyword if orig_keyword is None else orig_keyword,
            "criteria_list": list(criteria),
            "from": offset,
            "size": size,
            "fields": FIELDS,
            "file_type": "",
            "search_weight_list": WEIGHTS[mode],
            "sorter_field": sort_field,
            "sorter_direction": sort_direction,
            "sorter_use_nature_sort": False,
            "sorter_show_directory_first": directories_first,
        }
        if mode != "name":
            values["highlight"] = [
                {"field": "SYNOMDTextContent", "num_fragments": 10, "frag_length": 200}
            ]
        # requestFormat=JSON means JSON-encoded parameter values in a POST form,
        # including strings and booleans. Routing and _sid remain plain values.
        parameters = {
            key: json.dumps(value, ensure_ascii=False) for key, value in values.items()
        }
        parameters.update(api=SEARCH_API, version="1", method="search")
        data = self._post_search(parameters)
        hits = data.get("hits")
        total = data.get("total")
        if (
            not isinstance(hits, list)
            or type(total) is not int
            or total < 0
            or len(hits) > size
        ):
            raise ProtocolError(
                lambda: ClientTexts.tr("DSM did not return a valid result list or total.")
            )
        has_error, unavailable = data.get("has_error", False), data.get("unavail", [])
        if type(has_error) is not bool or not isinstance(unavailable, list):
            raise ProtocolError(
                lambda: ClientTexts.tr("DSM returned invalid information about partial results.")
            )
        event(
            "search_response",
            offset=offset,
            size=size,
            hits=len(hits),
            total=total,
            has_error=has_error,
            unavailable=len(unavailable),
        )
        return SearchPage(
            self._parsed_hits(hits, keyword, mode, query_id or self.query_id),
            total, offset, size, has_error, len(unavailable)
        )

    def _post_search(self, parameters):
        """Send with the present session and, if it has expired, once more with a renewed one."""
        for attempt in range(2):
            try:
                parameters["_sid"] = self._session().sid
                return _data(self.transport.post(parameters))
            except SessionExpired:
                self.session = None
                if attempt or self.renew_session is None:
                    raise
                self.session = self.renew_session()

    def _parsed_hits(self, hits, keyword, mode, query_id):
        from ..search.match_source import classify_source, source_terms

        terms = source_terms(keyword)
        parsed = []
        for hit in hits:
            item = SearchHit.from_payload(hit, encoding_diagnostics=self.snippet_diagnostics,
                                          encoding_query=query_id, account_username=self.account_username)
            content_match = any(START in snippet or "<em>" in snippet for snippet in item.snippets)
            source = classify_source(item.name, keyword, content=mode == 'content' or content_match,
                                     name_mode=mode == 'name', terms=terms)
            parsed.append(replace(item, match_source=source))
        return tuple(parsed)

    def _preview_parameters(self, api, method, values, *, version=1):
        def load():
            info = _data(self.transport.post(dict(api='SYNO.API.Info', method='query', version='1', query=api)))
            return info.get(api)
        metadata = self.api_catalog.for_session(self._session()).get(api, load)
        if (
            not isinstance(metadata, dict)
            or type(metadata.get("minVersion")) is not int
            or type(metadata.get("maxVersion")) is not int
        ):
            raise ProtocolError(lambda: ClientTexts.tr("DSM does not support this preview API."))
        # Negotiate only implemented versions, never an unverified advertised max.
        implemented = version if isinstance(version, tuple) else (version,)
        version = next(
            (
                value
                for value in implemented
                if metadata["minVersion"] <= value <= metadata["maxVersion"]
            ),
            None,
        )
        if version is None:
            raise ProtocolError(lambda: ClientTexts.tr("DSM does not support this preview API."))
        is_json = metadata.get("requestFormat") == "JSON"
        parameters = {
            key: (
                json.dumps(value, ensure_ascii=False)
                if is_json or isinstance(value, (list, dict))
                else str(value).lower() if isinstance(value, bool) else str(value)
            )
            for key, value in values.items()
        }
        parameters.update(
            api=api, method=method, version=str(version), _sid=self._session().sid
        )
        return parameters

    def directory(self):
        result = {}
        for method, root, identifier in (
            ("list_user", "users", "uid"),
            ("list_group", "groups", "gid"),
        ):
            values = {"type": "all"}
            if method == "list_group":
                values["name_only"] = True
            parameters = self._preview_parameters("SYNO.Finder.UserGrp", method, values)
            rows = _data(self.transport.post(parameters)).get(root)
            if not isinstance(rows, list) or len(rows) > 10000:
                raise ProtocolError(lambda: ClientTexts.tr("DSM returns no valid user or group list."))
            entries = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                name, value = row.get("name"), row.get(identifier)
                if (
                    isinstance(name, str)
                    and name
                    and len(name) <= 512
                    and type(value) in (int, str)
                    and str(value).isascii()
                    and str(value).isdigit()
                ):
                    entries.append((name, str(value)))
            result[root] = tuple(entries)
        return result

    def locations(self):
        # FileStation shares are logical share paths suitable for SYNOMDSharePath mapping.
        parameters = self._preview_parameters(
            "SYNO.FileStation.List",
            "list_share",
            {"offset": 0, "limit": 1000},
            version=(2, 1),
        )
        rows = _data(self.transport.post(parameters)).get("shares")
        if not isinstance(rows, list) or len(rows) > 1000:
            raise ProtocolError(lambda: ClientTexts.tr("DSM returns no valid list of shared folders."))
        return tuple(
            {
                "path": "/" + row["name"],
                "name": row["name"],
                "indexed": False,
                "source": "FileStation share visible to this account",
            }
            for row in rows
            if isinstance(row, dict)
            and isinstance(row.get("name"), str)
            and row["name"]
            and len(row["name"]) <= 512
            and row["name"] not in {".", ".."}
            and not any(char in row["name"] for char in ("/", "\\", "\x00"))
        )

    def folder_access(self,path):
        self.folders(path)  # A successful directory read also proves access to an empty folder.
        parameters=self._preview_parameters('SYNO.FileStation.List','getinfo',
            {'path': [path], 'additional': ['perm']},version=(2,1))
        try:files=_data(self.transport.post(parameters)).get('files',[])
        except (ApiError,ProtocolError) as error:return dict(readable=True,writable=None,error=str(error),code=getattr(error,'code',-1))
        if not files:return dict(readable=True,writable=None,error=ClientTexts.tr("Write permission could not be confirmed."))
        perm=files[0].get('additional',{}).get('perm',{})
        return dict(readable=True,writable=perm.get('acl',{}).get('write') if isinstance(perm.get('acl'),dict) else perm.get('write'))

    def indexed_folders(self):
        api = "SYNO.Finder.FileIndexing.Folder"
        parameters = self._preview_parameters(
            api,
            "list",
            {
                "direction": "asc",
                "sort_by": "name",
                "offset": 0,
                "limit": 1000,
                "group": "",
            },
        )
        rows = _data(self.transport.post(parameters)).get("folder")
        if not isinstance(rows, list) or len(rows) > 1000:
            raise ProtocolError(lambda: ClientTexts.tr("DSM returns no valid list of indexed folders."))
        return tuple(
            {"path": row["path"], "source": "Indexed NAS folder (physical path)"}
            for row in rows
            if isinstance(row, dict) and isinstance(row.get("path"), str)
        )

    def folders(self, path, offset=0):
        """List one page of real FileStation children, never Drive virtual areas."""
        if (
            not isinstance(path, str) or not path.startswith("/")
            or len(path) > 4096 or "\\" in path or "\x00" in path
            or any(part in {"", ".", ".."} for part in path[1:].split("/"))
            or type(offset) is not int or not 0 <= offset <= 100000
        ):
            raise ProtocolError(lambda: ClientTexts.tr("Invalid NAS folder for the folder selection."))
        parameters = self._preview_parameters(
            "SYNO.FileStation.List", "list",
            dict(folder_path=path, filetype="dir", offset=offset, limit=200,
                 sort_by="name", sort_direction="asc"), version=(2, 1),
        )
        data = _data(self.transport.post(parameters))
        rows = data.get("files")
        total = data.get("total")
        if (not isinstance(rows, list) or len(rows) > 200
                or type(total) is not int or total < 0):
            raise ProtocolError(lambda: ClientTexts.tr("DSM returns no valid folder list."))
        folders = tuple(
            dict(path=row["path"], name=row["name"], source="FileStation folder visible to this account")
            for row in rows if _is_folder_of(path, row)
        )
        next_offset = offset + len(rows)
        return dict(path=path, folders=folders, next_offset=(
            next_offset if rows and next_offset < total and next_offset <= 100000 else None
        ))

    def thumbnail(self, hit, *, size="large", cancelled=None):
        if size not in {"small","medium","large"}:
            raise ValueError("Invalid thumbnail size")
        parameters = self._preview_parameters(
            "SYNO.Finder.File.Thumbnail",
            "get",
            {"full_path": hit.share_path, "size": size, "animate": False},
        )
        raw = (b"".join(self.transport.stream(parameters,max_bytes=8*1024*1024,cancelled=cancelled))
               if cancelled is not None else self.transport.post_binary(parameters))
        if raw.lstrip().startswith(b"{"):
            try:
                response = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeError):
                raise ProtocolError(lambda: ClientTexts.tr("DSM returns no valid image preview.")) from None
            _data(response)
            raise ProtocolError(lambda: ClientTexts.tr("DSM returns no image data."))
        return raw

    def highlight(self, hit, keyword, offset=0):
        parameters = self._preview_parameters(
            "SYNO.Finder.FileIndexing.Highlight",
            "highlight",
            {
                "full_path": hit.nas_path,
                # Digits only are sent as a number; as a JSON string the NAS answers
                # with code 120 (measured).
                "doc_id": numeric_doc_id(hit.doc_id),
                "keyword": hit.highlight_keyword or keyword,
                "highlight": {
                    "field": "SYNOMDTextContent",
                    "offset": offset,
                    "num_fragments": 10,
                    "frag_length": 350,
                },
            },
        )
        data = _data(self.transport.post(parameters))
        highlight = data.get("highlight", {})
        text = highlight.get("text", "") if isinstance(highlight, dict) else ""
        if (
            not isinstance(text, str)
            or len(text) > 20000
            or type(data.get("total", 0)) is not int
        ):
            raise ProtocolError(lambda: ClientTexts.tr("DSM returns no valid match location."))
        return {
            "text": text,
            "total": max(0, min(data.get("total", 0), 1000)),
            "page": (
                highlight.get("page") if type(highlight.get("page")) is int else None
            ),
            "term": (
                highlight.get("term", "")
                if isinstance(highlight.get("term", ""), str)
                else ""
            ),
        }

    def pages(
        self, keyword: str, *, mode: str = "all", size: int = 20, max_pages: int = 10
    ):
        if type(max_pages) is not int or not 1 <= max_pages <= 100:
            raise ValueError("max_pages must be between 1 and 100")
        offset = 0
        for _ in range(max_pages):
            page = self.search(keyword, mode=mode, offset=offset, size=size)
            yield page
            if page.next_offset is None:
                break
            offset = page.next_offset

    def logout(self) -> None:
        session, self.session = self.session, None
        if session is not None:
            parameters = {
                "api": AUTH_API,
                "version": "6",
                "method": "logout",
                "_sid": session.sid,
            }
            if self.session_name is not None:
                parameters["session"] = self.session_name
            response = self.transport.post(parameters)
            if response.get("success") is not True:
                _data(response)

    def probe_session(self):
        """Small documented FileStation v2 read; no login or local TTL claim."""
        info = _data(
            self.transport.post(
                {
                    "api": "SYNO.API.Info",
                    "version": "1",
                    "method": "query",
                    "query": "SYNO.FileStation.List",
                }
            )
        )
        item = info.get("SYNO.FileStation.List", {})
        if not (
            type(item.get("minVersion")) is int
            and type(item.get("maxVersion")) is int
            and item["minVersion"] <= 2 <= item["maxVersion"]
        ):
            raise ProtocolError(lambda: ClientTexts.tr("FileStation v2 session check not available."))
        values = {"offset": 0, "limit": 1}
        parameters = {
            k: json.dumps(v) if item.get("requestFormat") == "JSON" else str(v)
            for k, v in values.items()
        }
        parameters.update(
            api="SYNO.FileStation.List",
            version="2",
            method="list_share",
            _sid=self._session().sid,
        )
        return _data(self.transport.post(parameters))
