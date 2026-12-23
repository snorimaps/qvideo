# -*- coding: utf-8 -*-
# Author: Srikanth Nori
# GeoVista Technologies - geovista[dot]in
"""Pure-Python GPX 1.0/1.1 parser with smooth timestamp interpolation."""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import List, Optional, Tuple
import xml.etree.ElementTree as ET


_EARTH_RADIUS_M = 6371000.0


@dataclass
class TrackPoint:
    """Single georeferenced track point (optionally interpolated)."""

    lat: float
    lon: float
    time: Optional[datetime] = None  # UTC
    ele: Optional[float] = None
    speed_mps: Optional[float] = None
    course_deg: Optional[float] = None
    elapsed_sec: float = 0.0  # seconds from start of track


def _parse_iso_time(text: str) -> Optional[datetime]:
    """Parse GPX ISO-8601 UTC timestamp safely on Python 3.9–3.13."""
    if not text:
        return None
    s = text.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters between two WGS84 coordinates."""
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp * 0.5) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl * 0.5) ** 2
    return 2.0 * _EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def initial_bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Forward azimuth in degrees [0, 360) from point 1 to point 2."""
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def _lerp_angle_deg(a: float, b: float, t: float) -> float:
    """Shortest-arc linear interpolation between two angles in degrees."""
    diff = (b - a + 540.0) % 360.0 - 180.0
    return (a + diff * t) % 360.0


def _local_tag(tag: str) -> str:
    """Strip XML namespace from an ElementTree tag."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _child_text(elem: ET.Element, name: str) -> Optional[str]:
    """Find direct child text by local tag name (namespace-agnostic)."""
    for child in elem:
        if _local_tag(child.tag) == name and child.text:
            return child.text.strip()
    return None


class GpxTrack:
    """Parsed GPX track supporting O(log n) interpolation and nearest lookup."""

    def __init__(self, path: str, points: List[TrackPoint]):
        self.path = path
        self.points: List[TrackPoint] = points
        self._elapsed: List[float] = [p.elapsed_sec for p in points]

    @property
    def is_empty(self) -> bool:
        return len(self.points) == 0

    @property
    def start_time(self) -> Optional[datetime]:
        return self.points[0].time if self.points and self.points[0].time else None

    @property
    def end_time(self) -> Optional[datetime]:
        return self.points[-1].time if self.points and self.points[-1].time else None

    @property
    def duration_sec(self) -> float:
        return self.points[-1].elapsed_sec if self.points else 0.0

    @property
    def has_timestamps(self) -> bool:
        return bool(self.points and self.points[0].time is not None)

    @property
    def bounds(self) -> Optional[Tuple[float, float, float, float]]:
        """Return ``(min_lon, min_lat, max_lon, max_lat)`` or ``None``."""
        if not self.points:
            return None
        lats = [p.lat for p in self.points]
        lons = [p.lon for p in self.points]
        return min(lons), min(lats), max(lons), max(lats)

    def interpolate_at_elapsed(self, elapsed_sec: float) -> Tuple[Optional[TrackPoint], bool]:
        """Interpolate a track point at ``elapsed_sec`` from track start.

        Returns ``(point, in_range)`` where ``in_range`` is False if clamped to
        the start or end of the track.
        """
        if not self.points:
            return None, False
        if len(self.points) == 1:
            in_range = abs(elapsed_sec) < 1.0
            return self.points[0], in_range

        if elapsed_sec < 0.0:
            return self.points[0], False
        if elapsed_sec > self.duration_sec:
            return self.points[-1], False

        idx = bisect_right(self._elapsed, elapsed_sec)
        if idx <= 0:
            return self.points[0], True
        if idx >= len(self.points):
            return self.points[-1], True

        p0 = self.points[idx - 1]
        p1 = self.points[idx]
        dt = p1.elapsed_sec - p0.elapsed_sec
        if dt <= 0.0:
            return p0, True
        t = (elapsed_sec - p0.elapsed_sec) / dt

        lat = p0.lat + (p1.lat - p0.lat) * t
        lon = p0.lon + (p1.lon - p0.lon) * t
        ele = (p0.ele + (p1.ele - p0.ele) * t) if (p0.ele is not None and p1.ele is not None) else p0.ele
        speed = (
            p0.speed_mps + (p1.speed_mps - p0.speed_mps) * t
            if (p0.speed_mps is not None and p1.speed_mps is not None)
            else p0.speed_mps
        )
        course = (
            _lerp_angle_deg(p0.course_deg, p1.course_deg, t)
            if (p0.course_deg is not None and p1.course_deg is not None)
            else (p0.course_deg if p0.course_deg is not None else p1.course_deg)
        )
        utc_time = None
        if p0.time is not None and p1.time is not None:
            utc_time = p0.time + (p1.time - p0.time) * t

        return TrackPoint(
            lat=lat,
            lon=lon,
            time=utc_time,
            ele=ele,
            speed_mps=speed,
            course_deg=course,
            elapsed_sec=elapsed_sec,
        ), True

    def first_motion_elapsed(self, speed_threshold_mps: float = 1.0) -> Optional[float]:
        """Return the elapsed time (seconds) where speed first exceeds threshold.

        Useful for aligning a video's start-of-motion frame to the GPX track.
        """
        if not self.points:
            return None
        for p in self.points:
            if p.speed_mps is not None and p.speed_mps >= speed_threshold_mps:
                return p.elapsed_sec
        return self.points[0].elapsed_sec

    def nearest_elapsed_for_latlon(self, lat: float, lon: float) -> Tuple[float, float]:
        """Find the elapsed time (seconds) of the closest track segment point.

        Returns ``(elapsed_sec, distance_m)``.
        """
        if not self.points:
            return 0.0, float("inf")
        if len(self.points) == 1:
            return self.points[0].elapsed_sec, haversine_m(lat, lon, self.points[0].lat, self.points[0].lon)

        cos_lat = max(0.01, math.cos(math.radians(lat)))
        best_dist = float("inf")
        best_elapsed = 0.0

        # Project point onto each segment in local equirectangular meters
        for i in range(len(self.points) - 1):
            a = self.points[i]
            b = self.points[i + 1]
            ax = (a.lon - lon) * 111320.0 * cos_lat
            ay = (a.lat - lat) * 110540.0
            bx = (b.lon - lon) * 111320.0 * cos_lat
            by = (b.lat - lat) * 110540.0
            dx = bx - ax
            dy = by - ay
            seg_len_sq = dx * dx + dy * dy
            if seg_len_sq > 0.0:
                t = -(ax * dx + ay * dy) / seg_len_sq
                t = max(0.0, min(1.0, t))
            else:
                t = 0.0
            px = ax + t * dx
            py = ay + t * dy
            dist = math.hypot(px, py)
            if dist < best_dist:
                best_dist = dist
                best_elapsed = a.elapsed_sec + t * (b.elapsed_sec - a.elapsed_sec)

        return best_elapsed, best_dist

    @classmethod
    def from_file(cls, path: str) -> "GpxTrack":
        """Load a GPX 1.0 or 1.1 file from disk."""
        tree = ET.parse(path)
        root = tree.getroot()

        raw_points: List[TrackPoint] = []
        for elem in root.iter():
            tag = _local_tag(elem.tag)
            if tag not in ("trkpt", "rtept"):
                continue
            lat_s = elem.attrib.get("lat")
            lon_s = elem.attrib.get("lon")
            if lat_s is None or lon_s is None:
                continue
            try:
                lat = float(lat_s)
                lon = float(lon_s)
            except ValueError:
                continue

            ele_s = _child_text(elem, "ele")
            speed_s = _child_text(elem, "speed")
            course_s = _child_text(elem, "course")
            time_s = _child_text(elem, "time")

            ele = float(ele_s) if ele_s is not None else None
            speed = float(speed_s) if speed_s is not None else None
            course = float(course_s) if course_s is not None else None
            dt = _parse_iso_time(time_s) if time_s is not None else None

            raw_points.append(
                TrackPoint(lat=lat, lon=lon, time=dt, ele=ele, speed_mps=speed, course_deg=course)
            )

        if not raw_points:
            return cls(path, [])

        # Sort by UTC time when timestamps are available
        has_time = all(p.time is not None for p in raw_points)
        if has_time:
            raw_points.sort(key=lambda p: p.time)
            t0 = raw_points[0].time
            for p in raw_points:
                p.elapsed_sec = (p.time - t0).total_seconds()
        else:
            for i, p in enumerate(raw_points):
                p.elapsed_sec = float(i)

        # Backfill missing course & speed from consecutive coordinates
        for i in range(len(raw_points)):
            curr = raw_points[i]
            if i < len(raw_points) - 1:
                nxt = raw_points[i + 1]
                dist = haversine_m(curr.lat, curr.lon, nxt.lat, nxt.lon)
                dt = nxt.elapsed_sec - curr.elapsed_sec
                if curr.course_deg is None and dist > 0.2:
                    curr.course_deg = initial_bearing_deg(curr.lat, curr.lon, nxt.lat, nxt.lon)
                if curr.speed_mps is None and dt > 0.0:
                    curr.speed_mps = dist / dt
            elif i > 0:
                prev = raw_points[i - 1]
                if curr.course_deg is None:
                    curr.course_deg = prev.course_deg
                if curr.speed_mps is None:
                    curr.speed_mps = prev.speed_mps

        return cls(path, raw_points)
