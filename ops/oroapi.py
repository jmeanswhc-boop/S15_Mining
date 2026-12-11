"""Polite, resumable client for the public ORO API (no auth needed).

Rules baked in (from the brief):
  * <= 1 request/second, process-wide (MIN_INTERVAL = 1.05 s)
  * honour Retry-After on 429/503 (and back off on other transient errors)
  * only public GETs, plus the public artifact download-url POST
  * every response is stored raw (zlib-compressed) in data/raw_cache.sqlite
    (WAL mode, so analysis can read while a collector runs); data/sn15.duckdb
    holds the parsed tables and is only locked during short parse passes.
"""
from __future__ import annotations

import json
import random
import sqlite3
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import httpx

BASE_URL = "https://api.oroagents.com"
MIN_INTERVAL = 1.8           # seconds between requests (<= 1 req/s; the API 429s above ~30-40 req/min)
MAX_RETRIES = 6
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DB_PATH = DATA / "sn15.duckdb"
RAW_PATH = DATA / "raw_cache.sqlite"
UA = "oro-research-client/1.0 (public API reader)"


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


class ApiError(Exception):
    def __init__(self, status: int, url: str, body: str = ""):
        super().__init__(f"HTTP {status} for {url}: {body[:200]}")
        self.status = status
        self.url = url
        self.body = body


class Budget:
    """Stops a collection run after N requests or M minutes (0 = unlimited)."""

    def __init__(self, max_requests: int = 0, max_minutes: float = 0):
        self.max_requests = max_requests
        self.deadline = time.monotonic() + max_minutes * 60 if max_minutes else None
        self.used = 0

    def exhausted(self) -> bool:
        if self.max_requests and self.used >= self.max_requests:
            return True
        return self.deadline is not None and time.monotonic() >= self.deadline


class RawStore:
    def __init__(self, path: Path = RAW_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), timeout=60)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS raw_responses (
            key TEXT PRIMARY KEY, fetched_at TEXT, status INTEGER, body BLOB)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS snapshots (
            kind TEXT, captured_at TEXT, key TEXT, body BLOB,
            PRIMARY KEY (kind, captured_at, key))""")
        self.db.commit()

    def get(self, key: str):
        r = self.db.execute(
            "SELECT status, body, fetched_at FROM raw_responses WHERE key=?", (key,)).fetchone()
        if r is None:
            return None
        status, body, fetched = r
        return status, (zlib.decompress(body).decode() if body else ""), datetime.fromisoformat(fetched)

    def put(self, key: str, status: int, body: str):
        self.db.execute("INSERT OR REPLACE INTO raw_responses VALUES (?,?,?,?)",
                        (key, iso(utcnow()), status, zlib.compress(body.encode(), 6)))
        self.db.commit()

    def put_snapshot(self, kind: str, key: str, body: str):
        self.db.execute("INSERT OR REPLACE INTO snapshots VALUES (?,?,?,?)",
                        (kind, iso(utcnow()), key, zlib.compress(body.encode(), 6)))
        self.db.commit()

    def iter_prefix(self, prefix: str):
        cur = self.db.execute(
            "SELECT key, status, body, fetched_at FROM raw_responses WHERE key LIKE ? ESCAPE '\\'",
            (prefix.replace("_", "\\_").replace("%", "\\%") + "%",))
        for key, status, body, fetched in cur:
            yield key, status, (zlib.decompress(body).decode() if body else ""), fetched

    def iter_snapshots(self, kind: str):
        cur = self.db.execute(
            "SELECT captured_at, key, body FROM snapshots WHERE kind=? ORDER BY captured_at", (kind,))
        for cap, key, body in cur:
            yield cap, key, zlib.decompress(body).decode()


class Client:
    def __init__(self, store: RawStore | None = None, base_url: str = BASE_URL,
                 budget: Budget | None = None, verbose: bool = True):
        self.store = store or RawStore()
        self.base = base_url.rstrip("/")
        self.http = httpx.Client(timeout=60.0, headers={"User-Agent": UA,
                                                        "Accept": "application/json"},
                                 follow_redirects=True)
        self._last = 0.0
        self.n_requests = 0
        self.n_cached = 0
        self.budget = budget or Budget()
        self.verbose = verbose

    # ---- http ----------------------------------------------------------
    def _throttle(self):
        wait = MIN_INTERVAL - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def _request(self, method: str, path: str, params=None, json_body=None):
        url = self.base + path
        delay = 2.0
        for _ in range(MAX_RETRIES):
            self._throttle()
            try:
                r = self.http.request(method, url, params=params, json=json_body)
            except (httpx.TransportError, httpx.TimeoutException) as e:
                if self.verbose:
                    print(f"  transport error {e!r}; retry in {delay:.0f}s", flush=True)
                time.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            self.n_requests += 1
            self.budget.used += 1
            if r.status_code in (429, 502, 503, 504):
                ra = r.headers.get("Retry-After")
                try:
                    wait = float(ra) if ra else delay
                except ValueError:
                    wait = delay
                wait = max(wait, 1.0) + random.random()
                if self.verbose:
                    print(f"  HTTP {r.status_code} on {path}; sleeping {wait:.0f}s "
                          f"(Retry-After={ra})", flush=True)
                time.sleep(wait)
                delay = min(delay * 2, 120)
                continue
            return r
        raise ApiError(0, url, "retries exhausted")

    @staticmethod
    def make_key(path: str, params: dict | None) -> str:
        key = "GET " + path
        if params:
            key += "?" + "&".join(f"{k}={params[k]}" for k in sorted(params))
        return key

    def is_cached(self, path: str, params: dict | None = None, max_age_s: float | None = None) -> bool:
        c = self.store.get(self.make_key(path, params))
        if c is None:
            return False
        if c[0] != 200 and max_age_s is None:
            return True
        return max_age_s is None or (utcnow() - c[2]).total_seconds() < max_age_s

    def get(self, path: str, params: dict | None = None, *, refresh: bool = False,
            max_age_s: float | None = None, snapshot: str | None = None):
        """GET a public endpoint -> parsed JSON, or None for 403/404 (recorded, so we
        do not re-ask until max_age_s passes; 404 without max_age is permanent).
        max_age_s=None means 'immutable once fetched'."""
        key = self.make_key(path, params)
        if not refresh:
            c = self.store.get(key)
            if c is not None:
                status, body, fetched = c
                fresh = max_age_s is None or (utcnow() - fetched).total_seconds() < max_age_s
                if status == 200 and fresh:
                    self.n_cached += 1
                    return json.loads(body)
                if status != 200 and (max_age_s is None and status == 404 or fresh and max_age_s is not None):
                    self.n_cached += 1
                    return None
        r = self._request("GET", path, params=params)
        if r.status_code == 200:
            self.store.put(key, 200, r.text)
            if snapshot:
                self.store.put_snapshot(snapshot, key, r.text)
            return r.json()
        if r.status_code in (403, 404):
            self.store.put(key, r.status_code, r.text[:2000])
            return None
        raise ApiError(r.status_code, key, r.text)

    def post(self, path: str, body: dict):
        """POST without caching (used for presigned download URLs only)."""
        r = self._request("POST", path, json_body=body)
        if r.status_code == 200:
            return r.status_code, r.json()
        try:
            return r.status_code, r.json()
        except Exception:
            return r.status_code, {"detail": r.text[:500]}

    def download(self, url: str, dest: Path) -> int:
        """Download a presigned URL (not an ORO API call, but paced the same)."""
        self._throttle()
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        n = 0
        with httpx.stream("GET", url, timeout=120.0, headers={"User-Agent": UA},
                          follow_redirects=True) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_bytes():
                    f.write(chunk)
                    n += len(chunk)
        tmp.rename(dest)
        return n


def duck(path: Path | str = DB_PATH, read_only: bool = False, wait_s: float = 120.0):
    """Open DuckDB, retrying while another process holds the write lock."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    while True:
        try:
            return duckdb.connect(str(path), read_only=read_only)
        except duckdb.IOException:
            if time.time() - t0 > wait_s:
                raise
            time.sleep(2)
