"""Route trimming and the summary polyline (COCH-25). Coordinates are synthetic."""

import math
import random
import time

import pytest

from coachw.workouts.privacy import (
    MAX_SIMPLIFY_INPUT,
    decode_polyline,
    distance_m,
    encode_polyline,
    segment_distance_m,
    simplify,
    summary_polyline,
    trim_route,
)

STEP = 0.0005  # degrees of latitude, ~55.6 m


M_PER_DEG = 111_195.0  # metres per degree of latitude at this radius
HOME = (10.0, 20.0)


def offset(east_m: float, north_m: float, origin=HOME) -> tuple[float, float]:
    lat = origin[0] + north_m / M_PER_DEG
    return (lat, origin[1] + east_m / (M_PER_DEG * math.cos(math.radians(origin[0]))))


def closest_drawn_m(encoded: str | None, *protected) -> float:
    """Nearest any drawn segment of the decoded line comes to the protected points."""
    points = decode_polyline(encoded or "")
    if len(points) == 1:
        return min(distance_m(points[0], p) for p in protected)
    return min(
        segment_distance_m(p, a, b)
        for a, b in zip(points, points[1:], strict=False)
        for p in protected
    )


def north(n: int, lat: float = 10.0, lon: float = 20.0) -> list[tuple[float, float]]:
    return [(lat + i * STEP, lon) for i in range(n)]


def test_haversine_distance():
    assert distance_m((10.0, 20.0), (10.001, 20.0)) == pytest.approx(111.2, abs=0.2)
    assert distance_m((10.0, 20.0), (10.0, 20.0)) == 0


def test_google_polyline_reference_example():
    # the example in Google's "Encoded Polyline Algorithm Format" documentation
    points = [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]
    assert encode_polyline(points) == "_p~iF~ps|U_ulLnnqC_mqNvxq`@"
    assert decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@") == points


def test_trim_drops_200_m_at_both_ends():
    route = north(37)  # ~2 km straight
    kept = trim_route(route, 200)
    start, end = route[0], route[-1]
    assert kept and len(kept) < len(route)
    assert all(distance_m(p, start) >= 200 and distance_m(p, end) >= 200 for p in kept)
    # nothing more than needed: the first kept point is the first one past 200 m
    assert distance_m(kept[0], start) < 200 + 56


def test_loop_passing_home_again_hides_home_everywhere():
    out = north(20)  # ~1 km out
    route = out + out[-2::-1] + out[1:10]  # back home, then out again a little, back
    route += out[9::-1]
    kept = trim_route(route, 200)
    home = route[0]
    assert kept
    assert all(distance_m(p, home) >= 200 for p in kept)


def test_short_route_shows_nothing():
    assert trim_route(north(4), 200) == []  # ~170 m
    assert summary_polyline(north(4), 200) is None


def test_zero_trim_keeps_everything_and_no_route_is_none():
    route = north(5)
    assert trim_route(route, 0) == route
    assert summary_polyline(route, 0) is not None
    assert summary_polyline(None, 200) is None
    assert summary_polyline([], 200) is None


def test_summary_polyline_never_contains_the_trimmed_ends():
    route = north(37)
    shown = decode_polyline(summary_polyline(route, 200) or "")
    assert len(shown) >= 2
    for p in shown:
        assert distance_m(p, route[0]) >= 199 and distance_m(p, route[-1]) >= 199


def test_larger_trim_shows_less():
    route = north(37)
    near = decode_polyline(summary_polyline(route, 100) or "")
    far = decode_polyline(summary_polyline(route, 500) or "")
    assert distance_m(far[0], route[0]) > distance_m(near[0], route[0])


def test_simplify_drops_collinear_points_but_keeps_corners():
    line = north(50)
    assert simplify(line) == [line[0], line[-1]]
    corner = north(10) + [(10.0 + 9 * STEP, 20.0 + i * STEP) for i in range(1, 10)]
    simple = simplify(corner)
    assert (10.0 + 9 * STEP, 20.0) in simple and len(simple) == 3


def test_an_adversarial_100k_point_route_stays_cheap():
    # a zigzag is Douglas-Peucker's worst case; thinning first keeps it bounded
    zigzag = [(10.0 + i * 1e-4, 20.0 + (i % 2) * 1e-3) for i in range(100_000)]
    started = time.monotonic()
    line = summary_polyline(zigzag, 200)
    assert time.monotonic() - started < 5
    assert 2 <= len(decode_polyline(line or "")) <= MAX_SIMPLIFY_INPUT


# --- no drawn line crosses the privacy circle (COCH-26 review) ---


def leg(east_m: float, north_m: float, step_m: float = 50.0, origin=HOME):
    """Points every `step_m` from `origin` to the offset (east_m, north_m), origin excluded."""
    n = max(1, round(math.hypot(east_m, north_m) / step_m))
    return [offset(east_m * i / n, north_m * i / n, origin) for i in range(1, n + 1)]


def test_figure_eight_through_home_draws_no_line_across_it():
    # north loop, straight back through home, south loop, home again
    route = [HOME]
    for e, n in ((0, 1000), (500, 1000), (500, 0), (0, 0)):
        route += leg(e - _e(route[-1]), n - _n(route[-1]), origin=route[-1])
    route += leg(0, -1000, origin=route[-1])  # through home, on south
    for e, n in ((-500, -1000), (-500, 0), (0, 0)):
        route += leg(e - _e(route[-1]), n - _n(route[-1]), origin=route[-1])
    # the old trim kept points both sides of home and joined them across it
    for trim in (100, 200, 400):
        line = summary_polyline(route, trim)
        assert line is not None
        assert closest_drawn_m(line, route[0], route[-1]) >= trim - 1.5


def _e(p) -> float:
    return (p[1] - HOME[1]) * M_PER_DEG * math.cos(math.radians(HOME[0]))


def _n(p) -> float:
    return (p[0] - HOME[0]) * M_PER_DEG


def test_sparse_points_on_both_sides_of_home_are_not_joined():
    # GPS fixes 400 m west and 400 m east of home: both far enough, the line between them is not
    route = [HOME, offset(-400, 0), offset(400, 10), offset(400, 2000), offset(0, 3000)]
    route += [offset(0, 3000 + 300 * i) for i in range(1, 5)]
    line = summary_polyline(route, 200)
    assert line is not None
    assert closest_drawn_m(line, route[0], route[-1]) >= 198.5


def test_simplify_never_cuts_the_corner_into_the_circle():
    # an arc 202 m around home: plain Douglas-Peucker (5 m tolerance) shortcuts into the circle
    arc = [offset(202 * math.cos(t / 100), 202 * math.sin(t / 100)) for t in range(0, 315)]

    def closest(line):
        return min(segment_distance_m(HOME, a, b) for a, b in zip(line, line[1:], strict=False))

    plain = simplify(arc)
    assert closest(plain) < 200
    safe = simplify(arc, avoid=[HOME], clearance_m=200)
    assert closest(safe) >= 200
    assert safe[0] == arc[0] and safe[-1] == arc[-1] and len(safe) < len(arc)


@pytest.mark.parametrize("seed", range(40))
def test_random_runs_home_and_back_never_draw_near_home(seed):
    rnd = random.Random(seed)
    route, heading = [HOME], rnd.uniform(0, 2 * math.pi)
    for _ in range(rnd.randint(20, 120)):
        heading += rnd.uniform(-1.2, 1.2)
        step = rnd.choice((15, 40, 120, 400))  # dense and sparse GPS
        route.append(offset(step * math.cos(heading), step * math.sin(heading), route[-1]))
    route += leg(-_e(route[-1]), -_n(route[-1]), step_m=rnd.choice((30, 300)), origin=route[-1])
    route[-1] = HOME
    trim = rnd.choice((50, 200, 500))
    line = summary_polyline(route, trim)
    if line is not None:
        assert closest_drawn_m(line, route[0], route[-1]) >= trim - 1.5
