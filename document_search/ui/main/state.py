"""Typed workflow data and explicit compatibility service references."""
from __future__ import annotations
from dataclasses import dataclass,field
from enum import Enum
from typing import Any, TYPE_CHECKING, Literal, TypedDict
from ...search.result_filters import ResultFilters

class Unset(Enum):
    VALUE = 'unset'

UNSET = Unset.VALUE

if TYPE_CHECKING:
    from ...search.nas_query import NasQuery
    from ...search.service import SearchResults
    from ...search.counts import NativeCounts
    from ...search.expansion import SearchVariant
    from ..workspace_window import WorkspaceDialog
    from ..download_history import DownloadHistory
    from ..activity import UiActivity
    from ..batch_actions import BatchActions
    from ..drive_controller import DriveController
    from ..file_actions import FileActions
    from ..open_preview import OpenPreviewRefresh
    from ..tooltip_policy import ResultTooltipPolicy
    from ..selection_keeper import SelectionKeeper
    from ..storage_controller import StorageController
    from ..storage_refresh import StorageRefresh
    from ..tiles import TileController
    from ..tool_updates import ToolUpdates
    from ..transfers import Downloads




class FirstSearchRequest(TypedDict):
    query: NasQuery
    size: int
    query_id: str
    serial: int
    offset: int
    directories_first: bool


def optional(value,name,default=None):
    result=getattr(value,name,UNSET)
    return default if result is UNSET else result


def defined(value,name):
    return getattr(value,name,UNSET) is not UNSET


@dataclass
class FilterState:
    directory_id: int | None = None
    facet_id: int | None = None
    facet_revision: int = 0
    pending_filters: ResultFilters = field(default_factory=ResultFilters)


@dataclass
class QueryState:
    _history_pending_identity: str | None | Unset = UNSET
    active_saved_name: str | None | Unset = UNSET
    active_saved_snapshot: tuple[NasQuery, ResultFilters] | None | Unset = UNSET
    corrections: list[str] | Unset = UNSET
    history_drive_shared: bool | None = None
    history_filters_pending: bool | Unset = UNSET


@dataclass
class PreviewState:
    highlight_id: int | None = None
    preview_dialog: WorkspaceDialog | None = None
    preview_id: int | None = None
    preview_name: str = ''
    preview_position: Literal['right', 'bottom'] | Unset = UNSET
    preview_target: tuple[str, str, str] | Unset = UNSET


@dataclass
class SearchProgress:
    last_successful_at: float | None = None
    saved_count_recorded: bool = False
    excluded_variants: set[int] = field(default_factory=set)
    confirm_id: int | None | Unset = UNSET
    count_error: str = ''
    count_canceled: bool = False
    count_id: int | None = None
    count_resume: tuple[int, int] | None = None
    count_state: Literal['not_requested', 'unavailable', 'pending', 'confirmed'] = 'not_requested'
    empty_probe: tuple[int, int] | None = None
    end_state: Literal['not_observed', 'observed', 'checking'] = 'not_observed'
    expansion_limited: bool = False
    expansion_waiting: bool = False
    fetch_id: int | None = None
    fetch_offset: int | None = None
    first_search_request: FirstSearchRequest | Unset = UNSET
    first_visible_page_at: float | None = None
    keyword: str | Unset = UNSET
    last_results: SearchResults | None = None
    loading: bool = False
    native_counts: NativeCounts | None = None
    original_total: int = 0
    paused: bool = False
    photos_id: int | None = None
    photos_status: str = ''
    photos_outcome: str = ''
    prefetch_pending: bool = False
    query_context_id: str | Unset = UNSET
    query_context_serial: int | Unset = UNSET
    query_filters: NasQuery | Unset = UNSET
    query_generation: int = 0
    reported_total: int | None = None
    search_aborted: bool = False
    load_halted: bool = False  # canceled while more results were loading (loaded results stay)
    # Results of the current loading step (main search, terms, all accounts), step complete, estimated memory
    # per search start, end caused by memory or the NAS (number of results of the source).
    step_loaded: int = 0
    step_done: bool = False
    memory: Any = None
    memory_full: bool = False
    nas_end: int | None = None
    search_mode: str | Unset = UNSET
    fetched_variants: set[int] = field(default_factory=set)
    search_variants: tuple[SearchVariant, ...] = ()
    seen_batches: set[tuple[int, frozenset[tuple[str, str, str]]]] = field(default_factory=set)
    seen_hits: set[tuple[int, str, str, str]] = field(default_factory=set)
    server_warning: bool = False
    stalled_offset: int | None = None
    universal_error: str = ''
    variant_count: int = 0
    variant_index: int = 0

    def forget_results(self):
        """Counts and position of the previous search; its result list is cleared separately."""
        self.stalled_offset = None
        self.server_warning = False
        self.native_counts = None
        self.count_id = None
        self.count_state = 'not_requested'
        self.count_error = ''
        self.count_canceled = False
        self.count_resume = None
        self.end_state = 'not_observed'
        self.empty_probe = None
        self.last_results = None


@dataclass
class ResultState:
    download_history: DownloadHistory | None | Unset = UNSET


@dataclass
class LegacyServices:
    activity: UiActivity | Unset = UNSET
    batch: BatchActions | Unset = UNSET
    drive: DriveController | Unset = UNSET
    files: FileActions | Unset = UNSET
    open_preview: OpenPreviewRefresh | Unset = UNSET
    result_tooltips: ResultTooltipPolicy | Unset = UNSET
    selection_keeper: SelectionKeeper | Unset = UNSET
    storage: StorageController | Unset = UNSET
    storage_refresh: StorageRefresh | Unset = UNSET
    tiles: TileController | Unset = UNSET
    tool_updates: ToolUpdates | Unset = UNSET
    transfers: Downloads | Unset = UNSET


