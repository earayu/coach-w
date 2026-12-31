"""Route trimming and the summary polyline (COCH-25). Coordinates are synthetic."""

import time

import pytest

from coachw.workouts.privacy import (
    MAX_SIMPLIFY_INPUT,
    decode_polyline,
    distance_m,
    encode_polyline,
    simplify,
    summary_polyline,
    trim_route,
)

STEP = 0.0005  # degrees of latitude, ~55.6 m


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
    # a zigzag is Douglas-Peucker's worst case; the input cap keeps it bounded
    zigzag = [(10.0 + i * 1e-4, 20.0 + (i % 2) * 1e-3) for i in range(100_000)]
    started = time.monotonic()
    simple = simplify(zigzag)
    assert time.monotonic() - started < 5
    assert len(simple) <= MAX_SIMPLIFY_INPUT
    assert simple[0] == zigzag[0] and simple[-1] == zigzag[-1]
