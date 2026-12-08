import unittest

from service.domain import semantics
from service.domain.postings import Hit


def segment(identity, **changes):
    base = {'labels': ['greeting variation'], 'shape': 'flat', 'place': 'neutral', 'movement': ['outward', 'twist', 'hold'],
            'variant': 'east-campus', 'clip': 'beginner-reference', 'use': 'course', 'start_ms': 1000, 'end_ms': 2400}
    return Hit(identity, 'first', 1, semantics.clean(base | changes)), []


class SignFormTests(unittest.TestCase):
    def setUp(self):
        self.q = {'gloss': 'Greeting variation', 'shape': 'flat', 'place': 'neutral',
                  'movement': ['outward', 'twist', 'hold']}

    def test_movement_terms_include_adjacent_ordered_keys(self):
        query = semantics.query(self.q)
        self.assertIn('pair/outward/twist', semantics.terms(query))
        self.assertNotIn('pair/twist/outward', semantics.terms(query))

    def test_ordered_matching_discounts_reordered_movements(self):
        canonical = ('outward', 'twist', 'hold')
        self.assertEqual(semantics.align(canonical, canonical), 0)
        self.assertEqual(semantics.align(canonical, ('twist', 'outward', 'hold')), 2)

    def test_wildcard_stays_partial_even_with_exact_other_cues(self):
        query = semantics.query(self.q | {'movement': ['outward', '?', 'hold']})
        self.assertEqual(semantics.evaluate([segment('one')], query)['outcome'], 'partial_sign_description')

    def test_equal_form_variants_require_explicit_variant_selector(self):
        hits = [segment('east'), segment('west', variant='west-campus')]
        answer = semantics.evaluate(hits, semantics.query(self.q))
        self.assertEqual(answer['outcome'], 'variant_confirmation_needed')
        selected = semantics.evaluate(hits, semantics.query(dict(self.q, variant='west-campus')))
        self.assertEqual(selected['match_ids'], ['west'])

    def test_segment_minimum_duration_is_real(self):
        with self.assertRaisesRegex(ValueError, 'segment must last'):
            segment('broken', start_ms=1010, end_ms=1020)

    def test_reference_intent_does_not_suggest_course_only_segment(self):
        query = semantics.query(self.q | {'use': 'reference'})
        report = semantics.evaluate([segment('one')], query)
        self.assertEqual(report['outcome'], 'no_described_sign_form')
