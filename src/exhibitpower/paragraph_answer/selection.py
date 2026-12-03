from collections import Counter
from dataclasses import replace
from itertools import groupby
from math import log1p

from ..confirmation import build_selection_basis, clue_primary_flag, resolve_confirmations
from .contracts import ParagraphAnswerDecision, ParagraphAnswerLine


def ordered(circular_candidates, penalty):
    return sorted(circular_candidates, key=lambda item: (*penalty(item), -item.match.relevance, item.section_ref))


def allocate(circular_candidates, limit, amount, reason):
    remaining = amount
    accepted = []
    for circular_candidate in circular_candidates:
        allocated = min(remaining, circular_candidate.entry.appointment_slots)
        if allocated > 0:
            accepted.append(ParagraphAnswerLine(circular_candidate, allocated, reason))
            remaining -= allocated
        if remaining == 0 or len(accepted) == limit:
            break
    return tuple(accepted), remaining


def placed(hall_records, limit, quantity, why):
    return tuple(ParagraphAnswerLine(item, quantity, why) for item in hall_records[:limit])


def diversify(hall_records, limit, per_group, attribute, penalty):
    remaining = list(hall_records)
    used = Counter()
    application_quote_issued = []
    while remaining and len(application_quote_issued) < limit:
        valid = [item for item in remaining if used[getattr(item.entry, attribute)] < per_group]
        if not valid:
            break
        choice = min(valid, key=lambda c: (*penalty(c, used[getattr(c.entry, attribute)]),
                                           -c.match.relevance, c.section_ref))
        used[getattr(choice.entry, attribute)] += 1
        remaining.remove(choice)
        application_quote_issued.append(choice)
    return application_quote_issued, dict(used)


def plan(circular_candidates, view, settings):
    if not circular_candidates:
        return ParagraphAnswerDecision(reasons={'no_candidates': 1})
    return decide(circular_candidates, view, settings)


citation_reason = 'power_application_source_span'


def freshness_rank(item):
    return (item.entry.recognised_load_kw, item.feature.reason is not None, item.feature.value)

from re import finditer
from ..power_glossary.service import token_values


def segments(source_note_detail):
    for match in finditer(r'[^。！？!?；;\n]+[。！？!?；;]?', source_note_detail):
        start, end = match.span()
        while start < end and source_note_detail[start].isspace():
            start += 1
        while end > start and source_note_detail[end - 1].isspace():
            end -= 1
        if end > start:
            yield start, end, source_note_detail[start:end]


def evidence(circular, desired, prior):
    best = None
    for begin, end, text in segments(circular.published_text):
        contents = set(token_values(text))
        evidence_terms = contents & desired
        if not evidence_terms:
            continue
        continuity = contents & prior
        support = (2 * len(evidence_terms) + len(continuity)) / (1 + len(contents) ** 0.5)
        scored = (-support, -len(evidence_terms), begin, end, text)
        if best is None or scored < best:
            best = scored
    return best


def decide(circular_candidates, view, settings):
    desired = set(view.query.terms)
    prior = set(view.query.context_terms) - desired
    circular_candidates = [item for item in circular_candidates if item.match.coverage >= settings['minimum_support']]
    # 受理员确认线索按展位/业务作用域随事件流传入；撤回折叠后只剩仍生效的线索。
    if settings.get('confirmation_ranking', True):
        active_clues, _dispositions = resolve_confirmations(getattr(view, 'events', ()))
    else:
        active_clues, _dispositions = {}, ()
    sources = []
    for item in circular_candidates:
        quote = evidence(item.entry, desired | prior if view.query.continuation else desired, prior)
        if quote is None or -quote[0] < settings['excerpt_support']:
            continue
        sources.append((*quote[:2], freshness_rank(item), item.section_ref, quote[2:], item))
    # 第一排序键是确认线索：同展位已确认的条文排到无确认线索的答复之前；
    # 同组内仍沿用既有的证据、时效与标识稳定次序。
    sources.sort(key=lambda option: (clue_primary_flag(option[-1].section_ref, active_clues), *option[:4]))
    seen = set()
    excerpts = []
    application_quote_issued = []
    for _, _, _, _, (left, right, text), item in sources:
        normalized = tuple(token_values(text))
        if normalized in seen:
            continue
        clue = active_clues.get(item.section_ref)
        application_quote_issued.append(ParagraphAnswerLine(item, 1, citation_reason, clue))
        seen.add(normalized)
        excerpts.append({'identifier': item.section_ref, 'start': left, 'end': right, 'quote': text})
        if len(application_quote_issued) == view.limit:
            break
    if not application_quote_issued:
        return ParagraphAnswerDecision(status='no_supported_answer', reasons={'insufficient_evidence': 1})
    basis = build_selection_basis(getattr(view, 'events', ()), tuple(application_quote_issued))
    return ParagraphAnswerDecision(tuple(application_quote_issued), 'cited',
                                   details={'citations': excerpts, 'continued': view.query.continuation,
                                            'confirmation_basis': basis})


def explain(plan, circular_candidates, view):
    authorised = {clause.section_ref:clause.entry.recognised_load_kw for clause in circular_candidates}
    evidence = plan.details.get('citations',[]) if plan.lines else []
    verified = []
    for sentence in evidence:
        verified.append({'section':sentence['identifier'],'band_kw':authorised[sentence['identifier']],
                         'quote_length':sentence['end']-sentence['start']})
    return {'application_bands_verified':verified,'requested_band_kw':view.demand.recognised_load_kw}
