"""Content-based route parser, validator, metrics calculator, geometry-only sanitizer,
and FIT workout extractor.

Supports GPX, TCX, and FIT uploads up to 10 MB. Format is detected strictly from file
content (never filename extension). XML parsing disables DTDs, entities, and external
references via defusedxml. Output GPX contains only <trkpt lat="..." lon="..."/> geometry
with zero heart rate, timestamps, elevation, extensions, device/creator metadata, or PII.

When an uploaded FIT file contains workout/workout_step messages (e.g. from Spree),
structured step metadata and intervals.icu-style workout text are extracted separately
for reviewer inspection. Event IDs, timestamps, and measured lap heart rate are stripped.
"""
from __future__ import annotations

import io
import json
import math
from dataclasses import dataclass
from typing import Any
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

import defusedxml.ElementTree as DefusedET
from defusedxml.common import DefusedXmlException
import fitdecode

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MIN_POINTS = 2
MIN_DISTANCE_KM = 0.05
SEMICIRCLES_TO_DEGREES = 180.0 / (2**31)
FIT_INVALID_SINT32 = (0x7FFFFFFF, -0x80000000)
EARTH_RADIUS_KM = 6371.0088


class RouteValidationError(ValueError):
    """Raised when an uploaded file fails format, safety, or GPS track validation."""


@dataclass(frozen=True)
class ParsedRoute:
    format: str
    segments: list[list[tuple[float, float]]]
    km: float
    bbox: tuple[float, float, float, float]  # (south, west, north, east)
    point_count: int
    sanitized_gpx: str
    workout_json: str | None = None
    workout_text: str | None = None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _valid_coord(lat: float, lon: float) -> bool:
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return False
    if lat == 0.0 and lon == 0.0:
        return False
    return True


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    sin_dlat = math.sin(dlat / 2.0)
    sin_dlon = math.sin(dlon / 2.0)
    h = sin_dlat * sin_dlat + math.cos(lat1) * math.cos(lat2) * sin_dlon * sin_dlon
    return 2.0 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))


def _is_fit_content(data: bytes) -> bool:
    return len(data) >= 14 and data[0] in (12, 14) and data[8:12] == b".FIT"


def _fmt_num(v: float) -> str:
    if abs(v - round(v)) < 1e-6:
        return str(int(round(v)))
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _dur_text(seconds: int) -> str:
    s = max(0, int(seconds))
    out = []
    if s >= 3600:
        out.append(f"{s // 3600}h")
    rem = s % 3600
    if rem >= 60:
        out.append(f"{rem // 60}m")
    if s % 60 > 0 or s == 0:
        out.append(f"{s % 60}s")
    return "".join(out)


def _pace_text(speed_mps: float) -> str:
    total_s = max(1, round(1000.0 / speed_mps))
    return f"{total_s // 60}:{total_s % 60:02d}"


def _fld(msg: fitdecode.FitDataMessage, name: str) -> Any:
    if not msg.has_field(name):
        return None
    val = msg.get_value(name)
    return val


def _as_float(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
        return float(val)
    return None


def _as_int(val: Any) -> int | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
        return int(round(val))
    return None


def _as_str(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def _step_to_icu_line(st: dict[str, Any]) -> str | None:
    dist_m = st.get("distance_m")
    dur_s = st.get("duration_s")
    if dur_s is None and st.get("hr_end_below") is not None:
        dur_s = st.get("hr_end_max_s")
    if dur_s is None:
        dur_s = st.get("planned_duration_s")

    if dist_m is None and dur_s is None:
        return None

    parts = ["-"]
    name = st.get("name")
    if name:
        parts.append(str(name))
    if dist_m is not None:
        if dist_m >= 1000.0:
            parts.append(f"{_fmt_num(dist_m / 1000.0)}km")
        else:
            parts.append(f"{int(round(dist_m))}mtr")
    elif dur_s is not None:
        parts.append(_dur_text(int(round(dur_s))))

    pace = st.get("pace")
    if isinstance(pace, dict):
        if pace.get("target_pace"):
            parts.append(f"{pace['target_pace']}/km Pace")
        elif pace.get("fast_pace") and pace.get("slow_pace"):
            parts.append(f"{pace['fast_pace']}-{pace['slow_pace']}/km Pace")

    hr = st.get("hr")
    if isinstance(hr, dict):
        zone = hr.get("zone")
        if zone is not None:
            parts.append(f"Z{int(zone)} HR")
        elif hr.get("low") is not None and hr.get("high") is not None:
            parts.append(f"{int(hr['low'])}-{int(hr['high'])}bpm")

    return " ".join(parts)


def _build_workout_text(steps: list[dict[str, Any]]) -> str | None:
    # Handle generic FIT repeat_until_steps_cmplt markers by mapping step index -> (from_idx, count).
    by_idx = {st["index"]: i for i, st in enumerate(steps) if "index" in st}
    repeat_ranges: dict[int, tuple[int, int]] = {}
    for pos, st in enumerate(steps):
        if st.get("duration_type") == "repeat_until_steps_cmplt":
            start_ref = st.get("repeat_from")
            reps = st.get("repeat_count")
            if start_ref is not None and reps and reps > 1 and start_ref in by_idx:
                start_pos = by_idx[start_ref]
                if start_pos < pos:
                    repeat_ranges[start_pos] = (pos, reps)

    out: list[str] = []
    i = 0
    while i < len(steps):
        st = steps[i]
        if st.get("duration_type") == "repeat_until_steps_cmplt":
            i += 1
            continue

        # Generic FIT repeat block
        if i in repeat_ranges:
            end_pos, reps = repeat_ranges[i]
            inner_lines = []
            for j in range(i, end_pos):
                if steps[j].get("duration_type") == "repeat_until_steps_cmplt":
                    continue
                line = _step_to_icu_line(steps[j])
                if line:
                    inner_lines.append(line)
            if inner_lines:
                if out and out[-1] != "":
                    out.append("")
                out.append(f"{reps}x")
                out.extend(inner_lines)
                out.append("")
            i = end_pos + 1
            continue

        # Spree flattened repeat block (spree_step_block / spree_step_rep / spree_step_reps)
        block = st.get("block")
        reps = st.get("reps")
        if block is not None and reps is not None and reps > 1:
            group: list[dict[str, Any]] = []
            j = i
            while j < len(steps) and steps[j].get("block") == block:
                group.append(steps[j])
                j += 1
            first_rep = [g for g in group if g.get("rep") == 1] or group[:1]
            inner_lines = [ln for ln in (_step_to_icu_line(g) for g in first_rep) if ln]
            if inner_lines:
                if out and out[-1] != "":
                    out.append("")
                out.append(f"{int(reps)}x")
                out.extend(inner_lines)
                out.append("")
            i = j
            continue

        line = _step_to_icu_line(st)
        if line:
            out.append(line)
        i += 1

    while out and out[-1] == "":
        out.pop()
    text = "\n".join(out).strip()
    return text or None


def _extract_fit_workout(
    workout_msg: fitdecode.FitDataMessage | None,
    step_msgs: list[fitdecode.FitDataMessage],
    lap_count: int,
    matched_step_laps: int,
) -> tuple[str | None, str | None]:
    if not step_msgs:
        return None, None

    ordered = sorted(
        enumerate(step_msgs),
        key=lambda pair: (_as_int(_fld(pair[1], "message_index")) if _as_int(_fld(pair[1], "message_index")) is not None else pair[0]),
    )

    steps: list[dict[str, Any]] = []
    non_control_count = 0

    for pos, (_, sm) in enumerate(ordered):
        msg_idx = _as_int(_fld(sm, "message_index"))
        dur_type = _as_str(_fld(sm, "duration_type"))
        intensity = _as_str(_fld(sm, "intensity"))
        target_type = _as_str(_fld(sm, "target_type"))
        raw_name = _as_str(_fld(sm, "spree_step_name_full")) or _as_str(_fld(sm, "wkt_step_name"))
        name = raw_name or (None if dur_type == "repeat_until_steps_cmplt" else f"Step {pos + 1}")

        kind = _as_str(_fld(sm, "spree_step_kind"))
        if not kind and dur_type != "repeat_until_steps_cmplt":
            if intensity in ("warmup", "cooldown"):
                kind = "EASY"
            elif intensity in ("recovery", "rest"):
                kind = "RECOVERY"
            elif target_type in (None, "open"):
                kind = "EASY"
            else:
                kind = "HARD"

        dist_m = _as_float(_fld(sm, "spree_step_distance"))
        if dist_m is None and dur_type == "distance":
            dist_m = _as_float(_fld(sm, "duration_distance"))

        dur_s = _as_float(_fld(sm, "spree_step_duration"))
        if dur_s is None and dur_type == "time":
            dur_s = _as_float(_fld(sm, "duration_time"))

        planned_dur_s = _as_float(_fld(sm, "spree_step_planned_duration"))

        hr_end_below = _as_int(_fld(sm, "spree_step_hr_end_below"))
        if hr_end_below is None and dur_type == "hr_less_than":
            dhr = _as_int(_fld(sm, "duration_hr"))
            if dhr is not None and dhr > 100:
                hr_end_below = dhr - 100
        hr_end_max_s = _as_float(_fld(sm, "spree_step_hr_end_max"))

        # Pace / speed band
        sp_low = _as_float(_fld(sm, "spree_step_speed_low"))
        sp_high = _as_float(_fld(sm, "spree_step_speed_high"))
        sp_target = _as_float(_fld(sm, "spree_step_speed_target"))
        if (sp_low is None or sp_high is None) and target_type == "speed":
            sp_low = _as_float(_fld(sm, "custom_target_speed_low"))
            sp_high = _as_float(_fld(sm, "custom_target_speed_high"))
        pace: dict[str, Any] | None = None
        if sp_low is not None and sp_high is not None and sp_low > 0 and sp_high > 0:
            slow_mps = min(sp_low, sp_high)
            fast_mps = max(sp_low, sp_high)
            pace = {
                "slow_mps": round(slow_mps, 3),
                "fast_mps": round(fast_mps, 3),
                "slow_pace": _pace_text(slow_mps),
                "fast_pace": _pace_text(fast_mps),
            }
            if sp_target is not None and sp_target > 0:
                pace["target_mps"] = round(sp_target, 3)
                pace["target_pace"] = _pace_text(sp_target)

        # HR band (prefer zone label in text so personal bpm numbers are not published)
        hr_low = _as_int(_fld(sm, "spree_step_hr_low"))
        hr_high = _as_int(_fld(sm, "spree_step_hr_high"))
        hr_zone = _as_int(_fld(sm, "spree_step_hr_zone"))
        hr_is_cap_raw = _as_int(_fld(sm, "spree_step_hr_is_cap"))
        if (hr_low is None or hr_high is None) and target_type == "heart_rate":
            std_lo = _as_int(_fld(sm, "custom_target_heart_rate_low"))
            std_hi = _as_int(_fld(sm, "custom_target_heart_rate_high"))
            if std_lo is not None and std_hi is not None and std_lo > 100 and std_hi > 100:
                hr_low = std_lo - 100
                hr_high = std_hi - 100
        hr: dict[str, Any] | None = None
        if hr_zone is not None or (hr_low is not None and hr_high is not None):
            hr = {}
            if hr_low is not None:
                hr["low"] = hr_low
            if hr_high is not None:
                hr["high"] = hr_high
            if hr_is_cap_raw == 1:
                hr["is_cap"] = True
            if hr_zone is not None:
                hr["zone"] = hr_zone

        st_dict: dict[str, Any] = {
            "index": msg_idx if msg_idx is not None else pos,
        }
        if name:
            st_dict["name"] = name
        if intensity:
            st_dict["intensity"] = intensity
        if kind:
            st_dict["kind"] = kind
        if dur_type:
            st_dict["duration_type"] = dur_type
        if dist_m is not None:
            st_dict["distance_m"] = round(dist_m, 1)
        if dur_s is not None:
            st_dict["duration_s"] = round(dur_s, 1)
        if planned_dur_s is not None:
            st_dict["planned_duration_s"] = round(planned_dur_s, 1)
        if hr_end_below is not None:
            st_dict["hr_end_below"] = hr_end_below
        if hr_end_max_s is not None:
            st_dict["hr_end_max_s"] = round(hr_end_max_s, 1)
        if pace:
            st_dict["pace"] = pace
        if hr:
            st_dict["hr"] = hr

        rep = _as_int(_fld(sm, "spree_step_rep"))
        reps = _as_int(_fld(sm, "spree_step_reps"))
        block = _as_int(_fld(sm, "spree_step_block"))
        if rep is not None:
            st_dict["rep"] = rep
        if reps is not None:
            st_dict["reps"] = reps
        if block is not None:
            st_dict["block"] = block

        if dur_type == "repeat_until_steps_cmplt":
            r_from = _as_int(_fld(sm, "duration_step"))
            r_cnt = _as_int(_fld(sm, "repeat_steps"))
            if r_from is not None:
                st_dict["repeat_from"] = r_from
            if r_cnt is not None:
                st_dict["repeat_count"] = r_cnt
        else:
            non_control_count += 1

        if _as_int(_fld(sm, "spree_step_progression")) == 1:
            st_dict["progression"] = True
        if _as_int(_fld(sm, "spree_step_trial")) == 1:
            st_dict["trial"] = True

        steps.append(st_dict)

    workout_dict: dict[str, Any] = {
        "category": (_as_str(_fld(workout_msg, "spree_wkt_category")) if workout_msg else None) or "WORKOUT",
        "step_count": non_control_count,
        "lap_count": lap_count,
        "matched_step_laps": matched_step_laps,
        "steps": steps,
    }
    if workout_msg:
        wkt_name = _as_str(_fld(workout_msg, "wkt_name"))
        if wkt_name:
            workout_dict["name"] = wkt_name[:100]
        sport = _as_str(_fld(workout_msg, "spree_wkt_sport")) or _as_str(_fld(workout_msg, "sport"))
        if sport:
            workout_dict["sport"] = sport
        p_dist = _as_float(_fld(workout_msg, "spree_wkt_planned_distance"))
        p_dur = _as_float(_fld(workout_msg, "spree_wkt_planned_duration"))
        if p_dist is not None:
            workout_dict["planned_distance_m"] = round(p_dist, 1)
        if p_dur is not None:
            workout_dict["planned_duration_s"] = round(p_dur, 1)

    workout_text = _build_workout_text(steps)
    return json.dumps(workout_dict, ensure_ascii=False), workout_text


def _parse_fit(data: bytes) -> tuple[list[list[tuple[float, float]]], str | None, str | None]:
    points: list[tuple[float, float]] = []
    workout_msg: fitdecode.FitDataMessage | None = None
    step_msgs: list[fitdecode.FitDataMessage] = []
    lap_count = 0
    matched_step_laps = 0

    try:
        with fitdecode.FitReader(
            io.BytesIO(data),
            check_crc=fitdecode.CrcCheck.ENABLED,
        ) as reader:
            for frame in reader:
                if not isinstance(frame, fitdecode.FitDataMessage):
                    continue
                if frame.name == "record":
                    if not (frame.has_field("position_lat") and frame.has_field("position_long")):
                        continue
                    raw_lat = frame.get_raw_value("position_lat")
                    raw_lon = frame.get_raw_value("position_long")
                    if not (isinstance(raw_lat, int) and isinstance(raw_lon, int)):
                        continue
                    if raw_lat in FIT_INVALID_SINT32 or raw_lon in FIT_INVALID_SINT32:
                        continue
                    lat = raw_lat * SEMICIRCLES_TO_DEGREES
                    lon = raw_lon * SEMICIRCLES_TO_DEGREES
                    if _valid_coord(lat, lon):
                        points.append((lat, lon))
                elif frame.name == "workout" and workout_msg is None:
                    workout_msg = frame
                elif frame.name == "workout_step":
                    step_msgs.append(frame)
                elif frame.name == "lap":
                    lap_count += 1
                    if frame.has_field("wkt_step_index") and frame.get_value("wkt_step_index") is not None:
                        matched_step_laps += 1
    except Exception as exc:
        if isinstance(exc, RouteValidationError):
            raise
        raise RouteValidationError(f"Invalid or corrupted FIT file: {exc}") from exc

    if not points:
        raise RouteValidationError("FIT file contains no GPS position records.")

    workout_json, workout_text = _extract_fit_workout(
        workout_msg, step_msgs, lap_count, matched_step_laps
    )
    return [points], workout_json, workout_text


def _parse_gpx(root: ET.Element) -> list[list[tuple[float, float]]]:
    segments: list[list[tuple[float, float]]] = []
    for trk in root.iter():
        if _local(trk.tag) != "trk":
            continue
        for child in trk:
            if _local(child.tag) != "trkseg":
                continue
            seg: list[tuple[float, float]] = []
            for pt in child:
                if _local(pt.tag) != "trkpt":
                    continue
                lat_s = pt.attrib.get("lat")
                lon_s = pt.attrib.get("lon")
                if lat_s is None or lon_s is None:
                    continue
                try:
                    lat = float(lat_s)
                    lon = float(lon_s)
                except ValueError:
                    continue
                if _valid_coord(lat, lon):
                    seg.append((lat, lon))
            if seg:
                segments.append(seg)

    if not segments:
        raise RouteValidationError("GPX file contains no valid GPS track points.")
    return segments


def _parse_tcx(root: ET.Element) -> list[list[tuple[float, float]]]:
    segments: list[list[tuple[float, float]]] = []
    for elem in root.iter():
        if _local(elem.tag) != "Track":
            continue
        seg: list[tuple[float, float]] = []
        for tp in elem:
            if _local(tp.tag) != "Trackpoint":
                continue
            pos = next((c for c in tp if _local(c.tag) == "Position"), None)
            if pos is None:
                continue
            lat_el = next((c for c in pos if _local(c.tag) == "LatitudeDegrees"), None)
            lon_el = next((c for c in pos if _local(c.tag) == "LongitudeDegrees"), None)
            if lat_el is None or lon_el is None or not lat_el.text or not lon_el.text:
                continue
            try:
                lat = float(lat_el.text.strip())
                lon = float(lon_el.text.strip())
            except ValueError:
                continue
            if _valid_coord(lat, lon):
                seg.append((lat, lon))
        if seg:
            segments.append(seg)

    if not segments:
        raise RouteValidationError("TCX file contains no valid GPS track points.")
    return segments


def build_sanitized_gpx(name: str, segments: list[list[tuple[float, float]]]) -> str:
    safe_name = escape(name.strip() or "Route")
    seg_blocks = []
    for seg in segments:
        pts_xml = "\n".join(f'      <trkpt lat="{lat:.6f}" lon="{lon:.6f}"/>' for lat, lon in seg)
        seg_blocks.append(f"    <trkseg>\n{pts_xml}\n    </trkseg>")
    segs_joined = "\n".join(seg_blocks)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<gpx version="1.1" creator="spree-routes" xmlns="http://www.topografix.com/GPX/1/1">\n'
        "  <trk>\n"
        f"    <name>{safe_name}</name>\n"
        f"{segs_joined}\n"
        "  </trk>\n"
        "</gpx>\n"
    )


def detect_and_parse(data: bytes, route_name: str) -> ParsedRoute:
    if not data:
        raise RouteValidationError("Uploaded file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise RouteValidationError("File exceeds the 10 MB size limit.")

    workout_json: str | None = None
    workout_text: str | None = None

    if _is_fit_content(data):
        fmt = "fit"
        segments, workout_json, workout_text = _parse_fit(data)
    else:
        stripped = data.removeprefix(b"\xef\xbb\xbf").lstrip()
        if b"\x00" in data or not stripped.startswith(b"<"):
            raise RouteValidationError(
                "Unsupported file format. Only GPX, TCX, and FIT files are accepted."
            )
        try:
            root = DefusedET.fromstring(
                data,
                forbid_dtd=True,
                forbid_entities=True,
                forbid_external=True,
            )
        except (DefusedXmlException, ET.ParseError) as exc:
            raise RouteValidationError(f"Invalid or unsafe XML file: {exc}") from exc

        root_name = _local(root.tag)
        if root_name == "gpx":
            fmt = "gpx"
            segments = _parse_gpx(root)
        elif root_name == "TrainingCenterDatabase":
            fmt = "tcx"
            segments = _parse_tcx(root)
        else:
            raise RouteValidationError(
                "Unsupported file format. Only GPX, TCX, and FIT files are accepted."
            )

    all_pts = [pt for seg in segments for pt in seg]
    point_count = len(all_pts)
    if point_count < MIN_POINTS:
        raise RouteValidationError("Track must contain at least 2 valid GPS points.")

    total_km = 0.0
    for seg in segments:
        for i in range(1, len(seg)):
            total_km += haversine_km(seg[i - 1], seg[i])

    if total_km < MIN_DISTANCE_KM:
        raise RouteValidationError(
            f"Track is too short ({total_km:.3f} km). Minimum length is {MIN_DISTANCE_KM:.2f} km."
        )

    lats = [p[0] for p in all_pts]
    lons = [p[1] for p in all_pts]
    bbox = (
        round(min(lats), 6),
        round(min(lons), 6),
        round(max(lats), 6),
        round(max(lons), 6),
    )
    sanitized_gpx = build_sanitized_gpx(route_name, segments)

    return ParsedRoute(
        format=fmt,
        segments=segments,
        km=round(total_km, 2),
        bbox=bbox,
        point_count=point_count,
        sanitized_gpx=sanitized_gpx,
        workout_json=workout_json,
        workout_text=workout_text,
    )
