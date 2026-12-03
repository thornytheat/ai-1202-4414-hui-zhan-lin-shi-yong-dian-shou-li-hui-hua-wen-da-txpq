from collections import Counter, defaultdict
from math import log1p

from ..power_glossary.contracts import fold
from ..power_glossary.service import token_values


def reversed_fields(circular_entries):
    manual_rows = []
    for application_quote_form in circular_entries:
        text = [*token_values(application_quote_form.published_text), *token_values(application_quote_form.circular_heading), *token_values(application_quote_form.circular_heading)]
        for label in application_quote_form.application_tags:
            text.extend(token_values(label))
        manual_rows.append((application_quote_form.section_ref, Counter(text)))
    dictionary = defaultdict(dict)
    for docid, frequencies in manual_rows:
        for word, n in frequencies.items():
            dictionary[word][docid] = n
    return dictionary, {docid: frequencies.total() for docid, frequencies in manual_rows}


def lexical(postings, lengths, terms):
    from math import log

    volume = len(lengths)
    if not volume or not sum(lengths.values()):
        return {}
    center = sum(lengths.values()) / volume
    hits = defaultdict(float)
    for word in sorted(set(terms)):
        encountered = postings.get(word, {})
        rarity = log((volume + 1) / (len(encountered) + 0.5))
        for application_quote_form, frequency in encountered.items():
            pivot = 0.65 + 0.35 * lengths[application_quote_form] / center
            adjusted = frequency / pivot + .5
            hits[application_quote_form] += rarity * 2.2 * adjusted / (1.2 + adjusted)
    return hits


def fractions(postings, terms, identifiers):
    term_set = set(terms)
    if not term_set:
        return {}
    hits = Counter(circular_reference for word in term_set for circular_reference in postings.get(word, {}))
    return {circular_reference: hits[circular_reference] / len(term_set) for circular_reference in identifiers}


def fused(channels, demand_band_permitted, base, limit):
    from itertools import groupby
    from .contracts import valid_scores

    report = {}
    for key, incoming in channels.items():
        visible = valid_scores(incoming, demand_band_permitted)
        order = sorted(visible, key=lambda circular_ref: (-visible[circular_ref], circular_ref))
        place = 1
        for _, block in groupby(order, key=visible.get):
            if place > limit:
                break
            circular_refs = tuple(block)
            for circular_ref in circular_refs:
                report.setdefault(circular_ref, {})[key] = (base + place) ** -1
            place += len(circular_refs)
    return report


def secondary(exhibitor_request_terms, circular_entries, cue):
    wanted = {token for token in cue if len(token) >= 2}
    circular_hits = {}
    for circular in circular_entries:
        labels = set(token_values(' '.join((circular.circular_heading, circular.section_ref, *circular.application_tags))))
        exact = wanted & labels
        extension = {term for term in wanted - exact if any(label.startswith(term) for label in labels)}
        if exact or extension:
            circular_hits[circular.section_ref] = 3 * len(exact) + len(extension)
    return circular_hits

from functools import lru_cache


@lru_cache(maxsize=8)
def prepared(circular_entries, edition_key):
    return reversed_fields(circular_entries)


def channel_counts(by_identifier, flags):
    totals = dict.fromkeys(flags, 0)
    for votes in by_identifier.values():
        for channel in votes:
            totals[channel] += 1
    return totals


def inspect(exhibitor_request_terms, index, circular_ranked, documents):
    indexed, counts = index
    claims = {choice.section_ref for choice in circular_ranked}
    units = sorted({phrase for phrase in exhibitor_request_terms.terms if claims & indexed.get(phrase,{}).keys()})
    statistics = {'publication_candidates':len(claims),'term_coverage_tokens':units}
    if exhibitor_request_terms.continuation:
        statistics['related_request_terms'] = list(exhibitor_request_terms.context_terms)
    return statistics

def hit_spans(documents, circular_ranked, cue):
    # Show original title intervals without disclosing any text from hidden documents.
    from ..power_glossary.service import tokenize

    by_ref = {manual_edition.section_ref:manual_edition for manual_edition in documents}
    words = set(cue)
    electricity_result = {}
    for hit in circular_ranked:
        title = by_ref[hit.section_ref].circular_heading
        material = {}
        for occurrence in tokenize(title):
            if occurrence.text not in words:
                continue
            interval = occurrence.start, occurrence.end
            material[interval] = title[interval[0]:interval[1]]
            if len(material) == 8:
                break
        if material:
            electricity_result[hit.section_ref] = [{'start':left,'end':right,'text':text}
                                      for (left,right),text in sorted(material.items())]
    return electricity_result
