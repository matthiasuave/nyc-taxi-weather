"""Unit tests for el/extract_load.py. No network: HTTP, storage root and sleep are injected."""

import datetime as dt
import hashlib
import json

import pytest
import requests

import extract_load as el

PARQUET = b"PAR1" + b"\x00" * 16 + b"PAR1"
ZONES_CSV = b'"LocationID","Borough","Zone","service_zone"\n1,"EWR","Newark Airport","EWR"\n'
WEATHER_JSON = json.dumps({"hourly": {"time": ["2026-01-01T00:00"], "temperature_2m": [1.0]}}).encode()


# --------------------------------------------------------------------------- fakes


class FakeResponse:
    def __init__(self, url: str, status: int = 200, body: bytes = b""):
        self.url, self.status_code, self._body = url, status, body

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)

    def iter_content(self, chunk_size: int):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i : i + chunk_size]


class FakeHttp:
    """Answers by URL. A list of answers is consumed in order (for retry tests);
    an exception in the list is raised instead of returned."""

    def __init__(self, routes: dict):
        self.routes = {k: list(v) if isinstance(v, list) else v for k, v in routes.items()}
        self.calls: list[str] = []

    def get(self, url, *, params=None, stream=False, timeout=None):
        self.calls.append(url)
        answer = self.routes[url]
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            return FakeResponse(url, status=answer)
        return FakeResponse(url, body=answer)


def happy_routes(start: str = "2026-01", months: int = 1) -> dict:
    routes = {el.ZONES_URL: ZONES_CSV, el.WEATHER_URL: WEATHER_JSON}
    p = el.Month.parse(start)
    for i in range(months):
        routes[el.TRIPS_URL.format(ym=p.plus(i).ym)] = PARQUET
    return routes


# --------------------------------------------------------------------------- Month


@pytest.mark.parametrize(
    "start, n, expected",
    [("2026-01", 2, "2026-03"), ("2025-11", 3, "2026-02"), ("2026-12", 1, "2027-01"), ("2026-03", -3, "2025-12")],
)
def test_month_arithmetic_crosses_year_boundaries(start, n, expected):
    assert el.Month.parse(start).plus(n).ym == expected


def test_month_last_day_handles_leap_years():
    assert el.Month.parse("2024-02").last_day == dt.date(2024, 2, 29)
    assert el.Month.parse("2026-02").last_day == dt.date(2026, 2, 28)


# --------------------------------------------------------------------------- build_sources


def test_build_sources_one_trip_and_weather_file_per_month_and_one_zone_file():
    sources = el.build_sources(el.Month.parse("2025-12"), 3)
    dests = [s.dest for s in sources]
    assert dests == [
        "trips/yellow_tripdata_2025-12.parquet",
        "trips/yellow_tripdata_2026-01.parquet",
        "trips/yellow_tripdata_2026-02.parquet",
        "zones/taxi_zone_lookup.csv",
        "weather/open_meteo_hourly_2025-12.json",
        "weather/open_meteo_hourly_2026-01.json",
        "weather/open_meteo_hourly_2026-02.json",
    ]


def test_build_sources_can_select_sources_by_kind():
    sources = el.build_sources(el.Month.parse("2026-01"), 2, kinds=["weather", "zones"])
    assert [s.dest for s in sources] == [
        "zones/taxi_zone_lookup.csv",
        "weather/open_meteo_hourly_2026-01.json",
        "weather/open_meteo_hourly_2026-02.json",
    ]


def test_weather_request_covers_exactly_its_month_in_new_york_time():
    weather = [s for s in el.build_sources(el.Month.parse("2026-02"), 1) if s.dest.startswith("weather/")][0]
    assert weather.params["start_date"] == "2026-02-01"
    assert weather.params["end_date"] == "2026-02-28"
    assert weather.params["timezone"] == "America/New_York"


# --------------------------------------------------------------------------- validators


def test_validators_accept_real_shaped_content(tmp_path):
    for name, body, validate in [
        ("a.parquet", PARQUET, el.validate_parquet),
        ("z.csv", ZONES_CSV, el.validate_zone_csv),
        ("w.json", WEATHER_JSON, el.validate_weather_json),
    ]:
        (tmp_path / name).write_bytes(body)
        validate(tmp_path / name)  # no exception


@pytest.mark.parametrize(
    "body, validate",
    [
        (b"<html>Access denied</html>", el.validate_parquet),  # error page served with HTTP 200
        (b"id,name\n1,x\n", el.validate_zone_csv),
        (json.dumps({"error": True, "reason": "date out of range"}).encode(), el.validate_weather_json),
        (json.dumps({"hourly": {"time": []}}).encode(), el.validate_weather_json),
    ],
)
def test_validators_reject_wrong_content(tmp_path, body, validate):
    (tmp_path / "f").write_bytes(body)
    with pytest.raises(ValueError):
        validate(tmp_path / "f")


# --------------------------------------------------------------------------- LocalLandingStore


def test_store_write_is_complete_and_checksummed(tmp_path):
    store = el.LocalLandingStore(tmp_path)
    landed = store.write("trips/x.parquet", [PARQUET[:10], PARQUET[10:]], el.validate_parquet)
    assert (tmp_path / "trips/x.parquet").read_bytes() == PARQUET
    assert landed["bytes"] == len(PARQUET)
    assert landed["sha256"] == hashlib.sha256(PARQUET).hexdigest()
    assert not list(tmp_path.rglob("*.part"))


@pytest.mark.parametrize("chunks", [[b"<html>oops</html>"], []])
def test_store_never_leaves_invalid_or_partial_files(tmp_path, chunks):
    store = el.LocalLandingStore(tmp_path)
    with pytest.raises(ValueError):
        store.write("trips/x.parquet", chunks, el.validate_parquet)
    assert not store.exists("trips/x.parquet")
    assert not list(tmp_path.rglob("*.part"))


def test_store_keeps_previous_good_file_when_refetch_is_invalid(tmp_path):
    store = el.LocalLandingStore(tmp_path)
    store.write("trips/x.parquet", [PARQUET], el.validate_parquet)
    with pytest.raises(ValueError):
        store.write("trips/x.parquet", [b"garbage"], el.validate_parquet)
    assert (tmp_path / "trips/x.parquet").read_bytes() == PARQUET


# --------------------------------------------------------------------------- get_with_retry


def test_retries_transient_failures_with_exponential_backoff():
    url = "https://example.test/f"
    http = FakeHttp({url: [503, requests.ConnectionError("reset"), 429, b"ok"]})
    sleeps: list[float] = []
    r = el.get_with_retry(http, url, sleep=sleeps.append)
    assert r.status_code == 200
    assert sleeps == [2, 4, 8]


def test_does_not_retry_client_errors():
    url = "https://example.test/not-published"
    http = FakeHttp({url: [403, b"never reached"]})
    sleeps: list[float] = []
    with pytest.raises(requests.HTTPError):
        el.get_with_retry(http, url, sleep=sleeps.append)
    assert len(http.calls) == 1 and sleeps == []


def test_gives_up_after_the_last_attempt():
    url = "https://example.test/down"
    http = FakeHttp({url: [500, 500, 500]})
    with pytest.raises(requests.HTTPError):
        el.get_with_retry(http, url, attempts=3, sleep=lambda s: None)
    assert len(http.calls) == 3


# --------------------------------------------------------------------------- run


def test_run_lands_every_source_and_writes_a_manifest(tmp_path):
    store = el.LocalLandingStore(tmp_path)
    sources = el.build_sources(el.Month.parse("2026-01"), 2)
    fetched = el.run(sources, http=FakeHttp(happy_routes("2026-01", 2)), store=store, sleep=lambda s: None)

    assert {e["path"] for e in fetched} == {s.dest for s in sources}
    assert all(store.exists(s.dest) for s in sources)
    manifest = [json.loads(line) for line in (tmp_path / "_manifest.jsonl").read_text().splitlines()]
    assert [m["path"] for m in manifest] == [s.dest for s in sources]
    assert all(m["sha256"] and m["bytes"] > 0 for m in manifest)


def test_run_is_idempotent_and_force_refetches(tmp_path):
    store = el.LocalLandingStore(tmp_path)
    sources = el.build_sources(el.Month.parse("2026-01"), 1)
    el.run(sources, http=FakeHttp(happy_routes()), store=store)

    second = FakeHttp(happy_routes())
    assert el.run(sources, http=second, store=store) == []
    assert second.calls == []  # nothing fetched, manifest untouched
    assert len((tmp_path / "_manifest.jsonl").read_text().splitlines()) == len(sources)

    forced = FakeHttp(happy_routes())
    assert len(el.run(sources, http=forced, store=store, force=True)) == len(sources)


def test_a_failing_source_does_not_block_the_others(tmp_path):
    store = el.LocalLandingStore(tmp_path)
    sources = el.build_sources(el.Month.parse("2026-01"), 2)
    routes = happy_routes("2026-01", 2)
    routes[el.TRIPS_URL.format(ym="2026-02")] = 403  # month not published yet
    with pytest.raises(el.LandingError, match="trips 2026-02"):
        el.run(sources, http=FakeHttp(routes), store=store)
    assert not store.exists("trips/yellow_tripdata_2026-02.parquet")
    landed = [s.dest for s in sources if s.dest != "trips/yellow_tripdata_2026-02.parquet"]
    assert all(store.exists(d) for d in landed)  # zones and both weather months still landed
    manifest = [json.loads(line)["path"] for line in (tmp_path / "_manifest.jsonl").read_text().splitlines()]
    assert manifest == landed


def test_rerun_after_a_failure_fetches_only_the_failed_source(tmp_path):
    store = el.LocalLandingStore(tmp_path)
    sources = el.build_sources(el.Month.parse("2026-01"), 1)
    routes = happy_routes()
    routes[el.WEATHER_URL] = json.dumps({"error": True}).encode()  # HTTP 200, but an error body
    with pytest.raises(el.LandingError, match="weather 2026-01"):
        el.run(sources, http=FakeHttp(routes), store=store)
    retry = FakeHttp(happy_routes())
    fetched = el.run(sources, http=retry, store=store)
    assert [e["path"] for e in fetched] == ["weather/open_meteo_hourly_2026-01.json"]
    assert retry.calls == [el.WEATHER_URL]
