"""Verified HTTPS, bounded POST responses, and no credential-bearing redirects."""

import errno
import json
import os
import re
import _socket
import socket
import ssl
import select
import threading
from time import monotonic, perf_counter
from weakref import WeakValueDictionary
import urllib.error
import urllib.parse
import urllib.request
import http.client
from contextlib import contextmanager
from contextvars import ContextVar

from PySide6.QtCore import QObject

from ..errors import ConfigurationError, ProtocolError, TransportError, UserCancelled
from ..diagnostics import event
from ..search.search_load import request_context
from ..errors import deferred


_nas_slots = WeakValueDictionary()
_nas_slots_lock = threading.Lock()
_tls_contexts = {}
_tls_lock = threading.Lock()
_ABORT = ContextVar('transport_abort_watch', default=None)
ABORT_POLL_S = .05
# On Windows ``shutdown`` wakes a waiting ``recv`` of another thread only when the peer closes (measured: the
# NAS does so, a hanging service does not). Only ``closesocket`` ends waiting calls; on Linux ``shutdown`` is
# enough (closing would be unsafe there).
CLOSE_AFTER_SHUTDOWN = os.name == "nt"
# Kept connections. Idle connections are valid for at most ``IDLE_S`` (DSM closes them later), at most
# ``MAX_IDLE`` per account (one per slot, ``_NasRequestSlots`` allows four at a time).
IDLE_S = 30.0
MAX_IDLE = 4
# Reading DSM methods: only these are sent again once after a kept connection turned out to be closed on
# reuse. Sign-in, sign-out and every other method never (no request with an effect is sent twice).
READ_METHODS = frozenset({'query', 'search', 'list', 'list_share', 'list_with_filter', 'getinfo', 'get',
                          'indicate', 'download', 'info', 'count'})
CONNECTION_CLASS = http.client.HTTPSConnection  # Tests replace it for a local server without TLS
_STALE = (http.client.RemoteDisconnected, http.client.BadStatusLine, BrokenPipeError, ConnectionResetError,
          ConnectionAbortedError)
# On Windows ``select`` does not always report an idle connection that is already closed as readable (seen in
# the Windows CI). Sending then fails at once with WSAESHUTDOWN (10058) or, after an abort by the peer or a
# firewall, with WSAECONNABORTED (10053), before a byte reaches the NAS.
# If sending on a reused connection already fails this way, every request is sent again once.
_NOT_SENT_WINERRORS = frozenset({10053, 10058})
_NOT_SENT_ERRNOS = frozenset({errno.ESHUTDOWN, errno.ECONNABORTED})


def _not_sent(error):
    """Sending on a reused connection failed before the request reached the NAS."""
    if getattr(error, 'winerror', None) in _NOT_SENT_WINERRORS:
        return True
    return isinstance(error, OSError) and error.errno in _NOT_SENT_ERRNOS


class TransportTexts(QObject):
    pass


def one_second_timeout():
    return TransportTexts.tr("Timeout of the DSM request (timeout: 1 second).")


class _AbortWatch:
    """Closes the connection of a waiting request as soon as its cancel signal is set
    (``shutdown`` from another thread).

    Without closing, the thread waits until the timeout (up to 60 s for the count) and keeps
    its slot (``_NasRequestSlots``) that long; with closing it returns at once and frees the slot.
    """

    def __init__(self, cancelled, reading=True, repeatable=False):
        self.cancelled = cancelled
        self.reading = reading
        self.repeatable = repeatable  # reading method, may be sent again once
        self.connection = None  # {'kind': 'new'|'reused', 'setup_ms': …} for the test run
        self.lock = threading.Lock()
        self.sockets = []
        self.closed = False

    @property
    def aborted(self):
        return self.closed or (self.cancelled is not None and self.cancelled.is_set())

    def attach(self, sock):
        with self.lock:
            self.sockets.append(sock)
            closed = self.closed
        _WATCHER.add(self)
        if closed or (self.cancelled is not None and self.cancelled.is_set()):
            self.close()

    def detach(self, sock):
        """The connection goes back to the pool; a later cancel of this request does not affect it."""
        with self.lock:
            self.sockets = [item for item in self.sockets if item is not sock]

    def close(self):
        with self.lock:
            self.closed = True
            sockets, self.sockets = self.sockets, []
        for sock in sockets:
            try:
                # The method of the plain socket: with TLS the state of the SSL object stays untouched and
                # the waiting thread sees the end of the connection (handshake or response).
                socket.socket.shutdown(sock, socket.SHUT_RDWR)
            except OSError:
                pass
            if CLOSE_AFTER_SHUTDOWN:
                try:
                    # Close the handle itself, even while ``makefile`` of the response still holds it
                    # (``socket.socket.close`` waits for these references); later closing then does nothing.
                    _socket.socket.close(sock)
                except OSError:
                    pass

    def done(self):
        _WATCHER.discard(self)


class _Watcher:
    """One thread checks the cancel signals of the waiting requests every ``ABORT_POLL_S``."""

    def __init__(self):
        self.lock = threading.Lock()
        self.watches = set()
        self.thread = None

    def add(self, watch):
        with self.lock:
            self.watches.add(watch)
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self.run, name='transport-abort', daemon=True)
                self.thread.start()

    def discard(self, watch):
        with self.lock:
            self.watches.discard(watch)

    def run(self):
        while True:
            with self.lock:
                if not self.watches:
                    self.thread = None
                    return
                pending = [watch for watch in self.watches
                           if watch.cancelled is not None and watch.cancelled.is_set()]
            for watch in pending:
                watch.close()
                self.discard(watch)
            threading.Event().wait(ABORT_POLL_S)

    def abort_reads(self):
        with self.lock:
            reads = [watch for watch in self.watches if watch.reading]
        for watch in reads:
            watch.close()
        return len(reads)


_WATCHER = _Watcher()


def abort_reads():
    """When the app closes: end all reading requests at once; downloads continue."""
    return _WATCHER.abort_reads()


def _watched(connection_class):
    cached = _WATCHED_CLASSES.get(connection_class)
    if cached is None:
        class Watched(connection_class):
            def connect(self):
                watch = _ABORT.get()
                if watch is not None and getattr(self, '_context', None) is not None:
                    # A hanging TLS handshake can be canceled too: watch first, then do the handshake.
                    self._context = _HandshakeContext(self._context, watch)
                super().connect()
                if watch is not None:
                    watch.attach(self.sock)

        Watched.__name__ = 'Watched' + connection_class.__name__
        cached = _WATCHED_CLASSES[connection_class] = Watched
    return cached


_WATCHED_CLASSES = {}


class _HandshakeContext:
    """``SSLContext`` of the connection that registers the socket with the abort watcher before the handshake."""

    def __init__(self, context, watch):
        self._wrapped_context = context
        self._wrapped_watch = watch

    def wrap_socket(self, sock, *args, **kwargs):
        handshake = kwargs.pop('do_handshake_on_connect', True)
        wrapped = self._wrapped_context.wrap_socket(sock, *args, do_handshake_on_connect=False, **kwargs)
        # A kept connection serves several requests in turn; the time slices therefore ask the watch
        # of the request that is running now (``_CurrentWatch``), not the first one.
        watch = wrapped._current_watch = _CurrentWatch(self._wrapped_watch)
        # On Windows ``shutdown`` from another thread does not wake the waiting call. Handshake and
        # reading therefore wait in slices of ``ABORT_POLL_S`` and check the cancel signal themselves
        # in between; the original timeout is kept as the deadline.
        # Set as an attribute of the instance so that it also applies to the socket class of ``truststore``.
        wrapped.do_handshake = _sliced(wrapped, wrapped.do_handshake, watch)
        wrapped.recv_into = _sliced(wrapped, wrapped.recv_into, watch)
        self._wrapped_watch.attach(wrapped)
        if handshake:
            try:
                wrapped.do_handshake()
            except BaseException:
                wrapped.close()  # like ``ssl``: a failed handshake closes its socket
                raise
        return wrapped

    def __getattr__(self, name):
        return getattr(self._wrapped_context, name)


class _CurrentWatch:
    """Watch of the request that currently uses a (kept) connection; ``None`` while idle."""

    def __init__(self, watch):
        self.watch = watch

    @property
    def aborted(self):
        return self.watch is not None and self.watch.aborted


def _sliced(sock, call, watch):
    """``call`` in time slices: returns at most ``ABORT_POLL_S`` after the cancel signal.

    A timeout while reading or during the handshake consumes no data, so the call can be
    repeated until data arrives, the deadline passes or the request is canceled.
    """

    def sliced(*args, **kwargs):
        timeout = sock.gettimeout()
        if timeout is not None and timeout <= 0:
            return call(*args, **kwargs)  # non-blocking: nothing to slice
        deadline = None if timeout is None else perf_counter() + timeout
        try:
            while True:
                if watch.aborted:
                    raise ConnectionAbortedError("Request cancelled")
                rest = None if deadline is None else deadline - perf_counter()
                if rest is not None and rest <= 0:
                    raise socket.timeout('timed out')
                sock.settimeout(ABORT_POLL_S if rest is None else min(ABORT_POLL_S, rest))
                try:
                    return call(*args, **kwargs)
                except (TimeoutError, socket.timeout):  # Python 3.9: not an alias yet
                    continue
        finally:
            try:
                sock.settimeout(timeout)
            except OSError:
                pass

    return sliced


class _WatchedHTTPSHandler(urllib.request.HTTPSHandler):
    def do_open(self, http_class, req, **kwargs):
        return super().do_open(_watched(http_class), req, **kwargs)


def _closed(sock):
    """Idle connection is readable: the peer has closed it (or sends something unexpected)."""
    try:
        readable, _, _ = select.select([sock], [], [], 0)
    except (OSError, ValueError):
        return True
    return bool(readable)


class _ConnectionPool:
    """Idle connections of one account (at most ``MAX_IDLE``, each for at most ``IDLE_S``)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.idle = []  # (host, connection, since)
        self.closed = False

    def take(self, host):
        while True:
            with self.lock:
                index = next((i for i in range(len(self.idle) - 1, -1, -1) if self.idle[i][0] == host), None)
                if index is None:
                    return None
                _, connection, since = self.idle.pop(index)
            sock = connection.sock
            if sock is not None and monotonic() - since <= IDLE_S and not _closed(sock):
                return connection
            connection.close()

    def give(self, host, connection):
        current = getattr(connection.sock, '_current_watch', None)
        if current is not None:
            current.watch = None
        owner, connection.owner = getattr(connection, 'owner', None), None
        if owner is not None:
            owner.detach(connection.sock)
        with self.lock:
            if not self.closed and len(self.idle) < MAX_IDLE:
                self.idle.append((host, connection, monotonic()))
                return
        connection.close()

    def close(self):
        with self.lock:
            idle, self.idle = self.idle, []
        for _, connection, _ in idle:
            connection.close()
        return len(idle)


_pools = {}
_pools_lock = threading.Lock()


def _pool(key):
    with _pools_lock:
        pool = _pools.get(key)
        if pool is None:
            pool = _pools[key] = _ConnectionPool()
        return pool


def close_connections():
    """When the app closes: close all kept connections."""
    with _pools_lock:
        pools = tuple(_pools.values())
    return sum(pool.close() for pool in pools)


class _PooledResponse(http.client.HTTPResponse):
    """Returns the connection to the pool on close if the response was read completely and it may stay open."""

    pool = connection = host = None

    def close(self):
        complete = self.fp is None and not self.will_close
        super().close()
        pool, connection, self.pool, self.connection = self.pool, self.connection, None, None
        if connection is None:
            return
        if complete and connection.sock is not None:
            pool.give(self.host, connection)
        else:
            connection.close()


class _PooledHTTPSHandler(_WatchedHTTPSHandler):
    """HTTPS with kept connections per account. Through a proxy each request opens a new one."""

    def __init__(self, context, pool):
        super().__init__(context=context)
        self.pool = pool

    def _connection(self, req, watch):
        """A kept connection to the host of the request or a new one that is not connected yet."""
        connection = self.pool.take(req.host)
        if connection is None:
            connection = _watched(CONNECTION_CLASS)(req.host, timeout=req.timeout, context=self._context)
            connection.response_class = _PooledResponse
            return connection, False
        connection.timeout = req.timeout
        connection.sock.settimeout(req.timeout)
        current = getattr(connection.sock, '_current_watch', None)
        if current is not None:
            current.watch = watch
        if watch is not None:
            watch.attach(connection.sock)
        return connection, True

    @staticmethod
    def _send_again(cause, sending, watch):
        """Whether a request that failed on a kept connection goes out once more on a new one."""
        if watch is not None and watch.aborted:
            return False
        if sending and _not_sent(cause):
            event('nas_connection', state='stale', attempt=0, not_sent=True)
            return True  # nothing sent: this holds for every request
        if isinstance(cause, _STALE) and watch is not None and watch.repeatable:
            event('nas_connection', state='stale', attempt=0)
            return True  # already closed on reuse
        return False

    def https_open(self, req):
        if req._tunnel_host or not req.host:
            return super().https_open(req)
        headers = dict(req.unredirected_hdrs)
        headers.update(req.headers)
        headers['Connection'] = 'keep-alive'
        headers = {name.title(): value for name, value in headers.items()}
        watch = _ABORT.get()
        for attempt in (0, 1):
            started = perf_counter()
            connection, reused = self._connection(req, watch)
            sending = False
            try:
                try:
                    if not reused:
                        connection.connect()
                    connected = perf_counter()
                    sending = True
                    connection.request(req.get_method(), req.selector, req.data, headers)
                    sending = False
                except OSError as error:
                    raise urllib.error.URLError(error)
                response = connection.getresponse()
            except BaseException as error:
                connection.close()
                if attempt == 0 and reused and self._send_again(getattr(error, 'reason', error), sending, watch):
                    continue
                raise
            latency = round((connected - started) * 1000, 1)
            event('nas_connection', state='reused' if reused else 'new', attempt=attempt, latency_ms=latency)
            if watch is not None:
                watch.connection = dict(kind='reused' if reused else 'new', setup_ms=latency,
                                        **({'sent_again': True} if attempt else {}))
            connection.owner = watch
            response.pool, response.connection, response.host = self.pool, connection, req.host
            response.url = req.get_full_url()
            response.msg = response.reason
            return response


class _NasRequestSlots:
    def __init__(self):
        self.changed = threading.Condition()
        self.active = 0
        self.background = 0
        self.waiting_pages = 0
        self.started = 0

    def snapshot(self):
        with self.changed:
            return self.active, self.started

    def acquire(self, page, cancelled):
        with self.changed:
            self.waiting_pages += page
            waited_since = None
            try:
                while True:
                    if cancelled is not None and cancelled.is_set():
                        return waited_since, False
                    if self.active < 4 and (page or (self.background < 3 and not self.waiting_pages)):
                        self.active += 1
                        self.background += not page
                        self.started += 1
                        return waited_since, True
                    if waited_since is None:
                        waited_since = perf_counter()
                    self.changed.wait(timeout=.1 if cancelled is not None else None)
            finally:
                self.waiting_pages -= page
                if page and not self.waiting_pages:
                    self.changed.notify_all()

    def release(self, page):
        with self.changed:
            self.active -= 1
            self.background -= not page
            self.changed.notify_all()


def nas_request_slots(url):
    host = urllib.parse.urlsplit(url).hostname.rstrip('.')
    with _nas_slots_lock:
        slots = _nas_slots.get(host)
        if slots is None:
            slots = _NasRequestSlots()
            _nas_slots[host] = slots
        return slots


def _tls_context(ca_bundle):
    key = os.path.normcase(os.path.abspath(ca_bundle)) if ca_bundle else None
    revision = None
    if key is not None:
        info = os.stat(key)
        revision = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    # configure_https can replace SSLContext with the OS trust-store implementation.
    signature = ssl.SSLContext, revision
    with _tls_lock:
        cached = _tls_contexts.get(key)
        if cached is None or cached[0] != signature:
            cached = (signature, ssl.create_default_context(cafile=ca_bundle or None))
            _tls_contexts[key] = cached
        return cached[1]


def normalize_url(url: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        port = parsed.port
    except (ValueError, AttributeError):
        raise ConfigurationError(lambda: TransportTexts.tr("The DSM address is invalid.")) from None
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or any(c.isspace() or ord(c) < 32 for c in url)
        or "\\" in url
        or (port is not None and not 1 <= port <= 65535)
        or any(part in (".", "..") for part in parsed.path.split("/"))
    ):
        # Translated when shown: the check also runs in worker threads.
        raise ConfigurationError(lambda: TransportTexts.tr(
            "Enter an HTTPS DSM address without credentials, query or fragment."))
    host = parsed.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    return f"https://{host}{':' + str(port) if port else ''}{parsed.path.rstrip('/')}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise TransportError(
            lambda: TransportTexts.tr("DSM redirects the request. Configure the direct HTTPS address.")
        )


class HttpsTransport:
    MAX_RESPONSE_BYTES = 4 * 1024 * 1024

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 8,
        ca_bundle: str | None = None,
        count_timeout: float = 60,
        account: str = "",
    ):
        self.base_url = normalize_url(base_url)
        self._request_slots = nas_request_slots(self.base_url)
        if not 1 <= timeout <= 30:
            raise ConfigurationError(
                lambda: TransportTexts.tr("The network timeout must be between 1 and 30 seconds.")
            )
        if not 1 <= count_timeout <= 120:
            raise ConfigurationError(
                lambda: TransportTexts.tr("The count timeout must be between 1 and 120 seconds.")
            )
        self.count_timeout = count_timeout
        self.timeout = timeout
        try:
            context = _tls_context(ca_bundle)
        except (OSError, ssl.SSLError):
            raise ConfigurationError(
                lambda: TransportTexts.tr("The configured CA certificate file cannot be loaded.")
            ) from None
        # Kept connections per account, shared by all transports (``service.client()`` builds a new one
        # for each operation).
        self.pool_key = (self.base_url, os.path.normcase(os.path.abspath(ca_bundle)) if ca_bundle else None, account)
        self._opener = urllib.request.build_opener(
            _PooledHTTPSHandler(context, _pool(self.pool_key)), _NoRedirect()
        )

    @contextmanager
    def request_slot(self, cancelled):
        kind, search_cancelled = request_context()
        if cancelled is None:
            cancelled = search_cancelled
        slots = self._request_slots
        page = kind == 'Page'
        waited_since, acquired = slots.acquire(page, cancelled)
        try:
            if waited_since is not None:
                event("nas_slot_wait", elapsed_ms=round((perf_counter() - waited_since) * 1000, 1),
                      cancelled=not acquired)
            if not acquired or (cancelled is not None and cancelled.is_set()):
                raise UserCancelled()
            yield
        finally:
            if acquired:
                slots.release(page)

    @contextmanager
    def response(self, parameters, accept="application/octet-stream", *, headers=None, cancelled=None,
                 reading=True):
        self.last_http_status = None
        self.last_tls_verified = None
        self.last_connection = None
        body = urllib.parse.urlencode(parameters, encoding="utf-8").encode("ascii")
        path = getattr(self, "api_paths", {}).get(parameters.get("api"), "entry.cgi")
        if (
            not isinstance(path, str)
            or not re.fullmatch(r"[A-Za-z0-9_/.-]+\.cgi", path)
            or path.startswith("/")
            or ".." in path
        ):
            raise ConfigurationError(lambda: TransportTexts.tr("Invalid API endpoint."))
        request = urllib.request.Request(
            self.base_url + "/webapi/" + path,
            data=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "Accept": accept,
                **(headers or {}),
            },
            method="POST",
        )
        timeout = (
            self.count_timeout
            if parameters.get("api") == "SYNO.Finder.FileIndexing.Indicate"
            else self.timeout
        )
        repeatable = parameters.get("method") in READ_METHODS and parameters.get("api") != "SYNO.API.Auth"
        watch = _AbortWatch(cancelled if cancelled is not None else request_context()[1], reading, repeatable)
        try:
            with self.request_slot(cancelled), self._open(request, timeout, watch) as response:
                self.last_http_status = getattr(response, "status", 200)
                self.last_tls_verified = True
                self.last_connection = watch.connection
                yield response
        except urllib.error.HTTPError as exc:
            if watch.aborted:
                exc.close()
                raise UserCancelled() from None
            code = exc.code
            self.last_http_status = code
            event("http_error", code=code)
            exc.close()
            raise TransportError(
                #: %1: code
                deferred(lambda: TransportTexts.tr("DSM answers with HTTP %1."), code),
                retryable=code in (502, 503, 504),
                kind="http",
                status=code,
            ) from None
        except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
            if watch.aborted:
                # Closed because of the cancel; not a connection error.
                event("request_aborted", kind=str(parameters.get("api", ""))[:80])
                raise UserCancelled() from None
            self._connection_failure(getattr(exc, "reason", exc) if isinstance(exc, urllib.error.URLError) else exc,
                                     timeout)
        finally:
            watch.done()

    def _open(self, request, timeout, watch):
        token = _ABORT.set(watch)
        try:
            return self._opener.open(request, timeout=timeout)
        finally:
            _ABORT.reset(token)

    def _read(self, parameters, limit, accept):
        with self.response(parameters, accept) as response:
            raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ProtocolError(lambda: TransportTexts.tr("The DSM response exceeds the size limit."))
        return raw

    def read_prefix(self, parameters, *, max_bytes, cancelled):
        """Accept a verified byte range and close a full-body reply before reading it."""
        if cancelled.is_set():
            raise UserCancelled()
        headers = {"Range": f"bytes=0-{max_bytes - 1}", "Accept-Encoding": "identity"}
        with self.response(parameters, headers=headers, cancelled=cancelled) as response:
            if self.last_http_status != 206 or response.headers.get("Content-Encoding", "identity").lower() != "identity":
                return None
            value = response.headers.get("Content-Range", "")
            match = re.fullmatch(r"bytes 0-([0-9]{1,20})/([0-9]{1,20})", value, flags=re.ASCII)
            if match is None:
                return None
            end, total = map(int, match.groups())
            expected = min(max_bytes, total)
            if end + 1 != expected:
                return None
            data = response.read(expected + 1)
            if cancelled.is_set():
                raise UserCancelled()
            if len(data) == expected:
                return data, total
            return None

    def stream(self, parameters, *, max_bytes, cancelled):
        from ..transfer_progress import report
        with self.response(parameters, cancelled=cancelled, reading=False) as response:
            self.download_has_filename = bool(response.headers.get("Content-Disposition"))
            declared = response.headers.get("Content-Length")
            try:
                declared = int(declared) if declared is not None else None
            except (ValueError, TypeError):
                raise ProtocolError(lambda: TransportTexts.tr("Invalid download length.")) from None
            if declared is not None and (declared < 0 or declared > max_bytes):
                raise ConfigurationError(lambda: TransportTexts.tr("The file exceeds the download limit."))
            count = 0
            report("downloading", 0, declared)
            # HTTPResponse.read(n) can wait for n bytes while a slow peer keeps
            # trickling data. read1 exposes received bytes after one socket read,
            # allowing accurate progress and cancellation between small arrivals.
            reader = response.read1 if isinstance(response, http.client.HTTPResponse) else response.read
            while True:
                if cancelled.is_set():
                    raise UserCancelled()
                block = reader(min(65536, max_bytes - count + 1))
                if not block:
                    break
                count += len(block)
                if count > max_bytes:
                    raise ConfigurationError(lambda: TransportTexts.tr("The file exceeds the download limit."))
                report("downloading", count, declared)
                yield block
            if cancelled.is_set():
                raise UserCancelled()
            if declared is not None and count != declared:
                raise ProtocolError(lambda: TransportTexts.tr("The file was not transferred completely."))

    @staticmethod
    def _connection_failure(reason, timeout):
        kind = (
            "timeout"
            # Python 3.9: socket.timeout is not yet an alias of TimeoutError.
            if isinstance(reason, (TimeoutError, socket.timeout))
            else "tls" if isinstance(reason, ssl.SSLError) else "network"
        )
        event(
            "connection_error",
            kind=kind,
            exception=type(reason).__name__,
            timeout_seconds=timeout,
        )
        message = {
            #: %1: timeout in seconds
            "timeout": one_second_timeout if timeout == 1 else deferred(
                lambda: TransportTexts.tr("Timeout of the DSM request (timeout: %1 seconds)."),
                format(timeout, "g")),
            "tls": lambda: TransportTexts.tr("The TLS certificate or the secure DSM connection is invalid."),
            "network": lambda: TransportTexts.tr("The DSM connection was interrupted or could not be established."),
        }[kind]
        raise TransportError(message, retryable=kind != "tls", kind=kind) from None

    def post_binary(self, parameters, *, max_bytes=8 * 1024 * 1024):
        return self._read(parameters, max_bytes, "image/*, application/json")

    def post(self, parameters: dict[str, str]) -> dict:
        raw = self._read(parameters, self.MAX_RESPONSE_BYTES, "application/json")
        try:
            result = json.loads(raw.decode("utf-8"))
        except (UnicodeError, ValueError):
            raise ProtocolError(
                lambda: TransportTexts.tr("DSM did not return a valid UTF-8 JSON response.")
            ) from None
        if not isinstance(result, dict):
            raise ProtocolError(lambda: TransportTexts.tr("The DSM response must be a JSON object."))
        return result
