"""Extract & load: download the three public sources, unchanged, into the landing zone.

The landing zone (data/landing/) stands in for S3; dbt's bronze layer reads it.

  * what:  build_sources() lists one `Source` per file.
  * where: a `LandingStore`. LocalLandingStore writes to disk; S3 would need the same 3 methods.
  * how:   get_with_retry() retries network errors, 429 and 5xx; other errors fail at once.
  * run() ties them together. HTTP client, store and sleep are passed in, so tests need no network.

A file that already exists is skipped (--force refetches). A file only appears once it is
complete and valid, and each one is recorded in _manifest.jsonl with its sha256. A failing
source does not stop the others; the run fails at the end, naming the failed sources.

    python el/extract_load.py --start 2026-01 --months 3
    python el/extract_load.py --source weather            # one source on its own (repeatable)
"""

import argparse
import calendar
import datetime as dt
import hashlib
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Protocol

import requests

TRIPS_URL = "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_{ym}.parquet"
ZONES_URL = "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv"
WEATHER_URL = "https://archive-api.open-meteo.com/v1/archive"

# One weather point for all of NYC (City Hall); a known gap, see README.
NYC_LAT, NYC_LON = 40.7128, -74.0060
WEATHER_VARS = ["temperature_2m", "precipitation", "rain", "snowfall", "wind_speed_10m", "cloud_cover", "weather_code"]

KINDS = ("trips", "zones", "weather")

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LANDING = Path(os.environ.get("LANDING_DIR", ROOT / "data" / "landing"))

log = logging.getLogger("el")

Validator = Callable[[Path], None]  # raises ValueError if the file is not valid


# --------------------------------------------------------------------------- periods


@dataclass(frozen=True)
class Month:
    year: int
    month: int

    @classmethod
    def parse(cls, s: str) -> "Month":
        y, m = s.split("-")
        return cls(int(y), int(m))

    def plus(self, n: int) -> "Month":
        idx = self.year * 12 + (self.month - 1) + n
        return Month(idx // 12, idx % 12 + 1)

    @property
    def ym(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"

    @property
    def last_day(self) -> dt.date:
        return dt.date(self.year, self.month, calendar.monthrange(self.year, self.month)[1])


# --------------------------------------------------------------------------- validators


def validate_parquet(path: Path) -> None:
    """Parquet files start and end with the magic bytes PAR1."""
    with open(path, "rb") as f:
        head = f.read(4)
        f.seek(-4, os.SEEK_END)
        tail = f.read(4)
    if head != b"PAR1" or tail != b"PAR1":
        raise ValueError(f"{path.name} is not a parquet file")


def validate_zone_csv(path: Path) -> None:
    with open(path, encoding="utf-8") as f:
        header = f.readline()
    if "LocationID" not in header:
        raise ValueError(f"{path.name} has no LocationID column (header: {header.strip()!r})")


def validate_weather_json(path: Path) -> None:
    """Open-Meteo can answer HTTP 200 with {"error": true, "reason": ...}."""
    body = json.loads(path.read_text())
    hourly = body.get("hourly") or {}
    if not hourly.get("time"):
        raise ValueError(f"{path.name} has no hourly data: {str(body)[:200]}")


# --------------------------------------------------------------------------- what to fetch


@dataclass(frozen=True)
class Source:
    """One file to land: where it comes from, where it goes, how to check it."""

    name: str
    kind: str  # one of KINDS
    url: str
    dest: str  # path inside the landing zone
    validate: Validator
    params: dict = field(default_factory=dict)


def build_sources(start: Month, months: int, kinds: Iterable[str] = KINDS) -> list[Source]:
    periods = [start.plus(i) for i in range(months)]
    trips = [
        Source(
            name=f"trips {p.ym}",
            kind="trips",
            url=TRIPS_URL.format(ym=p.ym),
            dest=f"trips/yellow_tripdata_{p.ym}.parquet",
            validate=validate_parquet,
        )
        for p in periods
    ]
    zones = [
        Source(
            name="zones",
            kind="zones",
            url=ZONES_URL,
            dest="zones/taxi_zone_lookup.csv",
            validate=validate_zone_csv,
        )
    ]
    # One weather file per month, like trips, so a month can be reloaded on its own.
    weather = [
        Source(
            name=f"weather {p.ym}",
            kind="weather",
            url=WEATHER_URL,
            dest=f"weather/open_meteo_hourly_{p.ym}.json",
            validate=validate_weather_json,
            params={
                "latitude": NYC_LAT,
                "longitude": NYC_LON,
                "start_date": f"{p.ym}-01",
                "end_date": p.last_day.isoformat(),
                "hourly": ",".join(WEATHER_VARS),
                "timezone": "America/New_York",
            },
        )
        for p in periods
    ]
    return [s for s in trips + zones + weather if s.kind in kinds]


# --------------------------------------------------------------------------- where it goes


class LandingStore(Protocol):
    def exists(self, dest: str) -> bool: ...
    def write(self, dest: str, chunks: Iterable[bytes], validate: Validator) -> dict: ...
    def append_manifest(self, entry: dict) -> None: ...


class LocalLandingStore:
    """Landing zone on the local filesystem."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def exists(self, dest: str) -> bool:
        return (self.root / dest).exists()

    def write(self, dest: str, chunks: Iterable[bytes], validate: Validator) -> dict:
        """Write to a .part file, validate it, then rename, so no one sees a partial or invalid file."""
        target = self.root / dest
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_suffix(target.suffix + ".part")
        sha, size = hashlib.sha256(), 0
        try:
            with open(part, "wb") as f:
                for chunk in chunks:
                    f.write(chunk)
                    sha.update(chunk)
                    size += len(chunk)
            if size == 0:
                raise ValueError(f"empty response for {dest}")
            validate(part)
            part.replace(target)  # atomic rename on POSIX
        finally:
            part.unlink(missing_ok=True)
        return {"path": dest, "bytes": size, "sha256": sha.hexdigest()}

    def append_manifest(self, entry: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with open(self.root / "_manifest.jsonl", "a") as f:
            f.write(json.dumps(entry) + "\n")


# --------------------------------------------------------------------------- how to fetch


class LandingError(Exception):
    """One or more sources failed to land."""


def _is_retryable(e: Exception) -> bool:
    if isinstance(e, requests.HTTPError) and e.response is not None:
        code = e.response.status_code
        return code == 429 or code >= 500
    return isinstance(e, (requests.ConnectionError, requests.Timeout))


def get_with_retry(
    http: requests.Session,
    url: str,
    *,
    params: dict | None = None,
    attempts: int = 5,
    sleep: Callable[[float], None] = time.sleep,
) -> requests.Response:
    """GET with exponential backoff (2, 4, 8, ... s) on network errors, 429 and 5xx."""
    for i in range(1, attempts + 1):
        try:
            r = http.get(url, params=params, stream=True, timeout=(10, 120))
            r.raise_for_status()
            return r
        except Exception as e:  # classified by _is_retryable
            if not _is_retryable(e) or i == attempts:
                raise
            wait = 2**i
            log.warning("attempt %d/%d failed (%s); retrying in %ds", i, attempts, e, wait)
            sleep(wait)


# --------------------------------------------------------------------------- wiring


def land(
    source: Source,
    *,
    http: requests.Session,
    store: LandingStore,
    force: bool = False,
    sleep: Callable[[float], None] = time.sleep,
) -> dict | None:
    """Fetch one source into the store. Returns its manifest entry, or None if skipped."""
    if store.exists(source.dest) and not force:
        log.info("skip   %s (exists)", source.dest)
        return None
    log.info("fetch  %s", source.dest)
    r = get_with_retry(http, source.url, params=source.params, sleep=sleep)
    landed = store.write(source.dest, r.iter_content(chunk_size=1 << 20), source.validate)
    return {**landed, "url": r.url, "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}


def run(
    sources: list[Source],
    *,
    http: requests.Session,
    store: LandingStore,
    force: bool = False,
    sleep: Callable[[float], None] = time.sleep,
) -> list[dict]:
    """Land every source; returns the manifest entries of the files fetched.

    A failing source is logged and the rest still run; LandingError at the end names
    the failures. Each entry is recorded as soon as its file lands, because a rerun
    skips files that already exist.
    """
    fetched, failed = [], []
    for source in sources:
        try:
            entry = land(source, http=http, store=store, force=force, sleep=sleep)
        except Exception as e:  # one bad source must not block the others
            log.error("failed %s: %s", source.dest, e)
            failed.append(source.name)
            continue
        if entry:
            store.append_manifest(entry)
            fetched.append(entry)
    skipped = len(sources) - len(fetched) - len(failed)
    log.info("done: %d fetched, %d skipped, %d failed", len(fetched), skipped, len(failed))
    if failed:
        raise LandingError(f"failed: {', '.join(failed)}")
    return fetched


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default="2026-01", help="first month, YYYY-MM")
    ap.add_argument("--months", type=int, default=3)
    ap.add_argument("--source", choices=KINDS, action="append", help="only this source; repeatable (default: all)")
    ap.add_argument("--force", action="store_true", help="re-download files that already exist")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sources = build_sources(Month.parse(args.start), args.months, kinds=args.source or KINDS)
    with requests.Session() as http:
        try:
            run(sources, http=http, store=LocalLandingStore(DEFAULT_LANDING), force=args.force)
        except LandingError as e:
            log.error("%s", e)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
