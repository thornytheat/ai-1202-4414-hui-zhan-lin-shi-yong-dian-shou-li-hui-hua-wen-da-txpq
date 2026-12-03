import json

from ..confirmation import DISPOSITION_KINDS
from ..storage import Problem, encoded, fingerprint, key
from .audit import action_signature, assemble, confirmation_events, event_target, occurrences, outcome_view, verified
from .contracts import ReferenceTicketAction


class ReferenceTicketReceipts:
    def __init__(self, settings):
        self.settings = settings

    def request_key(self, exhibitor_request):
        # An omitted time stays absent from the retry signature.
        return fingerprint(exhibitor_request)

    def cached(self, manual_transaction, scheduler, request_id, digest, editions):
        manual_previous = manual_transaction.receipt(scheduler, request_id)
        if manual_previous is None:
            return None
        token, electricity_result = manual_previous
        if digest != token:
            raise Problem('request_conflict', 'same request_id with different parameters', 409)
        return verified(electricity_result, editions)

    def retrieve(self, manual_transaction, scheduler, request_id, editions):
        stored = manual_transaction.receipt(scheduler, request_id)
        if stored is None:
            raise Problem('receipt_missing', 'no receipt for the current reader', 404)
        return verified(stored[1], editions)

    def write(self, manual_transaction, scheduler, exhibitor_request, digest, exhibitor_request_terms, circular_hits, power_review, application_quote, binding):
        electricity_result = assemble(exhibitor_request, exhibitor_request_terms, circular_hits, power_review, application_quote, binding, outcome_view)
        manual_transaction.save_receipt(scheduler, exhibitor_request['request_id'], digest, electricity_result)
        return json.loads(encoded(electricity_result))

    def recheck(self, manual_transaction, electricity_result, scheduler, now, manual, power_constraints):
        saved = {line['identifier'] for line in electricity_result['application_quotes']}
        if not saved:
            return electricity_result
        generation = electricity_result['binding']['query_editions']['catalog']['generation']
        published, current_entries = manual.at(manual_transaction, now)
        if generation != published['generation'] and not self.settings['citations']:
            current_entries = manual.at(manual_transaction, electricity_result['as_of'])[1]
        targets = tuple(circular for circular in current_entries if circular.section_ref in saved)
        demand_band_permitted = power_constraints.covers(manual_transaction, scheduler, targets, now)
        if saved != demand_band_permitted:
            raise Problem('eligibility_changed', 'cited or selected entries are no longer available', 409)
        return electricity_result

    def history(self, manual_transaction, scheduler, subject, at):
        return occurrences(manual_transaction, scheduler, subject, at, self.settings['event_horizon'], self.settings['actions'],
                           self.settings['shared_history'])

    def confirmation_history(self, manual_transaction, scheduler, subject, at, booth=None):
        kinds = tuple(kind for kind in DISPOSITION_KINDS if kind in self.settings['actions']) or DISPOSITION_KINDS
        return confirmation_events(manual_transaction, scheduler, subject, at, kinds,
                                   self.settings['shared_history'], booth)

    def feedback(self, manual_transaction, scheduler, raw, time, editions, recheck):
        action = ReferenceTicketAction.read(raw)
        if self.settings['shared_history'] and scheduler not in self.settings['feedback_authorities']:
            raise Problem('feedback_authority_required', 'shared attendance requires staff', 403)
        if action.kind not in self.settings['actions'] and action.kind not in DISPOSITION_KINDS:
            raise Problem('unknown_feedback', action.kind)
        signature = action_signature(action)
        manual_previous = manual_transaction.action(scheduler, action.action_id)
        if manual_previous is not None:
            if json.loads(manual_previous['extra'])['signature'] != signature:
                raise Problem('action_conflict', action.action_id, 409)
            return {'action_id': action.action_id, 'recorded_at': manual_previous['happened'], 'duplicate': True}
        answer = recheck(self.retrieve(manual_transaction, scheduler, action.request_id, editions))
        if time < answer['as_of']:
            raise Problem('early_feedback', 'feedback cannot precede the decision')
        demand_band_target = event_target(answer, action.item_id, action.kind)
        raw_booth = raw.get('booth') if isinstance(raw, dict) else None
        booth = key(raw_booth, 'booth') if raw_booth is not None and str(raw_booth).strip() else answer.get('booth')
        routing = answer['details'].get('routing', {})
        manual_transaction.save_action(scheduler, action.action_id, action.request_id, demand_band_target, action.kind, time,
                       {'signature': signature, 'subject': answer['subject'], 'booth': booth,
                        'target_action_id': action.target_action_id, 'note': action.note,
                        'variant': routing.get('variant'), 'experiment': routing.get('name')})
        return {'action_id': action.action_id, 'recorded_at': time, 'duplicate': False,
                'kind': action.kind, 'item_id': action.item_id}
