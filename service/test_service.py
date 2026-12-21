"""Automated tests for the Spree route-upload service and review CLI."""
from __future__ import annotations

import importlib
import io
import json
import os
import re
import sqlite3
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

SERVICE_DIR = Path(__file__).resolve().parent
REPO_ROOT = SERVICE_DIR.parent
FIT_SAMPLES_DIR = Path("/home/marcus/android-apps/spree/docs/fit-ecosystem/samples")

sys.path.insert(0, str(SERVICE_DIR))


def _fit_crc(data: bytes) -> int:
    crc = 0
    table = (
        0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
        0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400,
    )
    for b in data:
        tmp = table[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc ^= tmp ^ table[b & 0xF]
        tmp = table[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc ^= tmp ^ table[(b >> 4) & 0xF]
    return crc


def _build_minimal_fit_no_gps() -> bytes:
    """Build a syntactically valid FIT file containing a record message with HR only (no GPS)."""
    # Definition message for local msg 0, global msg 20 (record): 1 field = heart_rate (field 3, uint8)
    defn = bytes([0x40, 0x00, 0x00, 20, 0x00, 0x01, 0x03, 0x01, 0x02])
    # Data message for local msg 0: heart_rate = 152
    rec1 = bytes([0x00, 152])
    rec2 = bytes([0x00, 155])
    payload = defn + rec1 + rec2
    header_wo_crc = struct.pack("<BBHI4s", 14, 0x20, 2100, len(payload), b".FIT")
    header_crc = struct.pack("<H", _fit_crc(header_wo_crc))
    body = header_wo_crc + header_crc + payload
    return body + struct.pack("<H", _fit_crc(body))


def _dirty_gpx_from_repo() -> bytes:
    base = (REPO_ROOT / "gpx" / "5.gpx").read_text(encoding="utf-8")
    dirty = base.replace(
        'creator="sports tools/routes/export_routes.py"',
        'creator="Garmin Forerunner 965 SECRET-DEVICE"',
    )
    dirty = dirty.replace(
        "<trk>",
        "<metadata><author><name>Secret Runner Alice</name>"
        '<email id="alice" domain="private.example"/></author></metadata>\n'
        '<wpt lat="52.509000" lon="13.423000"><name>My Home Door</name></wpt>\n  <trk>',
    )
    dirty = re.sub(
        r'(<trkpt lat="[^"]+" lon="[^"]+")/>',
        r'\1><ele>42.5</ele><time>2026-12-01T07:15:30Z</time>'
        r'<extensions><hr>168</hr><cadence>87</cadence></extensions></trkpt>',
        dirty,
        count=5,
    )
    return dirty.encode("utf-8")


def _sample_tcx() -> bytes:
    pts = [
        (52.509290, 13.423278),
        (52.510100, 13.424000),
        (52.511000, 13.425000),
        (52.511500, 13.426500),
    ]
    tp_xml = "\n".join(
        f"""
        <Trackpoint>
          <Time>2026-12-01T08:00:0{i}Z</Time>
          <Position>
            <LatitudeDegrees>{lat:.6f}</LatitudeDegrees>
            <LongitudeDegrees>{lon:.6f}</LongitudeDegrees>
          </Position>
          <AltitudeMeters>38.0</AltitudeMeters>
          <HeartRateBpm><Value>172</Value></HeartRateBpm>
        </Trackpoint>"""
        for i, (lat, lon) in enumerate(pts)
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">
  <Activities>
    <Activity Sport="Running">
      <Lap StartTime="2026-12-01T08:00:00Z">
        <Track>{tp_xml}
          <Trackpoint>
            <Time>2026-12-01T08:01:00Z</Time>
            <HeartRateBpm><Value>175</Value></HeartRateBpm>
          </Trackpoint>
        </Track>
      </Lap>
      <Creator><Name>SecretWatch 9000</Name></Creator>
    </Activity>
  </Activities>
  <Author><Name>Secret Author</Name></Author>
</TrainingCenterDatabase>
""".encode("utf-8")


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("STATIC_DIR", str(REPO_ROOT))
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("RATE_LIMIT_IP_PER_HOUR", "50")
    monkeypatch.setenv("RATE_LIMIT_IP_PER_DAY", "100")
    monkeypatch.setenv("RATE_LIMIT_EMAIL_PER_DAY", "10")

    import app as app_mod

    importlib.reload(app_mod)
    test_app = app_mod.create_app()
    with TestClient(test_app) as tc:
        tc.data_dir = data_dir  # type: ignore[attr-defined]
        yield tc


def _post_submit(
    client: TestClient,
    filename: str,
    content: bytes,
    name: str = "Test Route",
    email: str = "runner@example.com",
    consent: str = "yes",
    website: str = "",
    headers: dict[str, str] | None = None,
):
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    data = {
        "suggested_name": name,
        "contact_email": email,
        "website": website,
    }
    if consent is not None:
        data["consent"] = consent
    return client.post(
        "/submit",
        data=data,
        files={"file": (filename, io.BytesIO(content), "application/octet-stream")},
        headers=hdrs,
    )


def test_static_routes_and_isolation(client: TestClient):
    r_index = client.get("/")
    assert r_index.status_code == 200
    assert "Spree Routen" in r_index.text
    assert "/submit" in r_index.text
    assert "In Spree planen" in r_index.text
    assert "place-form" in r_index.text
    assert "nominatim.openstreetmap.org" in r_index.text
    assert "km-filters" in r_index.text

    r_json = client.get("/routes.json")
    assert r_json.status_code == 200
    assert r_json.headers.get("access-control-allow-origin") == "*"
    routes = r_json.json()["routes"]
    assert any(r["id"] == "5" for r in routes)

    assert client.get("/gpx/5.gpx").status_code == 200
    assert client.get("/png/5.png").status_code == 200
    r_thumb = client.get("/thumb/5.png")
    assert r_thumb.status_code == 200
    assert r_thumb.headers.get("content-type") == "image/png"
    assert r_thumb.headers.get("access-control-allow-origin") == "*"
    assert client.get("/run/").status_code == 200
    assert client.get("/submit").status_code == 200
    assert client.get("/healthz").json()["status"] == "ok"

    for path in ("/", "/routes.json", "/gpx/5.gpx", "/png/5.png", "/thumb/5.png", "/healthz"):
        assert client.head(path).status_code == 200, f"HEAD {path} failed"

    assert client.get("/service/app.py").status_code == 404
    assert client.get("/.git/HEAD").status_code == 404
    assert client.get("/gpx/%2e%2e/routes.json").status_code == 404
    assert client.get("/gpx/..%2fservice%2fapp.py").status_code == 404
    assert client.get("/png/%2e%2e/routes.json").status_code == 404
    assert client.get("/thumb/%2e%2e/routes.json").status_code == 404


def test_real_gpx_sanitization_and_metrics(client: TestClient):
    dirty = _dirty_gpx_from_repo()
    resp = _post_submit(client, "renamed.bin", dirty, name="Oberbaum Test", email="secret-alice@example.com")
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["format"] == "gpx"
    assert body["status"] == "pending"
    assert 4.9 <= body["km"] <= 5.5
    assert body["bbox"] == [52.501038, 13.423278, 52.511112, 13.446305]
    assert body["point_count"] > 100

    sanitized_path = client.data_dir / "sanitized" / f"{body['id']}.gpx"
    sanitized = sanitized_path.read_text(encoding="utf-8")
    for forbidden in (
        ">168<", "<hr", "<time", "<ele", "Garmin", "SECRET-DEVICE",
        "Secret Runner Alice", "My Home Door", "<wpt", "cadence", "secret-alice@example.com",
    ):
        assert forbidden not in sanitized
    assert "<trkpt lat=" in sanitized
    import xml.etree.ElementTree as ET
    root = ET.fromstring(sanitized)
    allowed_tags = {"gpx", "trk", "name", "trkseg", "trkpt"}
    for el in root.iter():
        local = el.tag.rsplit("}", 1)[-1]
        assert local in allowed_tags, f"unexpected tag {local}"
        if local == "trkpt":
            assert set(el.attrib.keys()) == {"lat", "lon"}
            assert list(el) == []
    assert sanitized_path.stat().st_mode & 0o777 == 0o600

    q_path = client.data_dir / "quarantine" / f"{body['id']}.gpx"
    assert q_path.is_file()
    assert q_path.stat().st_mode & 0o777 == 0o600

    # Duplicate pending upload rejected
    dup = _post_submit(client, "again.gpx", dirty, name="Oberbaum Test", email="other@example.com")
    assert dup.status_code == 409


def test_tcx_upload_and_sanitization(client: TestClient):
    resp = _post_submit(client, "run.unknown", _sample_tcx(), name="TCX Park Loop")
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["format"] == "tcx"
    assert body["point_count"] == 4
    sanitized = (client.data_dir / "sanitized" / f"{body['id']}.gpx").read_text(encoding="utf-8")
    for forbidden in ("172", "175", "HeartRate", "Time", "SecretWatch", "Secret Author", "Altitude"):
        assert forbidden not in sanitized


def test_fit_with_and_without_gps(client: TestClient):
    no_gps = _build_minimal_fit_no_gps()
    resp_no = _post_submit(client, "indoor.fit", no_gps, name="Indoor No GPS")
    assert resp_no.status_code == 400
    assert "GPS" in resp_no.json()["error"]

    if FIT_SAMPLES_DIR.is_dir():
        indoor_sample = FIT_SAMPLES_DIR / "GoldenCheetah_GoldenCheetah__Indoor_Cycling2smO2sensors.fit"
        if indoor_sample.is_file():
            r_in = _post_submit(client, "indoor2.fit", indoor_sample.read_bytes(), name="Indoor Sample")
            assert r_in.status_code == 400

        gps_samples = [
            p for p in sorted(FIT_SAMPLES_DIR.glob("*.fit"))
            if "Indoor" not in p.name
        ]
        found_valid = False
        for sample in gps_samples[:10]:
            raw = sample.read_bytes()
            if len(raw) > 10 * 1024 * 1024:
                continue
            r_ok = _post_submit(client, "renamed.dat", raw, name="FIT Sample Route")
            if r_ok.status_code == 201:
                body = r_ok.json()
                assert body["format"] == "fit"
                assert body["point_count"] >= 2
                sanitized = (client.data_dir / "sanitized" / f"{body['id']}.gpx").read_text(encoding="utf-8")
                assert "<trkpt lat=" in sanitized
                assert "<time" not in sanitized
                assert "<hr" not in sanitized
                found_valid = True
                break
        assert found_valid, "Expected at least one FIT sample with valid GPS records"


def test_reject_bogus_and_xxe_and_oversized(client: TestClient):
    r_txt = _post_submit(client, "fake.gpx", b"hello world this is not gpx")
    assert r_txt.status_code == 400

    xxe = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        b'<gpx><trk><trkseg><trkpt lat="52.5" lon="13.4">&xxe;</trkpt></trkseg></trk></gpx>'
    )
    r_xxe = _post_submit(client, "evil.gpx", xxe)
    assert r_xxe.status_code == 400

    r_html = _post_submit(client, "page.gpx", b"<html><body>hi</body></html>")
    assert r_html.status_code == 400

    r_big = _post_submit(client, "big.gpx", b"x" * (10 * 1024 * 1024 + 1))
    assert r_big.status_code == 413

    r_multi = client.post(
        "/submit",
        data={"suggested_name": "Two files", "contact_email": "a@example.org", "consent": "yes"},
        files=[
            ("file", ("a.gpx", io.BytesIO(b"<gpx/>"), "application/octet-stream")),
            ("file", ("b.gpx", io.BytesIO(b"<gpx/>"), "application/octet-stream")),
        ],
        headers={"Accept": "application/json"},
    )
    assert r_multi.status_code == 400


def test_honeypot_and_consent_and_validation(client: TestClient):
    gpx_bytes = (REPO_ROOT / "gpx" / "5.gpx").read_bytes()
    assert _post_submit(client, "5.gpx", gpx_bytes, website="https://spam.invalid").status_code == 400
    assert _post_submit(client, "5.gpx", gpx_bytes, consent="").status_code == 400
    assert _post_submit(client, "5.gpx", gpx_bytes, email="not-an-email").status_code == 400
    assert _post_submit(client, "5.gpx", gpx_bytes, name="a").status_code == 400

    with sqlite3.connect(client.data_dir / "submissions.db") as conn:
        count = conn.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]
    assert count == 0


def test_rate_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "rl_data"
    monkeypatch.setenv("STATIC_DIR", str(REPO_ROOT))
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("RATE_LIMIT_IP_PER_HOUR", "2")
    monkeypatch.setenv("RATE_LIMIT_IP_PER_DAY", "10")
    monkeypatch.setenv("RATE_LIMIT_EMAIL_PER_DAY", "1")

    import app as app_mod

    importlib.reload(app_mod)
    with TestClient(app_mod.create_app()) as tc:
        gpx1 = (REPO_ROOT / "gpx" / "5.gpx").read_bytes()
        gpx2 = (REPO_ROOT / "gpx" / "6.gpx").read_bytes()
        assert _post_submit(tc, "5.gpx", gpx1, email="one@example.com").status_code == 201
        # Same email hits email limit (1/day)
        r_email = _post_submit(tc, "6.gpx", gpx2, email="one@example.com")
        assert r_email.status_code == 429
        # IP limit is 2/hour, so third request from same IP hits IP limit
        r_ip = _post_submit(tc, "6.gpx", gpx2, email="two@example.com")
        assert r_ip.status_code == 429


def test_review_cli_workflow(client: TestClient, tmp_path: Path):
    gpx_bytes = (REPO_ROOT / "gpx" / "5.gpx").read_bytes()
    resp = _post_submit(client, "5.gpx", gpx_bytes, name="CLI Test Route", email="cli@example.com")
    assert resp.status_code == 201
    sub_id = resp.json()["id"]

    review_script = SERVICE_DIR / "review.py"
    base_cmd = [sys.executable, str(review_script), "--data-dir", str(client.data_dir), "--repo-dir", str(REPO_ROOT)]

    listed = subprocess.run([*base_cmd, "list"], capture_output=True, text=True, check=True)
    assert sub_id in listed.stdout
    assert "cli@example.com" not in listed.stdout

    shown = subprocess.run([*base_cmd, "show", sub_id], capture_output=True, text=True, check=True)
    assert "cli@example.com" in shown.stdout
    assert "openstreetmap.org" in shown.stdout

    dry = subprocess.run(
        [*base_cmd, "approve", sub_id, "--route-id", "test-dry-run", "--dry-run"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "test-dry-run" in dry.stdout
    assert "routes.runspree.app/gpx/test-dry-run.gpx" in dry.stdout
    assert "routes.runspree.app/thumb/test-dry-run.png" in dry.stdout

    rej = subprocess.run([*base_cmd, "reject", sub_id, "--reason", "test"], capture_output=True, text=True, check=True)
    assert "Quarantine deleted: True" in rej.stdout
    assert not (client.data_dir / "quarantine" / f"{sub_id}.gpx").exists()

    dele = subprocess.run([*base_cmd, "delete", sub_id], capture_output=True, text=True, check=True)
    assert f"Deleted {sub_id}" in dele.stdout
    listed_after = subprocess.run([*base_cmd, "list", "--status", "all"], capture_output=True, text=True, check=True)
    assert "No submissions" in listed_after.stdout


def test_plan_trampoline(client: TestClient):
    r_ok = client.get("/plan?route=5")
    assert r_ok.status_code == 200
    assert "spree://plan?route=5" in r_ok.text
    assert "catalogue=https%3A%2F%2Froutes.runspree.app%2Froutes.json" in r_ok.text
    assert "runspree.app" in r_ok.text
    assert "Oberbaum" in r_ok.text

    assert client.head("/plan?route=5").status_code == 200
    assert client.get("/plan").status_code == 400
    assert client.get("/plan?route=../../evil").status_code == 400


def test_fit_workout_extraction_and_review(client: TestClient):
    sample = Path("/tmp/spree2172830138338595306.fit")
    if not sample.is_file():
        pytest.skip("Spree FitReaderTest sample not in /tmp")
    raw = sample.read_bytes()
    resp = _post_submit(client, "spree-run.fit", raw, name="Pyramid Test FIT", email="wkt@example.com")
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["format"] == "fit"
    assert body["has_workout"] is True
    assert body["workout_steps"] == 11
    assert body["workout_text"]
    assert "Einlaufen" in body["workout_text"]
    assert "Z2 HR" in body["workout_text"]

    # Sanitized GPX must remain strictly geometry-only (no workout/HR/time/device data)
    sanitized = (client.data_dir / "sanitized" / f"{body['id']}.gpx").read_text(encoding="utf-8")
    for forbidden in ("Einlaufen", "Z2 HR", "wkt@example.com", "<time", "<hr", "<ele"):
        assert forbidden not in sanitized

    review_script = SERVICE_DIR / "review.py"
    base_cmd = [sys.executable, str(review_script), "--data-dir", str(client.data_dir), "--repo-dir", str(REPO_ROOT)]
    listed = subprocess.run([*base_cmd, "list"], capture_output=True, text=True, check=True)
    assert "11st" in listed.stdout
    shown = subprocess.run([*base_cmd, "show", body["id"]], capture_output=True, text=True, check=True)
    assert "Extracted workout:" in shown.stdout
    assert "spree://workout?" in shown.stdout
    assert "Einlaufen" in shown.stdout
    subprocess.run([*base_cmd, "delete", body["id"]], capture_output=True, text=True, check=True)


def test_internal_pending_submissions_auth_and_payload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "watch_data"
    monkeypatch.setenv("STATIC_DIR", str(REPO_ROOT))
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("RATE_LIMIT_IP_PER_HOUR", "50")
    monkeypatch.setenv("RATE_LIMIT_IP_PER_DAY", "100")
    monkeypatch.setenv("RATE_LIMIT_EMAIL_PER_DAY", "10")

    import app as app_mod

    # When SPREE_WATCH_TOKEN is unset/empty, endpoint always returns 404.
    monkeypatch.delenv("SPREE_WATCH_TOKEN", raising=False)
    importlib.reload(app_mod)
    with TestClient(app_mod.create_app()) as tc:
        assert tc.get("/internal/pending-submissions").status_code == 404
        assert tc.get("/internal/pending-submissions", headers={"X-Watch-Token": ""}).status_code == 404
        assert tc.get("/internal/pending-submissions", headers={"X-Watch-Token": "anything"}).status_code == 404

    token = "test-watch-token-123456"
    monkeypatch.setenv("SPREE_WATCH_TOKEN", token)
    importlib.reload(app_mod)
    with TestClient(app_mod.create_app()) as tc:
        # Missing, empty, wrong, and non-ASCII tokens all return 404.
        assert tc.get("/internal/pending-submissions").status_code == 404
        assert tc.get("/internal/pending-submissions", headers={"X-Watch-Token": ""}).status_code == 404
        assert tc.get("/internal/pending-submissions", headers={"X-Watch-Token": "wrong"}).status_code == 404
        assert tc.get("/internal/pending-submissions", headers={b"X-Watch-Token": "héllo-töken".encode("latin-1")}).status_code == 404

        # Valid token on empty queue.
        r_empty = tc.get("/internal/pending-submissions", headers={"X-Watch-Token": token})
        assert r_empty.status_code == 200
        assert r_empty.json() == []
        assert r_empty.headers.get("cache-control") == "no-store"

        gpx_bytes = (REPO_ROOT / "gpx" / "5.gpx").read_bytes()
        r1 = _post_submit(tc, "route-one.gpx", gpx_bytes, name="Route One", email="alice@private.example")
        assert r1.status_code == 201, r1.text
        id1 = r1.json()["id"]

        r2 = _post_submit(
            tc,
            r"C:\Users\secret\route-two.tcx",
            _sample_tcx(),
            name="Route Two",
            email="bob@private.example",
        )
        assert r2.status_code == 201, r2.text
        id2 = r2.json()["id"]

        with sqlite3.connect(data_dir / "submissions.db") as conn:
            conn.execute("UPDATE submissions SET status = 'approved' WHERE id = ?", (id1,))
            conn.commit()

        r_list = tc.get("/internal/pending-submissions", headers={"X-Watch-Token": token})
        assert r_list.status_code == 200
        payload = r_list.json()
        assert len(payload) == 1
        item = payload[0]
        assert set(item.keys()) == {
            "id",
            "suggested_name",
            "original_filename",
            "distance_km",
            "created_at",
            "status",
        }
        assert item["id"] == id2
        assert item["suggested_name"] == "Route Two"
        assert item["original_filename"] == "route-two.tcx"
        assert item["status"] == "pending"
        assert isinstance(item["distance_km"], (int, float))
        assert item["created_at"]
        for forbidden in ("alice@private.example", "bob@private.example", "contact_email", "submitter_ip_hash"):
            assert forbidden not in r_list.text

        # Null original_filename falls back to <id>.<format>.
        with sqlite3.connect(data_dir / "submissions.db") as conn:
            conn.execute("UPDATE submissions SET original_filename = NULL WHERE id = ?", (id2,))
            conn.commit()
        r_fallback = tc.get("/internal/pending-submissions", headers={"X-Watch-Token": token})
        assert r_fallback.status_code == 200
        assert r_fallback.json()[0]["original_filename"] == f"{id2}.tcx"


def test_all_catalogue_thumbs_served_and_valid(client: TestClient):
    from PIL import Image

    iend = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
    routes = client.get("/routes.json").json()["routes"]
    assert len(routes) == 25
    for r in routes:
        assert "png" in r and "/png/" in r["png"]
        assert "thumb" in r and "/thumb/" in r["thumb"]
        name = r["png"].rpartition("/png/")[2]
        assert r["thumb"].rpartition("/thumb/")[2] == name
        png_path = REPO_ROOT / "png" / name
        thumb_path = REPO_ROOT / "thumb" / name
        assert thumb_path.is_file(), f"missing thumb: {thumb_path}"
        assert thumb_path.stat().st_size < png_path.stat().st_size, f"thumb not smaller: {name}"

        resp = client.get(f"/thumb/{name}")
        assert resp.status_code == 200, f"GET /thumb/{name} failed"
        assert resp.headers.get("content-type") == "image/png"
        assert resp.headers.get("access-control-allow-origin") == "*"
        assert resp.content.endswith(iend), f"truncated PNG: {name}"
        assert client.head(f"/thumb/{name}").status_code == 200, f"HEAD /thumb/{name} failed"

        with Image.open(png_path) as full_im, Image.open(io.BytesIO(resp.content)) as thumb_im:
            assert thumb_im.width == 360, f"{name}: width {thumb_im.width}"
            expected_h = max(1, round(full_im.height * 360 / full_im.width))
            assert thumb_im.height == expected_h, f"{name}: height {thumb_im.height} != {expected_h}"


def test_thumbs_module(tmp_path: Path):
    import thumbs
    from PIL import Image

    assert (
        thumbs.thumb_url("https://marcust.github.io/spree-routes/png/5.png")
        == "https://marcust.github.io/spree-routes/thumb/5.png"
    )
    assert (
        thumbs.thumb_url("https://routes.runspree.app/png/foo.png")
        == "https://routes.runspree.app/thumb/foo.png"
    )
    with pytest.raises(ValueError):
        thumbs.thumb_url("https://example.org/img/foo.png")

    out = tmp_path / "thumb" / "5.png"
    thumbs.make_thumb(REPO_ROOT / "png" / "5.png", out)
    with Image.open(out) as im:
        assert im.width == 360
        assert im.height == 240
