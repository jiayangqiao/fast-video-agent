"""Bounded, redacted request logs with optional local JSONL persistence."""
import json
import os
import re
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any

_SECRET = re.compile(r"token|secret|password|api.?key|authorization|cookie|credential", re.I)
_INLINE_SECRET = re.compile(r"(?i)(bearer\s+)[\w.\-]+|(?:sk-[\w\-]{8,})")


def redact(value: Any, max_length: int = 1000) -> Any:
    if isinstance(value, dict):
        return {str(key): "[REDACTED]" if _SECRET.search(str(key)) else redact(item, max_length)
                for key, item in list(value.items())[:100]}
    if isinstance(value, (list, tuple)):
        return [redact(item, max_length) for item in value[:100]]
    if isinstance(value, str):
        value = _INLINE_SECRET.sub("[REDACTED]", value)
        if value.startswith("data:") and ";base64," in value:
            return "[BINARY DATA]"
        return value if len(value) <= max_length else value[:max_length] + "…[truncated]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return f"<{type(value).__name__}>"


class RequestLogger:
    def __init__(self, path: str | Path | None = None, capacity: int = 10000, debug: bool = False):
        if capacity < 1:
            raise ValueError("Log capacity must be positive.")
        self.path = Path(path) if path else None
        self.records: deque[dict] = deque(maxlen=capacity)
        self.debug = debug
        self._lock = RLock()
        if self.path and self.path.is_file():
            # Read a bounded tail, discarding a partial first JSONL record.
            with self.path.open("rb") as file:
                file.seek(0, os.SEEK_END)
                offset = max(0, file.tell() - min(capacity * 4096, 16 * 1024 * 1024))
                file.seek(offset)
                if offset:
                    file.readline()
                for line in file:
                    try:
                        record = json.loads(line)
                        if isinstance(record, dict) and "timestamp" in record:
                            self.records.append(redact(record))
                    except (ValueError, UnicodeDecodeError):
                        continue  # A crash may leave a partial final record.

    def write(self, **record: Any) -> dict:
        record.setdefault("timestamp", datetime.now(timezone.utc).isoformat())
        if not self.debug:
            for field in ("inputs", "outputs", "prompt", "messages", "result"):
                record.pop(field, None)
        safe = redact(record)
        with self._lock:
            self.records.append(safe)
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as file:
                    file.write(json.dumps(safe, ensure_ascii=False) + "\n")
        return safe

    def search(self, request_id: str | None = None, text: str | None = None,
               start: str | None = None, end: str | None = None, limit: int = 100) -> list[dict]:
        if not 1 <= limit <= 1000:
            raise ValueError("Log search limit must be between 1 and 1000.")
        def timestamp(value: str) -> datetime:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        start_dt, end_dt = timestamp(start) if start else None, timestamp(end) if end else None
        if start_dt and end_dt and start_dt > end_dt:
            raise ValueError("Log search start must not exceed end.")
        with self._lock:
            records = list(self.records)
        result = []
        for record in reversed(records):
            if request_id and record.get("request_id") != request_id:
                continue
            if text and text.casefold() not in json.dumps(record, ensure_ascii=False).casefold():
                continue
            when = timestamp(record["timestamp"])
            if start_dt and when < start_dt or end_dt and when > end_dt:
                continue
            result.append(dict(record))
            if len(result) == limit:
                break
        return result


Logger = RequestLogger
