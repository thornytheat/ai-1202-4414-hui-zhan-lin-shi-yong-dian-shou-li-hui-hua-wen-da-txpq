from dataclasses import replace
import unittest

from exhibitpower.fixtures import load_scenario, load_settings
from exhibitpower.service_circulars.contracts import ServiceCircularsEntry
from exhibitpower.exhibitor_access.contracts import ExhibitorAccessDemand
from exhibitpower.power_glossary.contracts import PowerGlossaryInquiry
from exhibitpower.power_glossary.service import token_values
from exhibitpower.circular_age.contracts import CircularAgeFeature
from exhibitpower.document_lookup.contracts import DocumentLookupMatch
from exhibitpower.paragraph_answer.contracts import ParagraphAnswerCandidate, ParagraphAnswerDecisionInput
from exhibitpower.paragraph_answer.selection import plan


class TestDecision(unittest.TestCase):
    def setUp(self):
        self.settings = load_settings()
        scenario = load_scenario()
        rows = scenario['catalog']['changes'][:3]
        self.candidates = tuple(ParagraphAnswerCandidate(ServiceCircularsEntry.read(row), DocumentLookupMatch(row['identifier'],(),0.17,0.85),
                                          CircularAgeFeature(value,'live',0,None))
                                for row, value in zip(rows, (30, 12, 22)))
        first = scenario['query']
        terms = token_values('临电开户')
        self.view = ParagraphAnswerDecisionInput(PowerGlossaryInquiry('临电开户', terms, (), (), (), (), {}), ExhibitorAccessDemand.read(first,'reader'),
                                  first['at'],first['limit'],first['subject'],first['request_id'],(),{})

    def decide(self, candidates=None, view=None):
        return plan(self.candidates if candidates is None else candidates, view or self.view, self.settings)

    def test_empty_candidates_have_typed_reason(self):
        self.assertEqual(self.decide(()).reasons, {'no_candidates':1})

    def test_online_business_outcome_from_measured_inputs(self):
        result = self.decide()
        self.assertEqual(result.status, 'cited')
        self.assertTrue(result.lines)
        supplied = {item.section_ref:item.entry.appointment_slots for item in self.candidates}
        self.assertTrue(all(0 < item.quantity <= supplied[item.candidate.section_ref] for item in result.lines))

    def test_optional_order_is_deterministic(self):
        result = self.decide()
        backwards = self.decide(tuple(reversed(self.candidates)))
        self.assertEqual(backwards, result)

    def test_display_budget_caps_recommendations(self):
        result = self.decide(view=replace(self.view,limit=1))
        self.assertLessEqual(len(result.lines),1)

    def test_domain_edge_changes_actual_recommendation(self):
        copy = replace(self.candidates[0],entry=replace(self.candidates[0].entry,section_ref='copy'))
        result = self.decide((self.candidates[0],copy))
        self.assertEqual(len(result.details['citations']),1)
        self.assertTrue(result.details['citations'][0]['quote'].startswith('临电开户'))

    def test_explanation_tracks_the_returned_items(self):
        result = self.decide()
        documents = result.describe()['items']
        observed = {item.section_ref:item.feature.value for item in self.candidates}
        for item in documents:
            self.assertEqual(item['signals']['value'], observed[item['identifier']])
            self.assertTrue(item['reason'])
