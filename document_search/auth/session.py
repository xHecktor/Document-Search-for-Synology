from dataclasses import dataclass, field


@dataclass(frozen=True)
class Session:
    sid: str = field(repr=False)
    expires_at: float
    server_managed: bool = False
