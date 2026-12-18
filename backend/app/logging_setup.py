"""Structured-ish logging. Document contents, tokens and passwords are never logged."""
from __future__ import annotations

import logging
import os
import sys


def configure_logging() -> None:
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    root = logging.getLogger()
    if any(getattr(h, "_pd", False) for h in root.handlers):
        return
    h = logging.StreamHandler(sys.stdout)
    h._pd = True  # type: ignore[attr-defined]
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root.addHandler(h)
    root.setLevel(level)
    for noisy in ("httpx", "urllib3", "fastembed", "onnxruntime", "RapidOCR", "multipart"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
