"""Fixed data inputs shared by search startup, paging and presentation."""
from dataclasses import dataclass
from .runtime import Runtime
from .tasks import TaskBus
from .dialogs import Dialogs
from .state import FilterState, QueryState, SearchProgress, PreviewState, LegacyServices
from .tools import ToolState

@dataclass(frozen=True)
class SearchContext:
    runtime: Runtime
    tasks: TaskBus
    dialogs: Dialogs
    services: LegacyServices
    filter_state: FilterState
    query_state: QueryState
    search_progress: SearchProgress
    preview_state: PreviewState
    tool_state: ToolState
