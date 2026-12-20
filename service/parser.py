"""Content-based route parser, validator, metrics calculator, and geometry-only sanitizer.

Supports GPX, TCX, and FIT uploads up to 10 MB. Format is detected strictly from file
content (never filename extension). XML parsing disables DTDs, entities, and external
references via defusedxml. Output GPX contains only <trkpt lat="..." lon="..."/> geometry
with zero heart rate, timestamps, elevation, extensions, device/creator metadata, or PII.
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass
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


def _parse_fit(data: bytes) -> list[list[tuple[float, float]]]:
    points: list[tuple[float, float]] = []
    try:
        with fitdecode.FitReader(
            io.BytesIO(data),
            check_crc=fitdecode.CrcCheck.ENABLED,
        ) as reader:
            for frame in reader:
                if not isinstance(frame, fitdecode.FitDataMessage):
                    continue
                if frame.name != "record":
                    continue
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
    except Exception as exc:
        if isinstance(exc, RouteValidationError):
            raise
        raise RouteValidationError(f"Invalid or corrupted FIT file: {exc}") from exc

    if not points:
        raise RouteValidationError("FIT file contains no GPS position records.")
    return [points]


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

    if _is_fit_content(data):
        fmt = "fit"
        segments = _parse_fit(data)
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
    )
