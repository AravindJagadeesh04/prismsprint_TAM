"""Prism TAM Sizer - transparent, reproducible Total Addressable Market estimates."""
import os
from pathlib import Path

__version__ = "0.1.0"


def _load_dotenv() -> None:
    """Minimal .env loader (no extra dependency). Real env vars take precedence."""
    f = Path(__file__).resolve().parents[1] / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip())


_load_dotenv()
