"""Frontend configuration.

Design reference (insert / open in browser when iterating on visuals):
https://www.figma.com/make/kMwabtkHT2Ik5pMrUesCNw/Design-Premium-AI-Furniture-UI?fullscreen=1&t=0geU9tEnH2phRuhn-1
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class FrontendSettings:
    backend_url: str = "http://localhost:8000"
    request_timeout_seconds: float = 300.0
    connect_timeout_seconds: float = 10.0
    # Design reference URL (Phase 4)
    design_url: str = (
        "https://www.figma.com/make/kMwabtkHT2Ik5pMrUesCNw/"
        "Design-Premium-AI-Furniture-UI?fullscreen=1&t=0geU9tEnH2phRuhn-1"
    )


def get_settings() -> FrontendSettings:
    return FrontendSettings(
        backend_url=os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/"),
        request_timeout_seconds=float(os.getenv("REQUEST_TIMEOUT_SECONDS", "300")),
        connect_timeout_seconds=float(os.getenv("CONNECT_TIMEOUT_SECONDS", "10")),
    )
