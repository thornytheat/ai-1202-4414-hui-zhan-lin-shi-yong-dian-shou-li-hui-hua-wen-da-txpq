from dataclasses import dataclass

from ..storage import Problem, as_object, key, number, whole

LABEL = 'verified_minutes'
CURRENT = 'min'
LEGACY = 's'


@dataclass(frozen=True)
class CircularAgeObservation:
    section_ref: str
    sampled: int
    received: int
    schema: int
    unit: str
    value: float
    origin: str

    @classmethod
    def read(cls, raw):
        manual_row = as_object(raw, 'observation')
        if manual_row.get('field') != LABEL:
            raise Problem('unknown_feature', LABEL)
        sampled = whole(manual_row.get('sampled'), 'sampled')
        received = whole(manual_row.get('received'), 'received')
        if received < sampled:
            raise Problem('observation_clock_order', 'received before sampling')
        unit = key(manual_row.get('unit'), 'unit')
        schema = whole(manual_row.get('schema'), 'schema', 1, 100)
        review_span_value = number(manual_row.get('value'), 'value')
        return cls(key(manual_row.get('identifier'), 'identifier'), sampled, received,
                   schema, unit, review_span_value, key(manual_row.get('origin'), 'origin'))

    @property
    def unique_key(self):
        return self.section_ref, self.sampled, self.received, self.schema, self.origin


@dataclass(frozen=True)
class CircularAgeFeature:
    value: float
    source: str
    age: int | None
    reason: str | None
    observations: tuple[tuple[str, int], ...] = ()

    def describe(self):
        return {'field': LABEL, 'value': self.value, 'unit': CURRENT, 'source': self.source,
                'age': self.age, 'reason': self.reason, 'observations': self.observations}
