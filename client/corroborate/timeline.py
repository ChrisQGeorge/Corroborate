"""The timeline. It is generated from each inquiry's when and where, never typed."""

from .checks import state_of
from .model import Collection, TimelineEntry


def entries(collection: Collection) -> list[TimelineEntry]:
    """Every dated inquiry, earliest first. Withdrawn ones stay, labelled as such."""
    found = [
        TimelineEntry(
            inquiry_id=inquiry.id,
            title=inquiry.title,
            when=inquiry.when,
            where=inquiry.where,
            label=state_of(collection, inquiry.id).label,
        )
        for inquiry in collection.inquiries.values()
        if inquiry.when
    ]
    # Dates are YYYY[-MM[-DD]] text, so text order is date order.
    return sorted(found, key=lambda e: (e.when.start, e.when.end, e.title))
