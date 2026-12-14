MAX_HOURS = 99  # limits for the numeric inputs in the UI
MAX_YIELD = 999


def normalize_hm(h, m):
    """
    Make an hours/minutes pair valid: whole numbers, no negatives, minutes
    0-59 (extra minutes carry into hours), hours capped at MAX_HOURS.
    A blank field stays blank (None) unless a carry has to be written into it.
    """
    hours, mins = max(0, round(h or 0)), max(0, round(m or 0))
    hours = min(hours + mins // 60, MAX_HOURS)
    mins = mins % 60
    return (None if h is None and hours == 0 else hours), (None if m is None else mins)


def minutes_from_hm(h, m):
    """Hours + minutes (either may be None) -> total minutes."""
    return max(0, round(h or 0)) * 60 + max(0, round(m or 0))


def hm_from_minutes(total):
    """Total minutes -> (hours, minutes), with hours capped at MAX_HOURS."""
    hours, mins = divmod(max(0, round(total or 0)), 60)
    return min(hours, MAX_HOURS), mins


def normalize_yield(low, high, is_range):
    """Whole numbers 1..MAX_YIELD. 'high' is only returned for ranges."""

    def clean(x):
        return None if x is None else min(max(round(x), 1), MAX_YIELD)

    return clean(low), (clean(high) if is_range else None)
