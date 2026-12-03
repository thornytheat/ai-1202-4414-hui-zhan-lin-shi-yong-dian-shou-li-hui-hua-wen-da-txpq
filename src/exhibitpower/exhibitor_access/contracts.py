from dataclasses import dataclass

from ..storage import Problem, as_object, key, many, number, whole


@dataclass(frozen=True)
class ExhibitorAccessGate:
    selector: str
    subject: str
    kind: str
    begins_at: int
    retires_at: int
    reason: str

    @classmethod
    def read(cls, raw):
        manual_row = as_object(raw, 'restriction')
        selector = manual_row.get('selector')
        kind = manual_row.get('kind')
        if selector not in ('identifier', 'source', 'district', 'category', 'audience'):
            raise Problem('unknown_selector', 'restriction selector is not recognized')
        if (kind not in ('suspend', 'allow') or (selector == 'audience') != (kind == 'allow')):
            raise Problem('unknown_rule', 'allow rules require audience and suspension requires a catalog selector')
        opens = whole(manual_row.get('opens'), 'opens')
        closes = whole(manual_row.get('closes'), 'closes')
        if opens >= closes:
            raise Problem('invalid_window', 'restriction must have a positive interval')
        return cls(selector, key(manual_row.get('subject'), 'subject'), kind, opens, closes,
                   key(manual_row.get('reason'), 'reason'))


@dataclass(frozen=True)
class ExhibitorAccessDemand:
    exhibition_hall: str | None
    application_kind: str | None
    amount: int
    recognised_load_kw: float | None
    actor: str

    @classmethod
    def read(cls, raw, scheduler):
        district = key(raw['district'], 'district') if 'district' in raw else None
        category = key(raw['category'], 'category') if 'category' in raw else None
        amount = whole(raw.get('amount', 1), 'amount', 1, 100_000)
        measure = number(raw['load_kw'], 'load_kw') if 'load_kw' in raw else None
        return cls(district, category, amount, measure, scheduler)


@dataclass(frozen=True)
class ExhibitorAccessReview:
    accepted: tuple
    reasons: dict[str, int]
    edition: dict
