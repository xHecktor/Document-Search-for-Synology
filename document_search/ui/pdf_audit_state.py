"""Mutable data shared by the PDF workflow steps."""
from __future__ import annotations
from typing import TYPE_CHECKING
from dataclasses import dataclass, field
from datetime import datetime
from ..config.settings import Config

if TYPE_CHECKING:
    from .pdf_audit_workers import AuditThread, OcrThread, RestoreThread

@dataclass
class AuditState:
    worker: AuditThread | OcrThread | RestoreThread | None = None
    closing: bool = False
    config: Config | None = None
    last_check_at: datetime | str | None = None
    source_skipped: int = 0
    source_smb: frozenset[str] = frozenset()
    source_accounts: dict = field(default_factory=dict)
    _direct_files: bool = False
    _results_presented: bool = False
    _mark_drag: bool = False
