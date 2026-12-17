"""Account-scoped in-memory share inventory; discovery never creates mappings.

Share states, the note and the source of an observed prefix are keys; the storage
page translates them when it shows them (``ui.storage_mappings``):
states ``checking``, ``new``, ``not_assigned``, ``query_failed``,
``visibility_unchecked``, ``gone``; notes ``query_failed``, ``read``,
``read_home_partial``, ``read_home_failed``; source ``observed``.
"""

from dataclasses import dataclass
import time
from ..errors import SearchError, UserCancelled

# Share state keys (see the module text); the storage page translates them.
CHECKING, NEW, NOT_ASSIGNED = "checking", "new", "not_assigned"
QUERY_FAILED, VISIBILITY_UNCHECKED, GONE = "query_failed", "visibility_unchecked", "gone"


@dataclass(frozen=True)
class InventorySnapshot:
    shares: tuple
    local: tuple
    failed: bool
    physical: tuple = ()
    note: str = ""
    step: int = 0


class ShareInventory:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.scope = None
        self.snapshot = None
        self.checked = None
        self.seen = set()

    def due(self, config):
        scope = (config.dsm_url, config.username)
        return (
            scope != self.scope
            or self.checked is None
            or self.clock() - self.checked >= 300
        )

    def refresh(self, service, cancelled, observed=(), *, local_discover=None, updated=None):

        from ..diagnostics import event
        started=time.perf_counter()
        def measured(kind,begin,count=0):event('storage_scan',kind=kind,elapsed_ms=round((time.perf_counter()-begin)*1000,2),count=count)
        scope = (service.config.dsm_url, service.config.username)
        if self.scope != scope:
            self.seen.clear()
            self.snapshot = None
            self.checked = None
        self.scope = scope
        from .discovery import LocalLocation

        local = []
        for kind, mappings in (
            ("local", service.config.local_mappings),
            ("smb", service.config.smb_mappings),
        ):
            for mapping in mappings:
                if (mapping.windows_root, kind) not in {
                    (item.path, item.kind) for item in local
                }:
                    local.append(
                        LocalLocation(
                            mapping.windows_root, kind, "confirmed",share_prefix=mapping.share_prefix
                        )
                    )
        local = tuple(local)
        if cancelled.is_set():
            raise UserCancelled()
        shares = []
        physical = []
        failed = False
        home_note = ""
        home_state = "complete"
        def publish(step):
            if updated is not None and not cancelled.is_set():
                updated(InventorySnapshot(tuple(dict(item,status=CHECKING) for item in shares),local,failed,step=step))
        publish(1)
        begin=time.perf_counter()
        try:
            shares.extend(service.locations(cancelled))
        except SearchError:
            failed = True
        finally:measured('shares',begin,len(shares))
        publish(2);begin=time.perf_counter()
        # Only actual, authorized children; Drive's virtual shared area must not
        # be synthesized as /home/sharedwithme or paired with a local directory.
        if any(item.get("path") == "/home" for item in shares):
            try:
                page = service.folders("/home", cancelled)
                shares.extend(page["folders"])
                if page["next_offset"] is not None:
                    home_state = "partial"
                    home_note = "_home_partial"
            except SearchError:
                home_state = "failed"
                home_note = "_home_failed"
        measured('home',begin,len(shares));publish(3);begin=time.perf_counter()
        try:
            for item in service.indexed_folders(cancelled):
                if item.get("path", "").startswith("/volume"):
                    physical.append(item)
                else:
                    shares.append(item)
        except SearchError:
            pass
        finally:measured('index',begin,len(physical))
        begin=time.perf_counter()
        # Observed logical prefixes remain distinct from physical index folders.
        for hit, path in observed:
            parts = hit.share_path.split("/")
            if len(parts) > 1:
                prefix = "/" + parts[1]
                if prefix not in {item.get("path") for item in shares}:
                    shares.append(
                        dict(
                            path=prefix,
                            source="observed",
                            observed=True,
                        )
                    )
        rows = []
        active = set()
        for item in shares:
            path = item.get("path", "")
            if (
                not path.startswith("/")
                or path.startswith("/volume")
                or ".." in path.split("/")
                or any(part in {"#recycle", "@eaDir"} for part in path.split("/"))
            ):
                continue
            if path in active:
                continue
            active.add(path)
            rows.append(
                dict(
                    item,
                    status=(
                        NEW if path not in self.seen else NOT_ASSIGNED
                    ),
                )
            )
        # An error is not evidence that a share has disappeared.
        if self.snapshot:
            for item in self.snapshot.shares:
                if item["path"] not in active:
                    home_child = item["path"].startswith("/home/")
                    rows.append(
                        dict(
                            item,
                            status=(
                                QUERY_FAILED
                                if failed or (home_child and home_state == "failed")
                                else VISIBILITY_UNCHECKED
                                if home_child and home_state == "partial"
                                else GONE
                            ),
                        )
                    )
        self.seen.update(active)
        if cancelled.is_set():
            raise UserCancelled()
        self.checked = self.clock()
        self.snapshot = InventorySnapshot(
            tuple(rows),
            local,
            failed,
            tuple(physical),
            "query_failed" if failed else "read" + home_note,
        )
        measured('status',begin,len(rows));measured('total',started,len(rows))
        return self.snapshot


from .share_probe import probe_share


def path_available(path,cancelled):
    """Compatibility boolean; new presentations retain the full probe result."""
    return bool(probe_share(path,cancelled))
