from ..storage import fingerprint
from .contracts import DocumentLookupMatch, DocumentLookupRetrieval
from .matching import channel_counts, fractions, fused, hit_spans, inspect, lexical, prepared, secondary


class DocumentLookupFinder:
    def __init__(self, settings):
        self.settings = settings

    def search(self, exhibitor_request_terms, circular_entries, versions):
        # The key describes the filtered index, not any hidden documents or other requests.
        cue = tuple(dict.fromkeys((*exhibitor_request_terms.terms, *exhibitor_request_terms.context_terms)))
        support = [circular.section_ref for circular in circular_entries]
        context = fingerprint({'query': cue, 'index_inputs': versions, 'eligible': sorted(support)})
        if not circular_entries:
            return DocumentLookupRetrieval((), context, {}, 'all_candidates_filtered')
        postings, lengths = prepared(tuple(circular_entries), fingerprint(versions))
        phrase = lexical(postings, lengths, cue)
        extra = secondary(exhibitor_request_terms, circular_entries, cue)
        head = self.settings['per_channel']
        channels = {'terms': phrase, 'part_tokens': extra}
        if exhibitor_request_terms.context_terms and not set(exhibitor_request_terms.context_terms) <= set(exhibitor_request_terms.terms):
            channels['prior_turn'] = lexical(postings, lengths, exhibitor_request_terms.context_terms)
        return self.combine(channels, set(support), (postings,lengths), cue, context, head, exhibitor_request_terms, circular_entries)

    def combine(self, channels, demand_band_permitted, index, cue, context, head, exhibitor_request_terms, circular_entries):
        manual_rows = fused(channels, demand_band_permitted, self.settings['rrf_floor'], head)
        portion = fractions(index[0], cue, manual_rows)
        picks = []
        for circular_reference, values in manual_rows.items():
            relevance = sum(values[channel] * self.settings['weights'].get(channel, 1.0) for channel in values)
            picks.append(DocumentLookupMatch(circular_reference, tuple(sorted(values.items())), relevance, portion.get(circular_reference, 0.0)))
        picks.sort(key=lambda item: (-item.relevance, -item.coverage, item.section_ref))
        application_quote_issued = tuple(picks[:self.settings['candidate_limit']])
        counts = channel_counts(manual_rows, channels)
        return DocumentLookupRetrieval(application_quote_issued, context, counts, None if application_quote_issued else 'no_relevant_terms',
                         inspect(exhibitor_request_terms,index,application_quote_issued,circular_entries) | {'title_matches':hit_spans(circular_entries,application_quote_issued,cue)})
