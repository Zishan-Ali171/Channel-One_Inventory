from django import template
from django.utils.html import format_html

from apps.inventory.constants import STATUS_PILL, status_label

register = template.Library()


@register.filter
def status(value):
    """Coloured status pill, e.g. {{ unit.status|status }}."""
    if not value:
        return format_html('<span class="pill x">{}</span>', "not on books")
    return format_html('<span class="pill {}">{}</span>', STATUS_PILL.get(value, "x"), status_label(value))


@register.filter
def zero_dash(value):
    return value if value else "–"


@register.filter
def signed(value):
    return f"+{value}" if value and value > 0 else value


@register.filter
def timesince_text(delta):
    """A timedelta as '2 days 3 h' / '45 min'."""
    if delta is None:
        return ""
    minutes = int(delta.total_seconds() // 60)
    days, rem = divmod(minutes, 1440)
    hours, mins = divmod(rem, 60)
    if days:
        return f"{days} day{'s' if days != 1 else ''} {hours} h"
    if hours:
        return f"{hours} h {mins} min"
    return f"{mins} min"


@register.simple_tag
def line_move(line, side):
    st = getattr(line, f"{side}_status")
    if not st:
        return "new stock" if side == "from" else "removed from books"
    bits = [status_label(st)]
    holder = getattr(line, f"{side}_holder")
    loc = getattr(line, f"{side}_location")
    if holder:
        bits.append(f"– {holder.name}")
    if loc:
        bits.append(f"({loc.name})")
    return " ".join(bits)
