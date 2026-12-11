"""Read documented Windows sync-root registrations and mapped drives; no private DBs."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
from ..errors import ConfigurationError


@dataclass(frozen=True)
class LocalLocation:
    path: str
    kind: str
    source: str
    remote: str = ''
    share_prefix: str = ''


def discover():
    """Compatibility entry point: automatic Windows discovery was retired in 21i."""
    return ()
