"""Route privacy for anything shown to people (COCH-25): trim the ends, then a summary polyline.

A run usually starts and ends at home. Before a route is shown anywhere, every point within
`trim_m` of the start or the end is dropped, together with the first and last `trim_m` metres
along the route. Dropping points is not enough on its own: two kept points on either side of home
(an 8-shaped run through home, or sparse GPS) would be joined by a line straight across it. So the
kept points are cut into runs wherever the line between two neighbours comes closer than `trim_m`
to the start or the end, and only the longest run is shown. Simplifying that run never draws a
shortcut that comes closer either. The result is encoded as a Google encoded polyline
(precision 5). The untrimmed route stays in the database only to redo this when the athlete
changes `privacy_trim_m`; it is never returned.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

EARTH_RADIUS_M = 6_371_008.8
# A summary line for a small map: ~5 m detail is invisible there and keeps long runs short.
SIMPLIFY_TOLERANCE_M = 5.0
# Douglas-Peucker is quadratic in the worst case (a zigzag): cap its input so an adversarial
# 100k-point upload costs well under a second. 2000 points is one every ~20 m on a marathon.
MAX_SIMPLIFY_INPUT = 2000

LatLon = tuple[float, float]


def distance_m(a: LatLon, b: LatLon) -> float:
    """Great-circle distance (haversine), metres."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def _local_xy(origin: LatLon, p: LatLon) -> tuple[float, float]:
    """`p` in metres east and north of `origin` (flat projection, fine at route scale)."""
    scale = math.radians(1) * EARTH_RADIUS_M
    east = (p[1] - origin[1]) * scale * math.cos(math.radians(origin[0]))
    return east, (p[0] - origin[0]) * scale


def segment_distance_m(p: LatLon, a: LatLon, b: LatLon) -> float:
    """Shortest distance from `p` to the straight segment a-b, metres."""
    (ax, ay), (bx, by) = _local_xy(p, a), _local_xy(p, b)
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length2))
    return math.hypot(ax + t * dx, ay + t * dy)


def _clear(a: LatLon, b: LatLon, avoid: Sequence[LatLon], clearance_m: float) -> bool:
    return all(segment_distance_m(p, a, b) >= clearance_m for p in avoid)


def _length_m(points: Sequence[LatLon]) -> float:
    return sum(distance_m(a, b) for a, b in zip(points, points[1:], strict=False))


def safe_runs(points: Sequence[LatLon], trim_m: float) -> list[list[LatLon]]:
    """The pieces of a route that may be drawn: every point at least `trim_m` from the start and
    the end and past the first / before the last `trim_m` metres along the route, cut wherever
    the line between two neighbours passes closer than `trim_m` to the start or the end."""
    if len(points) < 2:
        return []
    start, end = points[0], points[-1]
    along = [0.0]
    for prev, cur in zip(points, points[1:], strict=False):
        along.append(along[-1] + distance_m(prev, cur))
    total = along[-1]
    runs: list[list[LatLon]] = []
    current: list[LatLon] = []
    for p, s in zip(points, along, strict=True):
        ok = (
            s >= trim_m
            and total - s >= trim_m
            and distance_m(p, start) >= trim_m
            and distance_m(p, end) >= trim_m
        )
        if current and (not ok or not _clear(current[-1], p, (start, end), trim_m)):
            runs.append(current)
            current = []
        if ok:
            current.append(p)
    runs.append(current)
    return [r for r in runs if len(r) >= 2]


def trim_route(points: Sequence[LatLon], trim_m: float) -> list[LatLon]:
    """The part of a route that may be shown: the longest of `safe_runs`, [] when there is none.
    `trim_m <= 0` keeps the route as is."""
    if trim_m <= 0:
        return list(points)
    return max(safe_runs(points, trim_m), key=_length_m, default=[])


def thin(points: Sequence[LatLon], min_gap_m: float, max_points: int) -> list[LatLon]:
    """Drop points closer than `min_gap_m` to the last kept one, then keep at most `max_points`
    evenly spaced; the first and last point always stay."""
    if len(points) < 3:
        return list(points)
    kept = [points[0]]
    for p in points[1:-1]:
        if distance_m(kept[-1], p) >= min_gap_m:
            kept.append(p)
    kept.append(points[-1])
    if len(kept) > max_points:
        step = (len(kept) - 1) / (max_points - 1)
        kept = [kept[round(i * step)] for i in range(max_points)]
    return kept


def simplify(
    points: Sequence[LatLon],
    tolerance_m: float = SIMPLIFY_TOLERANCE_M,
    avoid: Sequence[LatLon] = (),
    clearance_m: float = 0.0,
) -> list[LatLon]:
    """Ramer-Douglas-Peucker on a local flat projection; keeps the first and last point. A
    shortcut that would pass closer than `clearance_m` to a point of `avoid` is split further,
    so when every segment of the input keeps that clearance, every segment of the output does.
    Quadratic in the worst case: thin long input first (`summary_polyline` does)."""
    if len(points) < 3:
        return list(points)
    lat0 = math.radians(sum(p[0] for p in points) / len(points))
    scale = math.radians(1) * EARTH_RADIUS_M
    xy = [(p[1] * scale * math.cos(lat0), p[0] * scale) for p in points]

    def offset(i: int, a: int, b: int) -> float:
        (x, y), (x1, y1), (x2, y2) = xy[i], xy[a], xy[b]
        dx, dy = x2 - x1, y2 - y1
        if dx == dy == 0:
            return math.hypot(x - x1, y - y1)
        return abs(dy * x - dx * y + x2 * y1 - y2 * x1) / math.hypot(dx, dy)

    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:  # iterative: a long route would overflow recursion
        a, b = stack.pop()
        if b - a < 2:
            continue
        far, far_i = 0.0, -1
        for i in range(a + 1, b):
            if (d := offset(i, a, b)) > far:
                far, far_i = d, i
        if far > tolerance_m or not _clear(points[a], points[b], avoid, clearance_m):
            split = far_i if far_i > 0 else (a + b) // 2
            keep[split] = True
            stack += [(a, split), (split, b)]
    return [p for p, k in zip(points, keep, strict=True) if k]


def encode_polyline(points: Sequence[LatLon]) -> str:
    """Google encoded polyline algorithm format, precision 5."""
    out: list[str] = []
    prev_lat = prev_lon = 0
    for lat, lon in points:
        ilat, ilon = round(lat * 1e5), round(lon * 1e5)
        for delta in (ilat - prev_lat, ilon - prev_lon):
            value = ~(delta << 1) if delta < 0 else delta << 1
            while value >= 0x20:
                out.append(chr((0x20 | (value & 0x1F)) + 63))
                value >>= 5
            out.append(chr(value + 63))
        prev_lat, prev_lon = ilat, ilon
    return "".join(out)


def decode_polyline(encoded: str) -> list[LatLon]:
    """Inverse of `encode_polyline` (tests, and clients that want points)."""
    points: list[LatLon] = []
    index = lat = lon = 0
    while index < len(encoded):
        deltas = []
        for _ in range(2):
            shift = result = 0
            while True:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lon += deltas[1]
        points.append((lat / 1e5, lon / 1e5))
    return points


def summary_polyline(route: Sequence[LatLon] | None, trim_m: float) -> str | None:
    """What a public or display surface may show of a route: trimmed, simplified, encoded.
    None when there is no route (indoor) or nothing is left after trimming."""
    if not route or len(route) < 2:
        return None
    # thin before cutting, so every line drawn joins two neighbours that `safe_runs` checked
    points = thin(route, SIMPLIFY_TOLERANCE_M, MAX_SIMPLIFY_INPUT)
    shown = trim_route(points, trim_m)
    if len(shown) < 2:
        return None
    ends = (points[0], points[-1]) if trim_m > 0 else ()
    return encode_polyline(simplify(shown, avoid=ends, clearance_m=max(trim_m, 0)))
