from __future__ import annotations

import json
import sys
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from typing import Any

from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, PyMongoError, ServerSelectionTimeoutError

from .models import ConversionResult


class TelemetryLogger:
    """Writes conversion telemetry without coupling database failures to jobs."""

    def __init__(
        self,
        mongo_uri: str = "mongodb://localhost:27017/",
        database_name: str = "MediaCoreDB",
        collection_name: str = "conversion_logs",
        fallback_path: Path | None = None,
    ) -> None:
        self.mongo_uri = mongo_uri
        self.database_name = database_name
        self.collection_name = collection_name
        self.fallback_path = fallback_path or Path("logs") / "conversion_logs.jsonl"
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="telemetry")
        self._client: MongoClient | None = None
        self._mongo_available: bool | None = None
        self._last_failure = 0.0
        self._retry_after_seconds = 15.0
        self._lock = Lock()

    def log_async(self, result: ConversionResult) -> Future:
        return self._executor.submit(self._log_result, result)

    def fetch_recent_async(self, limit: int = 100) -> Future:
        return self._executor.submit(self._fetch_recent, limit)

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
        if self._client is not None:
            self._client.close()

    def _connect(self) -> MongoClient | None:
        with self._lock:
            if self._mongo_available is False and time.monotonic() - self._last_failure < self._retry_after_seconds:
                return None
            if self._client is not None:
                return self._client

            try:
                client = MongoClient(self.mongo_uri, serverSelectionTimeoutMS=900, connectTimeoutMS=900)
                client.admin.command("ping")
            except (ConnectionFailure, ServerSelectionTimeoutError, PyMongoError, OSError):
                self._mongo_available = False
                self._last_failure = time.monotonic()
                return None

            self._client = client
            self._mongo_available = True
            return client

    def _collection(self):
        client = self._connect()
        if client is None:
            return None
        return client[self.database_name][self.collection_name]

    def _log_result(self, result: ConversionResult) -> None:
        document = result.to_mongo_document()
        collection = self._collection()
        if collection is not None:
            try:
                collection.insert_one(document)
                return
            except (ConnectionFailure, ServerSelectionTimeoutError, PyMongoError, OSError):
                self._mongo_available = False
                self._last_failure = time.monotonic()

        self._write_fallback(document)

    def _fetch_recent(self, limit: int) -> list[dict[str, Any]]:
        collection = self._collection()
        if collection is None:
            return self._read_fallback(limit)

        try:
            cursor = collection.find({}, {"_id": 0}).sort("timestamp", -1).limit(limit)
            return list(cursor)
        except (ConnectionFailure, ServerSelectionTimeoutError, PyMongoError, OSError):
            self._mongo_available = False
            self._last_failure = time.monotonic()
            return self._read_fallback(limit)

    def _write_fallback(self, document: dict[str, Any]) -> None:
        line = json.dumps(document, ensure_ascii=False, default=str)
        try:
            self.fallback_path.parent.mkdir(parents=True, exist_ok=True)
            with self.fallback_path.open("a", encoding="utf-8") as handle:
                handle.write(f"{line}\n")
        except OSError:
            print(line, file=sys.stdout, flush=True)

    def _read_fallback(self, limit: int) -> list[dict[str, Any]]:
        try:
            if not self.fallback_path.exists():
                return []
            lines = self.fallback_path.read_text(encoding="utf-8").splitlines()[-limit:]
        except OSError:
            return []

        records: list[dict[str, Any]] = []
        for line in reversed(lines):
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return records
