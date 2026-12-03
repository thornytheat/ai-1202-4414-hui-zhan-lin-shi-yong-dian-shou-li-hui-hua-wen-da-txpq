from collections import Counter
from dataclasses import asdict
import json

from ..storage import Problem, fingerprint
from .contracts import ReferenceTicketBinding


OUTPUT = 'application_quotes'


def assemble(exhibitor_request, exhibitor_request_terms, circular_hits, power_review, application_quote, binding, lookup):
    application_quote_payload = application_quote.describe()
    picks = application_quote_payload.pop('items')
    return {'request_id': exhibitor_request['request_id'], 'subject': exhibitor_request['subject'],
            'booth': exhibitor_request.get('booth'), 'as_of': exhibitor_request['at'],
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


def confirmation_events(manual_transaction, scheduler, subject, at, kinds, global_events, booth=None):
    """读取展位作用域内的确认/撤回事件，按提交顺序（rowid）返回。

    与窗口内的 ``occurrences`` 不同，确认线索是持久处置状态，不受
    ``event_horizon`` 截断；但晚于查询时刻的补录/事件不可见，保证补录
    只影响之后的答复。作用域优先使用显式展位号，缺省回退到业务 subject。
    """
    scope_key = booth or subject
    placeholders = ','.join('?' for _ in kinds)
    query = (f'SELECT rowid AS seq, principal, action_id, kind, item_id, happened, extra '
             f'FROM actions WHERE happened<=? AND kind IN ({placeholders}) ORDER BY rowid ASC')
    parameters = (at, *kinds)
    matched = []
    for action in manual_transaction.sql.execute(query, parameters):
        extra = json.loads(action['extra']) if action['extra'] else {}
        event_scope = extra.get('booth') or extra.get('subject')
        scope = global_events or (action['principal'] == scheduler and event_scope == scope_key)
        if scope:
            matched.append({'seq': action['seq'], 'action_id': action['action_id'],
                            'kind': action['kind'], 'item_id': action['item_id'],
                            'happened': action['happened'], 'target_action_id': extra.get('target_action_id')})
            if len(matched) == 4000:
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
