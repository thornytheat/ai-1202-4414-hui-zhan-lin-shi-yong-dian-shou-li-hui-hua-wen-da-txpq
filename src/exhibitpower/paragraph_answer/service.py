from math import isfinite

from ..storage import Problem
from .contracts import ParagraphAnswerCandidate, ParagraphAnswerDecisionInput
from .selection import explain, plan


class ParagraphAnswerDeskDecision:
    def __init__(self, settings):
        self.settings = settings

    def choose(self, circular_entries, circular_hits, review_span_signals, inquiry, exhibitor_request_demand, exhibitor_request, at, source_note_events, control=None):
        by_identifier = {circular.section_ref: circular for circular in circular_entries}
        circular_candidates = []
        for match in circular_hits:
            item = by_identifier.get(match.section_ref)
            review_span_feature = review_span_signals.get(match.section_ref)
            if item is None or review_span_feature is None:
                raise Problem('candidate_context_changed', 'inconsistent catalog, retrieval or feature input', 409)
            circular_candidates.append(ParagraphAnswerCandidate(item, match, review_span_feature))
        environment = ParagraphAnswerDecisionInput(inquiry, exhibitor_request_demand, at, exhibitor_request['limit'], exhibitor_request['subject'],
                                    exhibitor_request['request_id'], tuple(source_note_events), control or {})
        application_quote_selection = plan(tuple(circular_candidates), environment, self.settings)
        self.validate(application_quote_selection, by_identifier, environment)
        application_quote_selection.details['allocation_notes'] = explain(application_quote_selection, circular_candidates, environment)
        return application_quote_selection

    def validate(self, plan_result, indexed, exhibitor_request):
        accepted = set()
        if len(plan_result.lines) > exhibitor_request.limit:
            raise Problem('invalid_selection_count','exceeds publication window',409)
        total = 0
        for proposal in plan_result.lines:
            circular_ref = proposal.candidate.section_ref
            circular = indexed[circular_ref]
            if circular_ref in accepted:
                raise Problem('invalid_selection_count','duplicate proposal',409)
            if not isfinite(proposal.candidate.feature.value) or proposal.quantity not in range(1,circular.appointment_slots+1):
                raise Problem('invalid_selection_quantity','proposal outside compatible capacity',409)
            total += proposal.quantity
            accepted.add(circular_ref)
        if self.settings.get('collective_amount') and total > exhibitor_request.demand.amount:
            raise Problem('invalid_selection_quantity','over-allocation',409)
        self.verify_evidence(plan_result,indexed)

    def verify_evidence(self, plan_result, indexed):
        identifiers = [line.candidate.section_ref for line in plan_result.lines]
        if not self.settings['citations']:
            return
        source_ids = []
        for span in plan_result.details.get('citations', ()):
            circular_ref = span['identifier']
            circular = indexed.get(circular_ref)
            if circular is None or circular.published_text[span['start']:span['end']] != span['quote']:
                raise Problem('citation_changed', 'citation no longer maps to its exact source', 409)
            source_ids.append(circular_ref)
        if source_ids != identifiers:
            raise Problem('citation_missing', 'every answer must have the matching source span', 409)
