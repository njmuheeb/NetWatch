"""Safe JSON file helpers.

Files are written atomically (write to a temporary file in the same
directory, then rename) so a crash mid-write can never corrupt the device
store or a report. Reads never raise on corrupt or missing content.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from typing import Any, Optional

logger = logging.getLogger("netwatch.utils.json_io")


def read_json_optional(path: str, default: Any = None) -> Any:
    """Read and parse a JSON file, returning ``default`` on any failure."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as exc:
        logger.debug("Could not read JSON file %s: %s", path, exc)
        return default


def atomic_write_json(path: str, data: Any) -> bool:
    """Atomically write ``data`` to ``path`` as pretty JSON. Returns success."""
    directory = os.path.dirname(os.path.abspath(path))
    try:
        os.makedirs(directory, exist_ok=True)
        fd, temp_path = tempfile.mkstemp(prefix=".netwatch-", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2, default=str)
            os.replace(temp_path, path)
        except BaseException:
            try:
                os.remove(temp_path)
            except OSError:
                pass
            raise
        return True
    except OSError as exc:
        logger.warning("Could not write JSON file %s: %s", path, exc)
        return False
