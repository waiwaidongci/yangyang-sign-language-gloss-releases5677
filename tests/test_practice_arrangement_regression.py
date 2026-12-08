import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from service.application import Application
from service.domain import workflow
from service.errors import ServiceError
from service.scenario import load_steps, play
from tests import FIXTURE_DIRECTORY


PRACTICE_FIXTURE = FIXTURE_DIRECTORY / 'practice-campus-clips.json'
PRACTICE_SCENARIO = FIXTURE_DIRECTORY / 'practice-demo.json'

EAST_ORDER = ['outward', 'twist', 'hold']


class PracticeArrangementTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'practice.sqlite3'
        self.app = Application(self.path, workflow.configure, workflow.ACTIONS)
        self.packet = json.loads(PRACTICE_FIXTURE.read_text(encoding='utf-8'))
        self._stage_and_publish(self.packet)

    def _stage_and_publish(self, packet, expected_version=0):
        staged = self.app.dispatch('stage-gloss-clips', packet)[0]
        published = self.app.dispatch('publish-gloss-index',
                                      {'packet': packet['packet'], 'expected_version': expected_version})[0]
        return staged, published

    def arrange(self, data, action='arrange-practice'):
        return self.app.dispatch(action, data)[0]

    def plan_count(self):
        with self.app.storage.connection() as db:
            return db.execute('SELECT COUNT(*) AS n FROM practice_plan').fetchone()['n']

    def test_fixture_admits_six_clips_and_quarantines_inverted_timecode(self):
        staged = self.app.dispatch('stage-gloss-clips',
                                   {'packet': 'reuse-check', 'source': 'x',
                                    'entries': self.packet['entries']})[0]
        self.assertEqual((staged['accepted'], staged['rejected']), (6, 1))

    def test_east_class_gets_one_verified_local_primary_per_action(self):
        result = self.arrange({'plan': 'east-full', 'campus': 'east', 'shape': 'flat',
                               'place': 'neutral', 'movement': EAST_ORDER})
        self.assertTrue(result['created'])
        self.assertEqual(result['status'], 'verified')
        self.assertEqual(result['outcome'], 'verified')
        self.assertTrue(result['verified'])
        self.assertEqual(result['primary_count'], 1)
        self.assertEqual(result['primary']['id'], 'east-greeting-full')
        self.assertEqual(result['primary_record_id'], 'east-greeting-full')
        self.assertEqual(result['primary']['variant'], 'east-campus')
        self.assertEqual(result['primary']['clip'], 'east-sheet-03')
        self.assertEqual((result['primary']['start_ms'], result['primary']['end_ms']),
                         (1160, 2870))
        self.assertEqual(result['missing_steps'], [])
        # One primary assignment per requested movement step.
        self.assertEqual([step['movement'] for step in result['steps']], EAST_ORDER)
        self.assertTrue(all(step['covered'] and step['record_id'] == 'east-greeting-full'
                            for step in result['steps']))
        # The incomplete East candidate is retained as an executable clip but
        # never marked verified; the foreign complete clip is not verified either.
        by_id = {clip['id']: clip for clip in result['clips']}
        self.assertFalse(by_id['east-greeting-tail-missing']['verified'])
        self.assertEqual(by_id['east-greeting-tail-missing']['missing_steps'], ['hold'])
        self.assertTrue(by_id['east-greeting-tail-missing']['executable'])
        self.assertFalse(by_id['west-greeting-full']['verified'])
        self.assertFalse(by_id['west-greeting-full']['scope_match'])
        self.assertTrue(by_id['west-greeting-full']['movement_complete'])
        self.assertEqual([clip['id'] for clip in result['clips'] if clip['is_primary']],
                         ['east-greeting-full'])
        self.assertIn('east-greeting-tail-missing',
                      [clip['id'] for clip in result['executable_clips']])

    def test_explicit_variant_and_action_aliases_reach_same_handler(self):
        payload = {'plan': 'alias-plan', 'variant': 'east-campus', 'shape': 'flat',
                   'place': 'neutral', 'movement': EAST_ORDER}
        first = self.arrange(payload, action='create-practice-arrangement')
        self.assertEqual(first['primary_record_id'], 'east-greeting-full')
        second = self.arrange(dict(payload, plan='alias-plan-2'), action='practice-plan')
        self.assertEqual(second['status'], 'verified')
        listing = self.arrange({}, action='list-practice-plans')
        self.assertEqual({plan['plan'] for plan in listing['plans']},
                         {'alias-plan', 'alias-plan-2'})

    def test_incomplete_east_candidate_is_not_verified_but_kept_executable(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        app = Application(Path(directory.name) / 'partial.sqlite3',
                          workflow.configure, workflow.ACTIONS)
        packet = {'packet': 'partial-ledger', 'source': 'partial east clips', 'entries': [
            {'id': 'east-two-steps', 'labels': ['greeting practice'], 'shape': 'flat',
             'place': 'neutral', 'movement': ['outward', 'twist'], 'variant': 'east-campus',
             'clip': 'east-sheet-04', 'use': 'course', 'start_ms': 1200, 'end_ms': 2050}]}
        app.dispatch('stage-gloss-clips', packet)
        app.dispatch('publish-gloss-index', {'packet': 'partial-ledger', 'expected_version': 0})
        result = app.dispatch('arrange-practice', {'plan': 'partial-plan', 'campus': 'east',
                                                   'shape': 'flat', 'place': 'neutral',
                                                   'movement': EAST_ORDER})[0]
        self.assertEqual(result['status'], 'missing_movement')
        self.assertFalse(result['verified'])
        self.assertEqual(result['primary_count'], 1)
        self.assertEqual(result['primary']['id'], 'east-two-steps')
        self.assertEqual(result['missing_steps'], ['hold'])
        self.assertEqual(result['diagnosis']['code'], 'missing_movement')
        self.assertIn('hold', result['diagnosis']['message'])
        self.assertIn('缺', result['diagnosis']['message'])
        # The retained primary still carries executable timecodes.
        self.assertEqual(result['primary']['start_ms'], 1200)
        self.assertEqual(result['primary']['end_ms'], 2050)
        self.assertEqual(result['executable_clips'][0]['id'], 'east-two-steps')
        hold_step = result['steps'][2]
        self.assertEqual(hold_step['movement'], 'hold')
        self.assertFalse(hold_step['covered'])
        self.assertIsNone(hold_step['primary'])
        self.assertEqual([s['record_id'] for s in result['steps'][:2]],
                         ['east-two-steps', 'east-two-steps'])

    def test_switch_variant_diagnosis_keeps_one_foreign_primary_unverified(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        app = Application(Path(directory.name) / 'west.sqlite3',
                          workflow.configure, workflow.ACTIONS)
        packet = {'packet': 'west-ledger', 'source': 'west clips only', 'entries': [
            {'id': 'west-full-only', 'labels': ['greeting practice'], 'shape': 'flat',
             'place': 'neutral', 'movement': EAST_ORDER, 'variant': 'west-campus',
             'clip': 'west-reference-4', 'use': 'course', 'start_ms': 1160, 'end_ms': 2870}]}
        app.dispatch('stage-gloss-clips', packet)
        app.dispatch('publish-gloss-index', {'packet': 'west-ledger', 'expected_version': 0})
        result = app.dispatch('arrange-practice', {'plan': 'west-plan', 'campus': 'east',
                                                  'shape': 'flat', 'place': 'neutral',
                                                  'movement': EAST_ORDER})[0]
        self.assertEqual(result['status'], 'switch_variant')
        self.assertFalse(result['verified'])
        self.assertEqual(result['primary_count'], 1)
        self.assertEqual(result['primary']['id'], 'west-full-only')
        self.assertFalse(result['primary']['verified'])
        self.assertFalse(result['primary']['scope_match'])
        self.assertEqual(result['diagnosis']['suggested_variant'], 'west-campus')
        self.assertEqual(result['diagnosis']['remedy'], 'switch_variant')
        self.assertIn('换变体', result['message'])
        # The swapped-in clip is still an executable retained segment.
        self.assertEqual(result['clips'][0]['id'], 'west-full-only')

    def test_retry_reuses_plan_record_and_conflicting_request_is_rejected(self):
        payload = {'plan': 'retry-plan', 'shape': 'flat', 'place': 'neutral',
                   'movement': EAST_ORDER}
        first = self.arrange(payload)
        second = self.arrange(payload)
        self.assertTrue(first['created'])
        self.assertFalse(second['created'])
        self.assertEqual(second['primary_record_id'], first['primary_record_id'])
        self.assertEqual(self.plan_count(), 1)
        with self.assertRaises(ServiceError) as caught:
            self.arrange(dict(payload, movement=['up', 'down']))
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(caught.exception.code, 'plan_reused')
        self.assertEqual(self.plan_count(), 1)

    def test_request_without_plan_id_gets_stable_auto_plan(self):
        payload = {'shape': 'flat', 'place': 'neutral', 'movement': EAST_ORDER}
        first = self.arrange(payload)
        second = self.arrange(payload)
        self.assertTrue(first['plan'].startswith('auto-'))
        self.assertEqual(first['plan'], second['plan'])
        self.assertFalse(second['created'])
        self.assertEqual(self.plan_count(), 1)

    def test_source_update_drops_invalid_clip_and_original_id_remains_traceable(self):
        payload = {'plan': 'update-plan', 'shape': 'flat', 'place': 'neutral',
                   'movement': EAST_ORDER}
        first = self.arrange(payload)
        self.assertEqual(first['primary_record_id'], 'east-greeting-full')
        # Source update formally withdraws the complete East clip and publishes v2.
        amendment = {'packet': 'practice-east-amendment',
                     'source': 'Withdraw complete east clip',
                     'entries': [{'id': 'east-greeting-full', 'op': 'withdraw'}]}
        self.app.dispatch('stage-gloss-clips', amendment)
        self.app.dispatch('publish-gloss-index',
                          {'packet': 'practice-east-amendment', 'expected_version': 1})
        retry = self.arrange(payload)
        self.assertFalse(retry['created'])
        self.assertEqual(retry['version'], 2)
        self.assertNotIn('east-greeting-full', retry['retained_clip_ids'])
        self.assertEqual(retry['status'], 'missing_movement')
        self.assertEqual(retry['primary_record_id'], 'east-greeting-tail-missing')
        # The original number is preserved for back-reference.
        self.assertEqual(retry['origin']['primary_record_id'], 'east-greeting-full')
        inspection = self.arrange({'plan': 'update-plan'}, action='inspect-practice-plan')
        self.assertEqual(inspection['invalidated_records'], ['east-greeting-full'])
        change = next(c for c in inspection['record_changes'] if c['record'] == 'east-greeting-full')
        self.assertEqual(change['status'], 'withdrawn_from_release')
        self.assertFalse(change['still_practicable'])
        original = inspection['original_primary_record']
        self.assertEqual(original['id'], 'east-greeting-full')
        self.assertEqual(original['first_version'], 1)
        self.assertEqual(original['start_ms'], 1160)
        # The immutable v1 release still serves the original identifier.
        archived = self.app.dispatch('browse-publication',
                                     {'version': 1, 'limit': 100})[0]
        self.assertIn('east-greeting-full', {row['id'] for row in archived['records']})
        current = self.app.dispatch('browse-publication',
                                    {'version': 2, 'limit': 100})[0]
        self.assertNotIn('east-greeting-full', {row['id'] for row in current['records']})

    def test_block_incident_makes_clip_non_practicable_but_keeps_trace(self):
        flag = {'incident': 'practice-hold', 'record': 'east-greeting-full', 'effect': 'block',
                'cause': 'Source discrepancy under review', 'expected_incident_sequence': 0}
        self.app.dispatch('flag-evidence', flag)
        result = self.arrange({'plan': 'blocked-plan', 'shape': 'flat', 'place': 'neutral',
                               'movement': EAST_ORDER})
        ids = result['retained_clip_ids']
        self.assertNotIn('east-greeting-full', ids)
        self.assertEqual([w['id'] for w in result['withheld']], ['east-greeting-full'])
        self.assertTrue(result['withheld'][0]['incidents'][0]['incident'] == 'practice-hold')
        self.assertEqual(result['withheld'][0]['incidents'][0]['effect'], 'block')
        # The best visible East partial becomes the single primary with a gap.
        self.assertEqual(result['status'], 'missing_movement')
        self.assertEqual(result['primary_record_id'], 'east-greeting-tail-missing')

    def test_inspect_unknown_plan_is_404(self):
        with self.assertRaises(ServiceError) as caught:
            self.arrange({'plan': 'ghost-plan'}, action='inspect-practice-plan')
        self.assertEqual(caught.exception.status, 404)
        self.assertEqual(caught.exception.code, 'plan_unknown')

    def test_list_plans_paginates_by_identifier(self):
        for name in ('plan-a', 'plan-b', 'plan-c'):
            self.arrange({'plan': name, 'shape': 'flat', 'place': 'neutral',
                          'movement': EAST_ORDER})
        page = self.arrange({'limit': 2}, action='list-practice-plans')
        self.assertEqual([p['plan'] for p in page['plans']], ['plan-a', 'plan-b'])
        self.assertEqual(page['next_after'], 'plan-b')
        second = self.arrange({'after': page['next_after'], 'limit': 2},
                              action='list-practice-plans')
        self.assertEqual([p['plan'] for p in second['plans']], ['plan-c'])
        self.assertIsNone(second['next_after'])

    def test_invalid_teacher_inputs_are_rejected(self):
        cases = [
            {'plan': 'bad-shape', 'shape': 'triangle', 'place': 'neutral', 'movement': ['up']},
            {'plan': 'bad-place', 'shape': 'flat', 'place': 'wall', 'movement': ['up']},
            {'plan': 'bad-move', 'shape': 'flat', 'place': 'neutral', 'movement': ['fly']},
            {'plan': 'empty-move', 'shape': 'flat', 'place': 'neutral', 'movement': []},
            {'plan': 'Bad Plan!', 'shape': 'flat', 'place': 'neutral', 'movement': ['up']},
            {'shape': 'flat', 'place': 'neutral'},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(ServiceError) as caught:
                    self.arrange(payload)
                self.assertEqual(caught.exception.status, 422)
                self.assertEqual(caught.exception.code, 'invalid_action_input')

    def test_documented_scenario_file_passes_end_to_end(self):
        app = Application(self.path.parent / 'scenario.sqlite3',
                          workflow.configure, workflow.ACTIONS)
        steps = load_steps(PRACTICE_SCENARIO)
        report = play(app, steps)
        self.assertEqual(report['passed'], len(steps))
        self.assertGreaterEqual(report['passed'], 12)


class PracticeHttpTests(unittest.TestCase):
    def test_action_is_exposed_over_http(self):
        import json as _json
        from http.client import HTTPConnection
        from threading import Thread

        from service.http_api import ApiServer

        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        app = Application(Path(directory.name) / 'http.sqlite3', workflow.configure,
                          workflow.ACTIONS)
        packet = json.loads(PRACTICE_FIXTURE.read_text(encoding='utf-8'))
        app.dispatch('stage-gloss-clips', packet)
        app.dispatch('publish-gloss-index', {'packet': packet['packet'], 'expected_version': 0})
        server = ApiServer(('127.0.0.1', 0), app)
        self.addCleanup(server.server_close)
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)
        conn = HTTPConnection(*server.server_address, timeout=5)
        body = _json.dumps({'plan': 'http-plan', 'campus': 'east', 'shape': 'flat',
                            'place': 'neutral', 'movement': EAST_ORDER})
        conn.request('POST', '/v1/actions/arrange-practice', body,
                     {'Content-Type': 'application/json'})
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        payload = _json.loads(response.read())
        self.assertFalse(payload['replayed'])
        self.assertEqual(payload['result']['primary_record_id'], 'east-greeting-full')
        conn.close()


if __name__ == '__main__':
    unittest.main()
