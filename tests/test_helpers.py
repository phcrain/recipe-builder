import pytest
import src.helpers as h


@pytest.mark.parametrize(
    'hours, mins, expected',
    [
        (1, 30, (1, 30)),
        (0, 0, (0, 0)),
        # Blank fields stay blank
        (None, None, (None, None)),
        (None, 15, (None, 15)),
        (2, None, (2, None)),
        # Extra minutes carry into hours (and fill a blank hours field)
        (1, 75, (2, 15)),
        (None, 75, (1, 15)),
        (0, 60, (1, 0)),
        (None, 6000, (99, 0)),
        # No negatives
        (-1, -5, (0, 0)),
        (None, -3, (None, 0)),
        # Whole numbers
        (1.6, 29.4, (2, 29)),
        # Hours are capped
        (150, 0, (99, 0)),
        (98, 120, (99, 0)),
    ],
)
def test_normalize_hm(hours, mins, expected):
    assert h.normalize_hm(hours, mins) == expected


@pytest.mark.parametrize(
    'hours, mins, expected',
    [
        (1, 30, 90),
        (0, 45, 45),
        (2, None, 120),
        (None, 15, 15),
        (None, None, 0),
        (0, 75, 75),
        (-1, 30, 30),
        (1.6, 0, 120),
        (99, 59, 5999),
    ],
)
def test_minutes_from_hm(hours, mins, expected):
    assert h.minutes_from_hm(hours, mins) == expected


@pytest.mark.parametrize(
    'total, expected',
    [
        (0, (0, 0)),
        (45, (0, 45)),
        (60, (1, 0)),
        (145, (2, 25)),
        (5999, (99, 59)),
        (12000, (99, 0)),  # hours are capped
        (-5, (0, 0)),
        (None, (0, 0)),
    ],
)
def test_hm_from_minutes(total, expected):
    assert h.hm_from_minutes(total) == expected


@pytest.mark.parametrize(
    'low, high, is_range, expected',
    [
        (4, 6, True, (4, 6)),
        (4, 6, False, (4, None)),  # high only comes back for ranges
        (4, None, True, (4, None)),
        (None, None, True, (None, None)),
        (None, 5, True, (None, 5)),
        (None, None, False, (None, None)),
        # Whole numbers, 1 to 999
        (0, 0, True, (1, 1)),
        (-3, 5, False, (1, None)),
        (1000, 2000, True, (999, 999)),
        (2.4, 6.6, True, (2, 7)),
        # A backwards range is left for the caller to catch
        (6, 4, True, (6, 4)),
    ],
)
def test_normalize_yield(low, high, is_range, expected):
    assert h.normalize_yield(low, high, is_range) == expected
