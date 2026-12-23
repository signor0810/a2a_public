"""Where the verifiers may write. Nothing is written next to this code (it runs from a read-only snapshot)."""
from __future__ import annotations

import os
from pathlib import Path


def cache_dir(explicit: str | Path | None = None) -> Path:
    """--cache-dir / argument > TRAVEL_CACHE_DIR > ./work/.cache (a run's own work folder)."""
    return Path(explicit or os.environ.get("TRAVEL_CACHE_DIR") or "work/.cache")
