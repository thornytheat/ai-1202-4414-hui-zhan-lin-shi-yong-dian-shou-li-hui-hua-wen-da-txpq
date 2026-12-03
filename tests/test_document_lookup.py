from dataclasses import replace
from math import log, log1p, log2
import unittest

from exhibitpower.fixtures import load_scenario, load_settings
from exhibitpower.service_circulars.contracts import ServiceCircularsEntry
from exhibitpower.power_glossary.contracts import PowerGlossaryInquiry
from exhibitpower.document_lookup.service import DocumentLookupFinder
from exhibitpower.document_lookup.matching import fused, lexical


class TestRecall(unittest.TestCase):
    def setUp(self):
        self.finder = DocumentLookupFinder(load_settings())
        self.rows = tuple(ServiceCircularsEntry.read(row) for row in load_scenario()['catalog']['changes'])
        self.query = PowerGlossaryInquiry('zx catalogue', ('zx','catalogue'), (), (), (), (), {})
        self.versions = {'catalog':{'generation':1}, 'lexicon':{'generation':1}}

    def test_reference_single_document_score(self):
        score = lexical({'catalogue':{'entry':3}}, {'entry':32}, ['catalogue'])['entry']
        expected = log(2/1.5) * 2.2 * 3.5 / (1.2 + 3.5)
        self.assertAlmostEqual(score, expected, places=12)

    def test_reciprocal_rank_resists_raw_score_scale(self):
        # TRAP-50
        mixes = {'term':{'a':13.,'b':2.},'alternative':{'b':.1,'c':.01}}
        scaled = dict(mixes, alternative={k: v*100_000 for k,v in mixes['alternative'].items()})
        expected = {'a':{'term':1/13},'b':{'term':1/14,'alternative':1/13},'c':{'alternative':1/14}}
        self.assertEqual(dict(fused(mixes,set('abc'),12,12)), expected)
        self.assertEqual(dict(fused(scaled,set('abc'),12,12)), expected)

    def test_empty_corpus_and_zero_relevant_terms_are_distinct(self):
        # TRAP-43
        plain = self.finder.search(self.query, (), self.versions)
        none = self.finder.search(self.query, self.rows, self.versions)
        self.assertEqual(plain.reason, 'all_candidates_filtered')
        self.assertEqual(none.reason, 'no_relevant_terms')
        self.assertEqual(none.matches, ())

    def test_prior_query_does_not_change_scores_for_current_request(self):
        # TRAP-53
        augmented = [replace(item, circular_heading='catalogue ' + item.circular_heading) for item in self.rows]
        alone = self.finder.search(self.query, augmented, self.versions)
        longer = replace(self.query, terms=tuple(f'distractor{i}' for i in range(90)))
        self.finder.search(longer, augmented, self.versions)
        together = self.finder.search(self.query, list(reversed(augmented)), self.versions)
        self.assertEqual(alone, together)
        self.assertEqual(len(alone.matches), 4)

    def test_input_generation_changes_retrieval_key(self):
        # TRAP-54
        left = self.finder.search(self.query, self.rows, self.versions)
        changed = self.versions | {'lexicon':{'generation':2}}
        right = self.finder.search(self.query, self.rows, changed)
        self.assertNotEqual(left.context_key, right.context_key)
        self.assertEqual(left.matches, right.matches)

    def test_masked_or_nonfinite_scores_are_discarded(self):
        mixes = {'terms':{'a': float('inf'), 'b':-2.0,'private':1e6, 'c':1}}
        self.assertEqual(fused(mixes,set('abc'),2,2), {'c':{'terms':1/3}})
