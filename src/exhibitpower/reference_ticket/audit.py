from collections import Counter
from dataclasses import asdict
import json

from ..storage import Problem, fingerprint
from .contracts import ReferenceTicketBinding


OUTPUT = 'application_quotes'


def assemble(exhibitor_request, exhibitor_request_terms, circular_hits, power_review, application_quote, binding, lookup):
    application_quote_payload = application_quote.describe()
    picks = application_quote_payload.pop('items')
    return {'request_id': exhibitor_request['request_id'], 'subject': exhibitor_request['subject'], 'as_of': exhibitor_request['at'],
            OUTPUT: picks, 'outcome': application_quote_payload.pop('status'), 'details': application_quote_payload, 'eligible_count': len(power_review.accepted),
            'rejected': power_review.reasons, 'retrieval': {'channels': circular_hits.channels, 'fallback': circular_hits.reason, 'diagnostics': circular_hits.diagnostics},
            'query': {'normalized': exhibitor_request_terms.text, 'replacements': exhibitor_request_terms.replacements, 'anchors': exhibitor_request_terms.anchors},
            'context_terms': tuple(dict.fromkeys((*exhibitor_request_terms.terms, *exhibitor_request_terms.context_terms))),
            'referenced_receipt': exhibitor_request.get('from_request') if exhibitor_request_terms.continuation else None,
            'binding': binding.describe(), 'selection': lookup(picks, exhibitor_request, application_quote_payload)}


def verified(electricity_result, versions):
    application_quote_form = electricity_result['binding']
    holder = ReferenceTicketBinding(application_quote_form['query_editions'], application_quote_form['live_editions'], application_quote_form['retrieval_key'])
    outdated = holder.outdated(versions)
    if outdated:
        raise Problem('edition_changed', ', '.join(outdated), 409)
    return electricity_result


def event_target(electricity_result, item, kind):
    if kind == 'zero_results':
        if item or electricity_result[OUTPUT]:
            raise Problem('unexpected_result_feedback', 'zero_results requires an empty result')
        return ''
    if item not in {line['identifier'] for line in electricity_result[OUTPUT]}:
        raise Problem('item_not_presented', 'item is not part of this receipt')
    return electricity_result['details'].get('delivery_keys', {}).get(item, item)


def occurrences(manual_transaction, scheduler, subject, at, window, kinds, global_events):
    bounds = max(0,at-window),at
    exhibitor_request_terms = 'SELECT * FROM actions WHERE happened>? AND happened<=? ORDER BY happened DESC,action_id'
    matched = []
    for action in manual_transaction.sql.execute(exhibitor_request_terms,bounds):
        scope = global_events or (action['principal']==scheduler and json.loads(action['extra'])['subject']==subject)
        if scope and action['kind'] in kinds:
            matched.append({circular_name:action[circular_name] for circular_name in ('kind','item_id','happened')})
            if len(matched)==4000:
                break
    return tuple(matched)


def action_signature(action):
    return fingerprint(asdict(action))


def pick_totals(picks):
    application_quote_chosen = Counter()
    allocated = 0
    for item in picks:
        application_quote_chosen[item['source']] += 1
        allocated += item['quantity']
    return application_quote_chosen, allocated


def outcome_view(picks, exhibitor_request, manual_data):
    supplied = manual_data.get('citations', [])
    return {'application_source_count': len(supplied), 'requested_load_kw': exhibitor_request.get('load_kw'),
            'publication_sections': [item['category'] for item in picks]}
