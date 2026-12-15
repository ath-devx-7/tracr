"""Detection checks in three families: volume, flow and group."""


def strength(value, threshold, extreme):
    """0-100 signal strength: 50 when value just meets threshold, 100 at extreme or beyond, linear in between."""
    if extreme == threshold:
        return 100.0
    fraction = (value - threshold) / (extreme - threshold)
    return round(50 + 50 * min(max(fraction, 0.0), 1.0), 1)
