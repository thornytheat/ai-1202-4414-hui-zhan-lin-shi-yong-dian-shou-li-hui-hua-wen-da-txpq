from dataclasses import dataclass, field
from math import isfinite


@dataclass(frozen=True)
class DocumentLookupMatch:
    section_ref: str
    strengths: tuple[tuple[str, float], ...]
    relevance: float
    coverage: float

    def describe(self):
        return {'relevance': round(self.relevance, 8), 'coverage': round(self.coverage, 6),
                'channels': {circular_name: round(review_span_value, 6) for circular_name, review_span_value in self.strengths}}


@dataclass(frozen=True)
class DocumentLookupRetrieval:
    matches: tuple[DocumentLookupMatch, ...]
    context_key: str
    channels: dict[str, int]
    reason: str | None
    diagnostics: dict = field(default_factory=dict)


def valid_scores(scores, demand_band_permitted):
    return {circular_reference: review_span_value for circular_reference, review_span_value in scores.items() if circular_reference in demand_band_permitted
            and isfinite(review_span_value) and review_span_value > 0}
