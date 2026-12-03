from dataclasses import replace
from time import time

from .storage import PowerLedger, Problem, as_object, fingerprint, key, number, whole
from .confirmation import build_confirmation_report
from .power_glossary.service import PowerGlossaryRewriter
from .service_circulars.service import ServiceCircularsCatalog
from .exhibitor_access.contracts import ExhibitorAccessDemand, ExhibitorAccessGate
from .exhibitor_access.eligibility import diagnose_entry
from .exhibitor_access.service import ExhibitorAccessRestrictions
from .document_lookup.service import DocumentLookupFinder
from .circular_age.service import CircularAgeObservations, freshness, selection_counts
from .paragraph_answer.service import ParagraphAnswerDeskDecision
from .reference_ticket.contracts import ReferenceTicketBinding
from .reference_ticket.service import ReferenceTicketReceipts



class PowerDesk:
    def __init__(self, path, settings, clock=None):
        self.clock = clock or (lambda: int(time()))
        self.settings = settings
        self.ledger = PowerLedger(path)
        self.rewrite = PowerGlossaryRewriter()
        self.catalog = ServiceCircularsCatalog()
        self.policies = ExhibitorAccessRestrictions(settings)
        self.finder = DocumentLookupFinder(settings)
        self.features = CircularAgeObservations(settings)
        self.decider = ParagraphAnswerDeskDecision(settings)
        self.receipts = ReferenceTicketReceipts(settings)
        self.experiments = None
        self.commands = {'stage': self.catalog.stage, 'publish': self.catalog.publish, 'restore': self.catalog.restore,
                         'lexicon': self.rewrite.update, 'restrictions': self.policies.update,
                         'observations': self.features.append}
        self.streams = ['catalog', 'lexicon', 'restrictions', 'observations']
        if self.experiments is not None:
            self.streams.append('experiments')
            self.commands['experiment'] = self.experiments.update

    def manage(self, action, application_quote_form):
        power_endpoint = self.commands.get(action)
        if power_endpoint is None:
            raise Problem('operation_missing', action, 404)
        with self.ledger.transaction(writing=True) as manual_transaction:
            return power_endpoint(manual_transaction, as_object(application_quote_form, 'administrative document'))

    def editions(self):
        with self.ledger.transaction() as manual_transaction:
            now = self.clock()
            return {circular_name: {'active': manual_transaction.edition(circular_name, at=now).marker, 'head': manual_transaction.edition(circular_name).marker}
                    for circular_name in self.streams}

    def _live(self, manual_transaction, now):
        live = {circular_name: manual_transaction.edition(circular_name, at=now).marker for circular_name in self.streams}
        return live | {'settings': fingerprint(self.settings)}

    def _request(self, application_quote_form, now):
        manual_data = as_object(application_quote_form, 'query')
        demand_band_permitted = {'text', 'scope', 'request_id', 'subject', 'at', 'amount', 'limit', 'district', 'category',
                   'load_kw', 'from_request', 'experiment', 'booth'}
        unknown = sorted(manual_data.keys() - demand_band_permitted)
        if unknown:
            raise Problem('unrecognized_query_field', ', '.join(unknown))
        electricity_result = {circular_name: key(manual_data[circular_name], circular_name) for circular_name in ('scope', 'district', 'category', 'from_request', 'experiment') if circular_name in manual_data}
        electricity_result['request_id'] = key(manual_data.get('request_id'), 'request_id')
        electricity_result['subject'] = key(manual_data.get('subject', electricity_result['request_id']), 'subject')
        electricity_result['text'] = key(manual_data.get('text'), 'text', 420)
        electricity_result['limit'] = whole(manual_data.get('limit', 4), 'limit', 1, self.settings['display_limit'])
        electricity_result['amount'] = whole(manual_data.get('amount', 1), 'amount', 1, self.settings['max_request'])
        if 'booth' in manual_data:
            electricity_result['booth'] = key(manual_data['booth'], 'booth')
        if 'load_kw' in manual_data:
            electricity_result['load_kw'] = number(manual_data['load_kw'], 'load_kw')
        if 'at' in manual_data:
            electricity_result['at'] = whole(manual_data['at'], 'at', high=now)
        return electricity_result

    def search(self, application_quote_form, scheduler):
        scheduler = key(scheduler, 'actor')
        with self.ledger.transaction(writing=True) as manual_transaction:
            now = self.clock()
            exhibitor_request = self._request(application_quote_form, now)
            digest = self.receipts.request_key(exhibitor_request)
            exhibitor_request.setdefault('at', now)
            live = self._live(manual_transaction, now)
            existing = self.receipts.cached(manual_transaction, scheduler, exhibitor_request['request_id'], digest, live)
            if existing is not None:
                return self.receipts.recheck(manual_transaction, existing, scheduler, now, self.catalog, self.policies)
            return self.execute(manual_transaction, scheduler, exhibitor_request, now, live, digest)

    def candidates_at(self, manual_transaction, exhibitor_request_demand, as_of, now):
        manual_version, circular_entries = self.catalog.at(manual_transaction, as_of)
        if as_of != now:
            # Grant history is usable only when the principal still has access.
            permitted = self.policies.covers(manual_transaction, exhibitor_request_demand.actor, circular_entries, now)
            circular_entries = tuple(item for item in circular_entries if item.section_ref in permitted)
            if self.settings['citations']:
                wiring_current = {item.section_ref: item for item in self.catalog.at(manual_transaction, now)[1]}
                circular_entries = tuple(item for item in circular_entries if wiring_current.get(item.section_ref) == item)
        return manual_version, circular_entries

    def execute(self, manual_transaction, scheduler, exhibitor_request, now, live, digest):
        at = exhibitor_request['at']
        manual_history = ()
        if 'from_request' in exhibitor_request:
            earlier = self.receipts.retrieve(manual_transaction, scheduler, exhibitor_request['from_request'], live)
            if earlier['as_of'] > at or earlier['subject'] != exhibitor_request['subject']:
                raise Problem('invalid_conversation', 'prior turn belongs to another subject or later time', 409)
            self.receipts.recheck(manual_transaction, earlier, scheduler, now, self.catalog, self.policies)
            manual_history = earlier['context_terms']
        words = self.rewrite.prepare(manual_transaction, exhibitor_request, at, manual_history)
        exhibitor_request_demand = ExhibitorAccessDemand.read(exhibitor_request, scheduler)
        catalog_version, circular_entries = self.candidates_at(manual_transaction, exhibitor_request_demand, at, now)
        guarded = self.policies.apply(manual_transaction, circular_entries, words, exhibitor_request_demand, at)
        ancestry = {'catalog': catalog_version, 'lexicon': words.edition, 'restrictions': guarded.edition}
        circular_hits = self.finder.search(words, guarded.accepted, ancestry)
        names = {circular_candidate.section_ref for circular_candidate in circular_hits.matches}
        matched_entries = tuple(circular for circular in guarded.accepted if circular.section_ref in names)
        ancestry['observations'], review_span_signals = self.features.at(manual_transaction, matched_entries, at)
        confirmation_events = self.receipts.confirmation_history(
            manual_transaction, scheduler, exhibitor_request['subject'], at, exhibitor_request.get('booth'))
        control = self.experiments.assignment(manual_transaction, exhibitor_request, exhibitor_request_demand, at, now) if self.experiments is not None else None
        application_quote_selection = self.decider.choose(matched_entries, circular_hits.matches, review_span_signals, words, exhibitor_request_demand, exhibitor_request, at, confirmation_events, control)
        if self.experiments is not None and application_quote_selection.lines:
            ancestry['experiments'] = live['experiments']
            self.experiments.log_display(manual_transaction, control, application_quote_selection.details['routing'], now)
        application_quote_selection.details['signal_summary'] = selection_counts(review_span_signals)
        application_quote_selection.details['signal_freshness'] = freshness(review_span_signals,self.settings['feature_ttl'])
        application_quote_selection.details['confirmation'] = self._confirmation_report(
            manual_transaction, at, confirmation_events, application_quote_selection, guarded, words, exhibitor_request_demand)
        binding = ReferenceTicketBinding(ancestry, live, circular_hits.context_key)
        return self.receipts.write(manual_transaction, scheduler, exhibitor_request, digest, words, circular_hits, guarded, application_quote_selection, binding)

    def _confirmation_report(self, manual_transaction, at, events, selection, guarded, words, demand):
        restrictions = manual_transaction.edition('restrictions', at=at)
        gates = tuple(ExhibitorAccessGate(**rule) for rule in restrictions.value or ())
        _marker, catalog_entries = self.catalog.at(manual_transaction, at)
        catalog_by_ref = {entry.section_ref: entry for entry in catalog_entries}
        accepted_refs = {entry.section_ref for entry in guarded.accepted}

        def diagnose(item_id):
            entry = catalog_by_ref.get(item_id)
            if entry is None:
                return 'clause_not_currently_published'
            return diagnose_entry(entry, gates, words, demand, at, self.settings)

        return build_confirmation_report(events, selection.lines, catalog_by_ref, accepted_refs, diagnose, demand)

    def receipt(self, scheduler, request_id):
        with self.ledger.transaction() as manual_transaction:
            now = self.clock()
            electricity_result = self.receipts.retrieve(manual_transaction, scheduler, key(request_id, 'request_id'), self._live(manual_transaction, now))
            return self.receipts.recheck(manual_transaction, electricity_result, scheduler, now, self.catalog, self.policies)

    def feedback(self, scheduler, application_quote_form):
        with self.ledger.transaction(writing=True) as manual_transaction:
            now = self.clock()
            return self.receipts.feedback(manual_transaction, scheduler, application_quote_form, now, self._live(manual_transaction, now),
                                          lambda electricity_result: self.receipts.recheck(manual_transaction, electricity_result, scheduler, now, self.catalog, self.policies))
