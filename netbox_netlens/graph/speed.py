"""Interface speed parsing and line widths (IMPLEMENTATION.md §6)."""
import re

SPEED_RE = re.compile(r'^(\d+(?:\.\d+)?)(g)?base')

BUILTIN_WIDTHS = [
    (1000000, 1.5),
    (5000000, 2),
    (10000000, 3),
    (25000000, 4),
    (50000000, 5),
    (float('inf'), 6),
]


def parse_speed(iface):
    """Effective speed in kbps: iface.speed if set, else parsed from the type slug."""
    if iface.speed:
        return iface.speed
    type_slug = iface.type or ''
    m = SPEED_RE.match(type_slug)
    if not m:
        return None
    value = float(m.group(1))
    if m.group(2):  # g
        return int(value * 1000000)
    return int(value * 1000)


def width_for(speed_kbps, widths=None):
    """Line width in px. widths: list of (limit, width) sorted by limit, or None for builtin."""
    table = widths or BUILTIN_WIDTHS
    if speed_kbps is None:
        return 1.5
    for limit, width in table:
        if speed_kbps <= limit:
            return width
    return table[-1][1]


def lag_width(member_speeds, widths=None):
    """LAG line width: width(sum of member speeds) + 1, max 8."""
    total = sum(s for s in member_speeds if s)
    return min(width_for(total, widths) + 1, 8)
