from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole

MEASURE = 'load_kw'


def words(manual_row, field, default=None):
    supplied = manual_row.get(field, [] if default is None else default)
    return tuple(sorted({key(review_span_value, field) for review_span_value in many(supplied, field, 64)}))


@dataclass(frozen=True)
class ServiceCircularsEntry:
    section_ref: str
    circular_heading: str
    published_text: str
    source: str
    exhibition_hall: str
    application_kind: str
    application_tags: tuple[str, ...]
    exhibit_permissions: tuple[str, ...]
    begins_at: int
    retires_at: int
    appointment_slots: int
    recognised_load_kw: float
    recorded_review_minutes: float
    circular_grade: float
    retained_flags: tuple[str, ...]
    regulation_family: str

    @classmethod
    def read(cls, raw):
        manual_row = as_object(raw, 'catalog entry')
        opens = whole(manual_row.get('opens'), 'opens')
        closes = whole(manual_row.get('closes'), 'closes')
        if closes <= opens:
            raise Problem('invalid_window', 'entry closes must be after opens')
        return cls(
            section_ref=key(manual_row.get('identifier'), 'identifier'), circular_heading=key(manual_row.get('title'), 'title', 240),
            published_text=key(manual_row.get('detail'), 'detail', 3000), source=key(manual_row.get('source'), 'source'),
            exhibition_hall=key(manual_row.get('district'), 'district'), application_kind=key(manual_row.get('category'), 'category'),
            application_tags=words(manual_row, 'tags'), exhibit_permissions=words(manual_row, 'audience', ['public']),
            begins_at=opens, retires_at=closes, appointment_slots=whole(manual_row.get('capacity'), 'capacity', 0, 1_000_000),
            recognised_load_kw=number(manual_row.get(MEASURE), MEASURE), recorded_review_minutes=number(manual_row.get('fallback'), 'fallback'),
            circular_grade=number(manual_row.get('quality'), 'quality', 0.0, 1.0), retained_flags=words(manual_row, 'flags'),
            regulation_family=key(manual_row.get('partner', manual_row.get('source')), 'partner'),
        )

    @classmethod
    def from_snapshot(cls, manual_row):
        return cls(**(manual_row | {field: tuple(manual_row[field]) for field in ('application_tags', 'exhibit_permissions', 'retained_flags')}))


@dataclass(frozen=True)
class ServiceCircularsChange:
    row: int
    section_ref: str
    sequence: int
    entry: ServiceCircularsEntry | None
