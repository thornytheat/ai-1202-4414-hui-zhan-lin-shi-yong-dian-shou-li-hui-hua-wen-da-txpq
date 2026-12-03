from dataclasses import dataclass, field


@dataclass(frozen=True)
class ParagraphAnswerCandidate:
    entry: object
    match: object
    feature: object

    @property
    def section_ref(self):
        return self.entry.section_ref


@dataclass(frozen=True)
class ParagraphAnswerLine:
    candidate: ParagraphAnswerCandidate
    quantity: int
    reason: str
    clue: object | None = None

    def describe(self):
        circular_record = self.candidate.entry
        line = {'identifier': circular_record.section_ref, 'title': circular_record.circular_heading, 'source': circular_record.source,
                'district': circular_record.exhibition_hall, 'category': circular_record.application_kind, 'quantity': self.quantity,
                'reason': self.reason, 'capacity': circular_record.appointment_slots, 'load_kw': circular_record.recognised_load_kw,
                'until': circular_record.retires_at, 'signals': self.candidate.feature.describe(),
                'retrieval': self.candidate.match.describe()}
        if self.clue is not None:
            line['confirmation'] = self.clue.describe()
        return line


@dataclass(frozen=True)
class ParagraphAnswerDecision:
    lines: tuple[ParagraphAnswerLine, ...] = ()
    status: str = 'no_match'
    reasons: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)

    def describe(self):
        return {'status': self.status, 'items': [line.describe() for line in self.lines],
                'reason_counts': self.reasons, **self.details}


@dataclass(frozen=True)
class ParagraphAnswerDecisionInput:
    query: object
    demand: object
    at: int
    limit: int
    subject: str
    as_of_receipt: str
    events: tuple[dict, ...]
    control: dict
