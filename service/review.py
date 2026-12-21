#!/usr/bin/env python3
"""Local CLI for reviewing, approving, rejecting, and deleting Spree route submissions.

Run via ./spree-routes-review (uses uv with defusedxml, staticmap, and pillow).
Nothing submitted via routes.runspree.app goes public automatically; approve renders the
map PNG, writes the geometry-only GPX, updates routes.json, commits & pushes to main,
marks the submission approved, and deletes the quarantined original file.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlencode
from xml.sax.saxutils import escape

import defusedxml.ElementTree as DefusedET

from thumbs import make_thumb

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
STEP_M = 10.0
DEFAULT_DATA_DIR = Path("/var/lib/spree-routes")
DEFAULT_REPO_DIR = Path("/home/marcus/web/spree-routes")
DEFAULT_BASE_URL = "https://routes.runspree.app"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(data_dir: Path) -> sqlite3.Connection:
    db = data_dir / "submissions.db"
    if not db.is_file():
        raise SystemExit(f"Database not found: {db}")
    conn = sqlite3.connect(str(db), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def dist_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    dy = (a[0] - b[0]) * 111_200.0
    dx = (a[1] - b[1]) * 111_200.0 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)


def simplify(pts: list[tuple[float, float]], step_m: float = STEP_M) -> list[tuple[float, float]]:
    if len(pts) <= 2:
        return list(pts)
    out = [pts[0]]
    for p in pts[1:]:
        if dist_m(p, out[-1]) >= step_m:
            out.append(p)
    if out[-1] != pts[-1]:
        out.append(pts[-1])
    return out


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def load_sanitized_points(gpx_path: Path) -> list[tuple[float, float]]:
    if not gpx_path.is_file():
        raise SystemExit(f"Sanitized GPX missing: {gpx_path}")
    root = DefusedET.fromstring(
        gpx_path.read_bytes(),
        forbid_dtd=True,
        forbid_entities=True,
        forbid_external=True,
    )
    pts: list[tuple[float, float]] = []
    for elem in root.iter():
        if _local(elem.tag) == "trkpt":
            lat_s = elem.attrib.get("lat")
            lon_s = elem.attrib.get("lon")
            if lat_s is not None and lon_s is not None:
                pts.append((float(lat_s), float(lon_s)))
    if len(pts) < 2:
        raise SystemExit(f"Sanitized GPX has fewer than 2 points: {gpx_path}")
    return pts


def write_clean_gpx(path: Path, name: str, pts: list[tuple[float, float]]) -> None:
    seg = "\n".join(f'      <trkpt lat="{lat:.6f}" lon="{lon:.6f}"/>' for lat, lon in pts)
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<gpx version="1.1" creator="spree-routes" xmlns="http://www.topografix.com/GPX/1/1">\n'
        "  <trk>\n"
        f"    <name>{escape(name)}</name>\n"
        "    <trkseg>\n"
        f"{seg}\n"
        "    </trkseg>\n"
        "  </trk>\n"
        "</gpx>\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def render_png(pts: list[tuple[float, float]], title: str, out_path: Path, width: int = 1080) -> None:
    from PIL import ImageDraw, ImageFont
    from staticmap import Line, StaticMap

    height = width * 2 // 3
    m = StaticMap(
        width,
        height,
        padding_x=40,
        padding_y=40,
        headers={"User-Agent": "spree-routes-render/1.0"},
    )
    m.add_line(Line([(lon, lat) for lat, lon in pts], "white", 9))
    m.add_line(Line([(lon, lat) for lat, lon in pts], "#d6336c", 5))
    img = m.render()
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype(FONT_BOLD, 30)
        small = ImageFont.truetype(FONT_REG, 16)
    except OSError:
        font = small = ImageFont.load_default()
    draw.rectangle((0, 0, width, 52), fill=(255, 255, 255))
    draw.text((16, 9), title, fill=(20, 20, 20), font=font)
    draw.rectangle((0, height - 26, width, height), fill=(255, 255, 255))
    draw.text((16, height - 22), "Karte © OpenStreetMap-Mitwirkende", fill=(40, 40, 40), font=small)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)


def _find_quarantine(data_dir: Path, row: sqlite3.Row) -> Path:
    return data_dir / "quarantine" / f"{row['id']}.{row['original_format']}"


def _find_sanitized(data_dir: Path, sub_id: str) -> Path:
    return data_dir / "sanitized" / f"{sub_id}.gpx"


def _delete_file(path: Path) -> bool:
    if path.exists():
        path.unlink()
        return True
    return False


def _workout_step_count(row: sqlite3.Row) -> int | None:
    keys = row.keys()
    raw = row["workout_json"] if "workout_json" in keys else None
    if not raw:
        return None
    try:
        return int(json.loads(raw).get("step_count") or 0)
    except Exception:
        return None


def cmd_list(args: argparse.Namespace) -> int:
    with connect(args.data_dir) as conn:
        if args.status == "all":
            rows = conn.execute("SELECT * FROM submissions ORDER BY submitted_at DESC").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM submissions WHERE status = ? ORDER BY submitted_at ASC",
                (args.status,),
            ).fetchall()

    if not rows:
        print(f"No submissions with status={args.status}.")
        return 0

    header = f"{'ID':<18} {'Submitted':<20} {'Fmt':<4} {'km':>6} {'Pts':>6} {'Wkt':>5} {'Status':<9} {'Name'}"
    if args.show_email:
        header += "  [Email]"
    print(header)
    print("-" * len(header))
    for r in rows:
        wkt_n = _workout_step_count(r)
        wkt_col = f"{wkt_n}st" if wkt_n is not None else "-"
        line = (
            f"{r['id']:<18} {r['submitted_at']:<20} {r['original_format'].upper():<4} "
            f"{r['km']:>6.2f} {r['point_count']:>6} {wkt_col:>5} {r['status']:<9} {r['suggested_name']}"
        )
        if args.show_email:
            line += f"  [{r['contact_email']}]"
        print(line)
        print(
            f"  bbox=[{r['bbox_south']:.6f}, {r['bbox_west']:.6f}, "
            f"{r['bbox_north']:.6f}, {r['bbox_east']:.6f}]"
            + (f"  published={r['published_route_id']}" if r["published_route_id"] else "")
        )
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    with connect(args.data_dir) as conn:
        row = conn.execute("SELECT * FROM submissions WHERE id = ?", (args.id,)).fetchone()
    if not row:
        print(f"Submission not found: {args.id}", file=sys.stderr)
        return 1

    q_path = _find_quarantine(args.data_dir, row)
    s_path = _find_sanitized(args.data_dir, row["id"])

    print(f"ID:               {row['id']}")
    print(f"Status:           {row['status']}")
    print(f"Suggested name:   {row['suggested_name']}")
    print(f"Contact email:    {row['contact_email']} (private)")
    print(f"Submitted at:     {row['submitted_at']}")
    print(f"Original format:  {row['original_format']}")
    print(f"SHA-256:          {row['sha256']}")
    print(f"Distance:         {row['km']:.2f} km")
    print(f"Point count:      {row['point_count']}")
    print(
        f"BBox [S,W,N,E]:   [{row['bbox_south']:.6f}, {row['bbox_west']:.6f}, "
        f"{row['bbox_north']:.6f}, {row['bbox_east']:.6f}]"
    )
    if row["decided_at"]:
        print(f"Decided at:       {row['decided_at']}")
    if row["decision_note"]:
        print(f"Decision note:    {row['decision_note']}")
    if row["published_route_id"]:
        print(f"Published route:  {row['published_route_id']}")
    print(f"Quarantine file:  {q_path} ({'present' if q_path.exists() else 'missing/deleted'})")
    print(f"Sanitized GPX:    {s_path} ({'present' if s_path.exists() else 'missing/deleted'})")

    if s_path.is_file():
        pts = load_sanitized_points(s_path)
        start, end = pts[0], pts[-1]
        print(f"Start coord:      {start[0]:.6f}, {start[1]:.6f}")
        print(f"End coord:        {end[0]:.6f}, {end[1]:.6f}")
        print(
            "OSM preview:      "
            f"https://www.openstreetmap.org/?mlat={start[0]:.6f}&mlon={start[1]:.6f}"
            f"#map=14/{start[0]:.6f}/{start[1]:.6f}"
        )

    keys = row.keys()
    wkt_json = row["workout_json"] if "workout_json" in keys else None
    wkt_text = row["workout_text"] if "workout_text" in keys else None
    if wkt_json or wkt_text:
        print("")
        print("Extracted workout:")
        wname = row["suggested_name"]
        if wkt_json:
            try:
                w = json.loads(wkt_json)
                if w.get("name"):
                    wname = str(w["name"])
                    print(f"  Workout name:   {wname}")
                sport_cat = " / ".join(str(x) for x in (w.get("sport"), w.get("category")) if x)
                if sport_cat:
                    print(f"  Sport/Category: {sport_cat}")
                print(f"  Steps:          {w.get('step_count', 0)}")
                if w.get("lap_count") is not None:
                    print(f"  Executed laps:  {w.get('lap_count')} (matched to step: {w.get('matched_step_laps', 0)})")
            except Exception as exc:
                print(f"  (failed to parse workout_json: {exc})")
        if wkt_text:
            print("  Workout text (intervals.icu):")
            for line in str(wkt_text).splitlines():
                print(f"    {line}")
            link = "spree://workout?" + urlencode({"text": str(wkt_text), "name": wname})
            print(f"  Spree link:     {link}")
    return 0


def cmd_approve(args: argparse.Namespace) -> int:
    slug = args.route_id.strip()
    if not SLUG_RE.match(slug):
        print("ERROR: --route-id must match ^[a-z0-9][a-z0-9-]{0,63}$", file=sys.stderr)
        return 1

    with connect(args.data_dir) as conn:
        row = conn.execute("SELECT * FROM submissions WHERE id = ?", (args.id,)).fetchone()
        if not row:
            print(f"Submission not found: {args.id}", file=sys.stderr)
            return 1
        if row["status"] != "pending":
            print(f"Submission {args.id} is already {row['status']}.", file=sys.stderr)
            return 1

    repo = args.repo_dir.resolve()
    routes_json_path = repo / "routes.json"
    data = json.loads(routes_json_path.read_text(encoding="utf-8"))
    routes = data.get("routes", [])
    if any(str(r.get("id")) == slug for r in routes):
        print(f"ERROR: route id '{slug}' already exists in {routes_json_path}", file=sys.stderr)
        return 1

    s_path = _find_sanitized(args.data_dir, row["id"])
    raw_pts = load_sanitized_points(s_path)
    pts = simplify(raw_pts)
    final_name = (args.name or row["suggested_name"]).strip()
    km_exact = round(float(row["km"]), 2)
    km_int = int(args.km) if args.km is not None else max(1, round(km_exact))
    bbox = [
        round(min(p[0] for p in pts), 6),
        round(min(p[1] for p in pts), 6),
        round(max(p[0] for p in pts), 6),
        round(max(p[1] for p in pts), 6),
    ]
    base_url = args.base_url.rstrip("/")

    entry = {
        "id": slug,
        "name": final_name,
        "km": km_int,
        "km_min": km_exact,
        "km_max": km_exact,
        "bbox": bbox,
        "gpx": f"{base_url}/gpx/{slug}.gpx",
        "png": f"{base_url}/png/{slug}.png",
        "thumb": f"{base_url}/thumb/{slug}.png",
    }

    if args.dry_run:
        print(f"[dry-run] Would simplify {len(raw_pts)} -> {len(pts)} points")
        print(f"[dry-run] Would write {repo / 'gpx' / f'{slug}.gpx'}")
        print(f"[dry-run] Would render {repo / 'png' / f'{slug}.png'}")
        print(f"[dry-run] Would render {repo / 'thumb' / f'{slug}.png'}")
        print("[dry-run] Would add routes.json entry:")
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        return 0

    gpx_out = repo / "gpx" / f"{slug}.gpx"
    png_out = repo / "png" / f"{slug}.png"
    thumb_out = repo / "thumb" / f"{slug}.png"
    write_clean_gpx(gpx_out, final_name, pts)
    render_png(pts, f"{km_int} km · {final_name}", png_out)
    make_thumb(png_out, thumb_out)

    routes.append(entry)
    routes.sort(key=lambda r: (r["km"], str(r["id"])))
    data["routes"] = routes
    routes_json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    subprocess.run(
        ["git", "-C", str(repo), "add", f"gpx/{slug}.gpx", f"png/{slug}.png", f"thumb/{slug}.png", "routes.json"],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-m", f"Add route {slug}: {final_name}"],
        check=True,
    )
    if not args.no_push:
        subprocess.run(["git", "-C", str(repo), "push", "origin", "main"], check=True)

    with connect(args.data_dir) as conn:
        conn.execute(
            """
            UPDATE submissions
            SET status = 'approved', decided_at = ?, published_route_id = ?, decision_note = ?
            WHERE id = ?
            """,
            (utc_now_iso(), slug, args.note or None, args.id),
        )
        conn.commit()

    q_deleted = _delete_file(_find_quarantine(args.data_dir, row))
    print(f"Approved {args.id} as route '{slug}' ({len(pts)} pts, {km_exact:.2f} km).")
    print(f"Quarantined original deleted: {q_deleted}")
    return 0


def cmd_reject(args: argparse.Namespace) -> int:
    with connect(args.data_dir) as conn:
        row = conn.execute("SELECT * FROM submissions WHERE id = ?", (args.id,)).fetchone()
        if not row:
            print(f"Submission not found: {args.id}", file=sys.stderr)
            return 1
        conn.execute(
            """
            UPDATE submissions
            SET status = 'rejected', decided_at = ?, decision_note = ?
            WHERE id = ?
            """,
            (utc_now_iso(), args.reason or None, args.id),
        )
        conn.commit()

    q_deleted = _delete_file(_find_quarantine(args.data_dir, row))
    s_deleted = _delete_file(_find_sanitized(args.data_dir, row["id"]))
    print(f"Rejected {args.id}. Quarantine deleted: {q_deleted}, sanitized GPX deleted: {s_deleted}")
    return 0


def cmd_delete(args: argparse.Namespace) -> int:
    with connect(args.data_dir) as conn:
        row = conn.execute("SELECT * FROM submissions WHERE id = ?", (args.id,)).fetchone()
        if not row:
            print(f"Submission not found: {args.id}", file=sys.stderr)
            return 1
        conn.execute("DELETE FROM submissions WHERE id = ?", (args.id,))
        conn.commit()

    q_deleted = _delete_file(_find_quarantine(args.data_dir, row))
    s_deleted = _delete_file(_find_sanitized(args.data_dir, row["id"]))
    print(f"Deleted {args.id}. Quarantine deleted: {q_deleted}, sanitized GPX deleted: {s_deleted}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Review Spree route submissions")
    p.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    p.add_argument("--repo-dir", type=Path, default=DEFAULT_REPO_DIR)
    sub = p.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List submissions")
    p_list.add_argument("--status", choices=("pending", "approved", "rejected", "all"), default="pending")
    p_list.add_argument("--show-email", action="store_true", help="Include private contact email column")
    p_list.set_defaults(func=cmd_list)

    p_show = sub.add_parser("show", help="Show submission details and preview info")
    p_show.add_argument("id")
    p_show.set_defaults(func=cmd_show)

    p_approve = sub.add_parser("approve", help="Approve and publish submission to marcust/spree-routes")
    p_approve.add_argument("id")
    p_approve.add_argument("--route-id", required=True, help="Slug for gpx/<id>.gpx, png/<id>.png, routes.json")
    p_approve.add_argument("--name", help="Override suggested route name")
    p_approve.add_argument("--km", type=int, help="Override integer display km")
    p_approve.add_argument("--note", help="Optional reviewer note")
    p_approve.add_argument("--base-url", default=DEFAULT_BASE_URL)
    p_approve.add_argument("--no-push", action="store_true")
    p_approve.add_argument("--dry-run", action="store_true")
    p_approve.set_defaults(func=cmd_approve)

    p_reject = sub.add_parser("reject", help="Reject submission and delete original file")
    p_reject.add_argument("id")
    p_reject.add_argument("--reason", help="Optional rejection reason")
    p_reject.set_defaults(func=cmd_reject)

    p_delete = sub.add_parser("delete", help="Permanently delete a submission row and its files")
    p_delete.add_argument("id")
    p_delete.set_defaults(func=cmd_delete)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
