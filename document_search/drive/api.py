"""Read-only Drive requests using the existing DSM client and its renewal policy."""
import json
import threading
import os
from pathlib import Path
from contextlib import contextmanager
from dataclasses import dataclass

from ..api.client import _data
from ..errors import ConfigurationError, SessionExpired, UserCancelled, SearchError, ProtocolError, TransportError
from ..search.models import SearchHit
from PySide6.QtCore import QObject


class ApiTexts(QObject):
    pass


FILES_API = "SYNO.SynologyDrive.Files"
LABELS_API = "SYNO.SynologyDrive.Labels"
READS = {(FILES_API, method) for method in ("search", "list", "shared_with_me", "download", "get_thumbnail")} | {(LABELS_API, "list")}
FILTERS = {"file_type", "custom_file_type", "owner", "custom_owner", "labels", "min_size", "max_size", "time", "start_date", "end_date"}


def drive_data(response):
    # Live 23 October: Drive reports an invalid SID as 105, unlike Finder.
    if (isinstance(response,dict) and response.get('success') is False
        and isinstance(response.get('error'),dict) and type(response['error'].get('code')) is int
        and response['error']['code']==105):
        raise SessionExpired(105)
    return _data(response)


def encode_search(query):
    allowed = FILTERS | {"keyword", "location", "enable_content_search", "sort_by", "sort_direction", "limit", "offset", "content_snippet", "filter"}
    if set(query) - allowed or not isinstance(query.get("filter", {}), dict) or set(query.get("filter", {})) - {"include_transient"}:
        raise ConfigurationError(lambda: ApiTexts.tr("Unsupported Drive search parameters."))
    values = dict(keyword="", location="shared_with_me", enable_content_search=False,
                  sort_by="score", sort_direction="asc", limit=500, offset=0,
                  content_snippet=False, filter={"include_transient": True})
    values.update(query)
    if values.get("keyword") == "":
        values.pop("keyword", None)
    if values["location"] is None:
        del values["location"]
    if type(values["limit"]) is not int or not 1 <= values["limit"] <= 500 or type(values["offset"]) is not int or values["offset"] < 0:
        raise ConfigurationError(lambda: ApiTexts.tr("Invalid Drive page size or position."))
    return values


def to_hit(item):
    if not isinstance(item, dict) or any(not isinstance(item.get(k), str) or not item[k] for k in ("file_id", "name", "display_path")) or item.get("type") not in {"file", "dir"}:
        raise ProtocolError(lambda: ApiTexts.tr("Drive returns an invalid result."))
    directory = item["type"] == "dir"
    size = item.get("size")
    owner = item.get("owner", "")
    owner_key = owner.get("name", "") if isinstance(owner, dict) else ""
    if isinstance(owner, dict):
        owner = owner.get("display_name") or owner_key
    native_path = item.get("path", "")
    home_drive = (isinstance(owner_key, str) and owner_key and '/' not in owner_key and '\\' not in owner_key
                  and owner_key not in {'.', '..'} and isinstance(native_path, str)
                  and native_path.startswith('/Drive/') and '..' not in native_path.split('/')
                  and not item.get('team_folder_id'))
    metadata = tuple((label, str(value)[:2048]) for label, value in (
        ("Besitzer", owner), ("Erstellt", item.get("created_time", ""))) if type(value) in (str, int) and str(value))
    snippets = item.get("content_snippet", item.get("snippet", []))
    if isinstance(snippets, str):
        snippets = [snippets]
    labels = item.get("labels", [])
    labels = tuple(str(v.get("label_id", "")) if isinstance(v, dict) else str(v) for v in labels) if isinstance(labels, list) else ()
    return SearchHit(item["name"], item["display_path"], item["display_path"], directory,
                     "" if directory else Path(item["name"]).suffix.lstrip("."),
                     size if not directory and type(size) is int and size >= 0 else None,
                     str(item.get("modified_time", "")), doc_id="drive:" + item["file_id"],
                     metadata=metadata, snippets=tuple(s[:4000] for s in snippets[:10] if isinstance(s, str)) if isinstance(snippets, list) else (),
                     match_source="drive", source="drive", labels=labels,
                     drive_owner=owner_key if home_drive else "", drive_path=native_path if home_drive else "",
                     owner_username=owner_key[:512] if isinstance(owner_key, str) else "")


@dataclass(frozen=True)
class DriveResult:
    hits: tuple = ()
    complete: bool = True
    reason: str = ""
    code: int | None = None
    # Teil N3: Art eines Übertragungsfehlers („timeout“), damit die Suche
    # ihn wie eine Ausnahme einmal wiederholen kann.
    kind: str = ""


def memory_reason():
    return ApiTexts.tr("memory limit reached, narrow the search")


def items(data):
    result = data.get("items", data.get("files", []))
    if not isinstance(result, list):
        raise ProtocolError(lambda: ApiTexts.tr("Invalid Drive result page."))
    return result


class DriveApi:
    def __init__(self, client, cancelled=None):
        self.client = client
        self.cancelled = cancelled if cancelled is not None else threading.Event()

        self.request_count = 0
        self._request_limit = None

    @contextmanager
    def request_budget(self, maximum):
        """Bound actual JSON requests, including pages and session retries.

        A DriveApi belongs to one worker. The counter is monotonic; scopes restore
        the prior limit without replacing methods or resetting nested budgets.
        """
        if type(maximum) is not int or maximum < 1:
            raise ConfigurationError(lambda: ApiTexts.tr("Invalid Drive request limit."))
        previous = self._request_limit
        limit = self.request_count + maximum
        self._request_limit = min(previous, limit) if previous is not None else limit
        try:
            yield
        finally:
            self._request_limit = previous

    def _consume_request(self):
        if self._request_limit is not None and self.request_count >= self._request_limit:
            raise ConfigurationError(lambda: ApiTexts.tr("Request limit reached"))
        self.request_count += 1

    def check_cancelled(self):
        if self.cancelled.is_set():
            raise UserCancelled()

    def request(self, method, values, *, api=FILES_API, version=2):
        if (api, method) not in READS or method in {"download","get_thumbnail"}:
            raise ConfigurationError(lambda: ApiTexts.tr("Drive call not allowed as a reading JSON method."))
        if version not in ({1, 2} if api == LABELS_API else {2}):
            raise ConfigurationError(lambda: ApiTexts.tr("Drive API version not supported."))
        try:
            encoded = {key: json.dumps(value, ensure_ascii=False, allow_nan=False) for key, value in values.items()}
        except (ValueError, TypeError):
            raise ConfigurationError(lambda: ApiTexts.tr("Invalid Drive request.")) from None
        encoded.update(api=api, method=method, version=str(version))
        for attempt in range(2):
            self.check_cancelled()
            try:
                encoded["_sid"] = self.client._session().sid
                self._consume_request()
                result = _data(self.client.transport.post(encoded))
                self.check_cancelled()
                return result
            except SessionExpired:
                self.client.session = None
                if attempt or self.client.renew_session is None:
                    raise
                # No login here. The app's single-flight SessionManager alone
                # decides whether its existing opt-in renewal is permitted.
                self.client.session = self.client.renew_session()

    def _session_probe(self, session):
        """One known, bounded, authenticated JSON read, without renewal/retries."""
        self.check_cancelled()
        values=encode_search(dict(limit=1,offset=0,enable_content_search=False,content_snippet=False))
        encoded={key:json.dumps(value,ensure_ascii=False) for key,value in values.items()}
        encoded.update(api=FILES_API,version='2',method='search',_sid=session.sid)
        self._consume_request()
        transport=self.client.transport
        timeout=getattr(transport,'timeout',None)
        bounded=type(timeout) in (int,float)
        if bounded: transport.timeout=min(5,timeout)
        try:
            data=drive_data(transport.post(encoded))
            self.check_cancelled()
            # success=true without a normal search schema is not session evidence.
            if not isinstance(data.get('items',data.get('files')),list):
                raise ProtocolError(lambda: ApiTexts.tr("The Drive session check is not conclusive."))
        finally:
            if bounded: transport.timeout=timeout

    def _binary(self, operation):
        for attempt in range(2):
            self.check_cancelled()
            session=self.client._session()
            try:
                self._consume_request()
                return operation(session)
            except TransportError as original:
                if original.kind!='http' or original.status!=400 or attempt:
                    raise
                try:
                    self._session_probe(session)
                except SessionExpired:
                    pass  # Only confirmed session errors permit existing recovery.
                except UserCancelled:
                    raise
                except SearchError:
                    raise original from None
                else:
                    raise original from None
            except SessionExpired:
                if attempt: raise
            self.check_cancelled()
            if self._request_limit is not None and self.request_count>=self._request_limit:
                raise ConfigurationError(lambda: ApiTexts.tr("Request limit reached"))
            if self.client.renew_session is None: raise SessionExpired()
            self.client.session=self.client.renew_session()
            self.check_cancelled()
        raise SessionExpired()

    def thumbnail(self, file_id):
        if not isinstance(file_id,str) or not file_id or len(file_id)>512:
            raise ConfigurationError(lambda: ApiTexts.tr("Invalid Drive file ID."))
        def read(session):
            values=dict(api=FILES_API,version='2',method='get_thumbnail',_sid=session.sid,
                        path=json.dumps('id:'+file_id),size=json.dumps('medium'))
            raw=b''.join(self.client.transport.stream(values,max_bytes=8*1024*1024,cancelled=self.cancelled))
            self.check_cancelled()
            if raw.lstrip().startswith(b'{'):
                try: response=json.loads(raw)
                except (ValueError,UnicodeError): raise ProtocolError(lambda: ApiTexts.tr("Drive returns no image data.")) from None
                drive_data(response)
                raise ProtocolError(lambda: ApiTexts.tr("Drive returns no image data."))
            return raw
        return self._binary(read)

    def available(self):
        self.check_cancelled()
        data = _data(self.client.transport.post(dict(api="SYNO.API.Info", version="1", method="query", query=FILES_API)))
        info = data.get(FILES_API)
        if not (isinstance(info, dict) and type(info.get("minVersion")) is int
                and type(info.get("maxVersion")) is int
                and info["minVersion"] <= 2 <= info["maxVersion"]):
            return False
        path = info.get("path", "entry.cgi")
        # HttpsTransport validates the actual path before every request.
        paths = dict(getattr(self.client.transport, "api_paths", {}))
        paths[FILES_API] = path
        self.client.transport.api_paths = paths
        return True

    def search_pages(self, query, *, max_hits=None, progress=None, method="search", stop=None):
        """Seiten bis zum Ende. Abnahme L, Punkt 6: keine feste Treffergrenze mehr; ``stop(treffer)``
        prüft nach jeder Seite die Speichergrenze (``ResultMemory.drive_stop``)."""
        if max_hits is not None and (type(max_hits) is not int or not 1 <= max_hits <= 50000):
            raise ConfigurationError(lambda: ApiTexts.tr("Invalid Drive result limit."))
        values = encode_search(query) if method == "search" else dict(query)
        limit = values.get("limit", 500)
        found, seen, offset = [], set(), 0
        try:
            while True:
                self.check_cancelled()
                size = limit if max_hits is None else min(limit, max_hits - len(found))
                data = self.request(method, dict(values, offset=offset, limit=size))
                page = items(data)
                if len(page) > size:
                    raise ProtocolError(lambda: ApiTexts.tr("Drive returns more results than requested."))
                accepted = []
                for item in page:
                    hit = to_hit(item)
                    if hit.doc_id not in seen:
                        seen.add(hit.doc_id)
                        found.append(hit)
                        accepted.append(hit)
                if progress and accepted:
                    progress(tuple(accepted))
                if len(page) < size:
                    return DriveResult(tuple(found))
                if not accepted:
                    return DriveResult(tuple(found), False, ApiTexts.tr("Drive repeats the same page"))
                if stop is not None and stop(tuple(accepted)):
                    return DriveResult(tuple(found), False, memory_reason(), kind="memory")
                if max_hits is not None and len(found) >= max_hits:
                    return DriveResult(tuple(found), False, ApiTexts.tr("result limit reached, narrow the search"))
                offset += len(page)
        except UserCancelled:
            return DriveResult(tuple(found), False, ApiTexts.tr("canceled"))
        except SearchError as error:
            return DriveResult(tuple(found), False, str(error), getattr(error, "code", None),
                               getattr(error, "kind", "") if isinstance(error, TransportError) else "")

    def list_children(self, file_id, **kwargs):
        return self.search_pages(dict(path="id:" + file_id, limit=500), method="list", **kwargs)

    def labels(self):
        data = self.request("list", {}, api=LABELS_API)
        result = []
        import re
        for row in items(data):
            if not isinstance(row, dict) or not isinstance(row.get("label_id"), str) or not isinstance(row.get("name"), str):
                raise ProtocolError(lambda: ApiTexts.tr("Invalid label."))
            result.append(dict(label_id=row["label_id"], name=row["name"], color=row.get("color", "") if re.fullmatch(r"#[0-9A-Fa-f]{6}", str(row.get("color", ""))) else "#808080", position=row.get("position", 0)))
        return tuple(sorted(result, key=lambda row: (row["position"] if type(row["position"]) is int else 0, row["name"])))

    def download(self,file_id,target,*,max_bytes,expected_size=None):
        if type(max_bytes) is not int or max_bytes<1:
            raise ConfigurationError(lambda: ApiTexts.tr("Invalid download limit."))
        if expected_size is not None and (type(expected_size) is not int or expected_size<0):
            raise ConfigurationError(lambda: ApiTexts.tr("Invalid expected file size."))
        if expected_size is not None and expected_size>max_bytes:
            raise ConfigurationError(lambda: ApiTexts.tr("The file exceeds the download limit."))
        if not isinstance(file_id,str) or not file_id or len(file_id)>512:
            raise ConfigurationError(lambda: ApiTexts.tr("Invalid Drive file ID."))
        target=Path(target)
        partial=target.with_name(target.name+'.part')
        def read(session):
            values=dict(api=FILES_API,version='2',method='download',_sid=session.sid,
                        files=json.dumps(['id:'+file_id]),force_download='false')
            created=False
            try:
                self.check_cancelled()
                count=0
                with partial.open('xb') as output:
                    created=True
                    for block in self.client.transport.stream(values,max_bytes=max_bytes,cancelled=self.cancelled):
                        self.check_cancelled()
                        count+=len(block)
                        if count>max_bytes: raise ConfigurationError(lambda: ApiTexts.tr("The file exceeds the download limit."))
                        output.write(block)
                self.check_cancelled()
                if count<=65536 and not getattr(self.client.transport,'download_has_filename',False):
                    try: payload=json.loads(partial.read_bytes())
                    except (ValueError,UnicodeError): payload=None
                    if isinstance(payload,dict) and payload.get('success') is False:
                        drive_data(payload)
                if expected_size is not None and count!=expected_size:
                    raise ProtocolError(lambda: ApiTexts.tr("The file size does not match the NAS metadata. Refresh the search and load again."))
                os.replace(partial,target)
                return target
            finally:
                if created: partial.unlink(missing_ok=True)
        return self._binary(read)
