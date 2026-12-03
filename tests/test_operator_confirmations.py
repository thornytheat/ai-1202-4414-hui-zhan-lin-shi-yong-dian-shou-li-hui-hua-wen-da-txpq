from concurrent.futures import ThreadPoolExecutor
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest

from exhibitpower.confirmation import resolve_confirmations
from exhibitpower.desk import PowerDesk
from exhibitpower.fixtures import load_scenario, load_settings, stage_initial
from exhibitpower.server import Service, ROOT_ROUTE
from exhibitpower.service_circulars.contracts import ServiceCircularsEntry
from exhibitpower.exhibitor_access.contracts import ExhibitorAccessDemand
from exhibitpower.power_glossary.contracts import PowerGlossaryInquiry
from exhibitpower.power_glossary.service import token_values
from exhibitpower.circular_age.contracts import CircularAgeFeature
from exhibitpower.document_lookup.contracts import DocumentLookupMatch
from exhibitpower.paragraph_answer.contracts import ParagraphAnswerCandidate, ParagraphAnswerDecisionInput
from exhibitpower.paragraph_answer.selection import plan


def ask(site, route, body=None, token=None):
    headers = {'Content-Type': 'application/json'}
    if token is not None:
        headers['Authorization'] = 'Bearer ' + token
    request = Request(site + route, data=json.dumps(body).encode() if body is not None else None, headers=headers)
    try:
        with urlopen(request, timeout=5) as result:
            return result.status, json.load(result)
    except HTTPError as error:
        with error:
            return error.code, json.load(error)


class ConfirmationDeskCase(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'operator-confirmation.sqlite3'
        self.data = load_scenario()
        self.query = self.data['query']
        self.t0 = self.query['at']
        self.now = self.t0
        self.desk = PowerDesk(self.path, load_settings(), lambda: self.now)
        stage_initial(self.desk, self.data)
        self.actor = 'reader'
        self.first = self.desk.search(self.query, self.actor)
        self.north = 'power-north'
        self.west = 'power-west'
        self.west_row = next(row for row in self.data['catalog']['changes'] if row['identifier'] == self.west)
        self.assertEqual([item['identifier'] for item in self.first['application_quotes']],
                        [self.north, self.west])

    def search(self, **options):
        return self.desk.search(self.query | options, self.actor)

    def record(self, kind, action_id, item=None, request_id='first-look', **extra):
        body = dict(request_id=request_id, action_id=action_id, item_id=item or self.west, kind=kind)
        body.update(extra)
        return self.desk.feedback(self.actor, body)

    def confirm(self, action_id='confirm-west', **extra):
        return self.record('confirm', action_id, **extra)

    def withdraw(self, action_id='withdraw-west', **extra):
        return self.record('withdraw', action_id, **extra)

    def republish_west(self, draft='confirmation-edition', effective_at=1780000600, **changes):
        row = copy.deepcopy(self.west_row)
        row['sequence'] = 2
        row.update(changes)
        staged = self.desk.manage('stage', dict(draft=draft, expected_generation=1, changes=[row]))
        self.assertEqual(staged['rejected'], [])
        published = self.desk.manage('publish', dict(draft=draft, effective_at=effective_at))
        self.assertEqual(published['edition']['generation'], 2)
        self.now = effective_at + 80
        return row

    def test_confirmed_clause_ranks_ahead_of_later_replies_in_same_booth(self):
        self.confirm()
        later = self.search(request_id='round-two')
        self.assertEqual([item['identifier'] for item in later['application_quotes']][0], self.west)
        west_line = next(item for item in later['application_quotes'] if item['identifier'] == self.west)
        self.assertEqual(west_line['confirmation']['action_id'], 'confirm-west')
        basis = later['details']['confirmation']
        self.assertEqual([row['identifier'] for row in basis['applied']], [self.west])
        self.assertEqual(basis['applied'][0]['position'], 0)
        self.assertEqual(later['details']['confirmation_basis']['applied'][0]['state'], 'confirmed')

    def test_confirmation_does_not_cross_subject_or_booth_scope(self):
        self.confirm()
        other_subject = self.search(request_id='other-business', subject='another-booth')
        self.assertEqual(other_subject['application_quotes'][0]['identifier'], self.north)

        booth_query = self.query | {'request_id': 'booth-a-first', 'subject': 'biz-1', 'booth': '展位甲'}
        self.desk.search(booth_query, self.actor)
        self.record('confirm', 'booth-a-confirm', request_id='booth-a-first', booth='展位甲')
        same_booth = self.desk.search(self.query | {'request_id': 'booth-a-next', 'subject': 'biz-1', 'booth': '展位甲'},
                                      self.actor)
        other_booth = self.desk.search(self.query | {'request_id': 'booth-b-next', 'subject': 'biz-1', 'booth': '展位乙'},
                                       self.actor)
        self.assertEqual(same_booth['application_quotes'][0]['identifier'], self.west)
        self.assertEqual(other_booth['application_quotes'][0]['identifier'], self.north)

    def test_withdraw_cancels_confirmation_and_retried_original_cannot_restore_rank(self):
        self.confirm()
        boosted = self.search(request_id='boosted-round')
        self.assertEqual(boosted['application_quotes'][0]['identifier'], self.west)

        self.withdraw(target_action_id='confirm-west')
        restored = self.search(request_id='withdrawn-round')
        self.assertEqual([item['identifier'] for item in restored['application_quotes']], [self.north, self.west])

        # 迟到/重试的原确认使用同一 action_id，存储层去重，不得再抬高排名。
        retry = self.confirm()
        self.assertTrue(retry['duplicate'])
        again = self.search(request_id='retry-round')
        self.assertEqual([item['identifier'] for item in again['application_quotes']], [self.north, self.west])
        self.assertEqual(again['details']['confirmation']['active_count'], 0)
        self.assertEqual(again['details']['confirmation']['withdrawn'][0]['state'], 'withdrawn')
        with self.desk.ledger.transaction() as tx:
            self.assertEqual(tx.sql.execute('SELECT COUNT(*) FROM actions').fetchone()[0], 2)

    def test_simultaneous_confirm_and_withdraw_race_keeps_withdrawal(self):
        with Service(('127.0.0.1', 0), self.desk, 'terminal-operator', {'staff': 'staff-roster-demo'}) as service:
            thread = Thread(target=service.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            try:
                site = 'http://127.0.0.1:' + str(service.server_port)
                status, _ = ask(site, ROOT_ROUTE, self.query)
                self.assertEqual(status, 200)
                confirm_body = dict(request_id='first-look', action_id='race-confirm',
                                    item_id=self.west, kind='confirm')
                withdraw_body = dict(request_id='first-look', action_id='race-withdraw',
                                     item_id=self.west, kind='withdraw')
                with ThreadPoolExecutor(max_workers=4) as pool:
                    replies = list(pool.map(lambda body: ask(site, ROOT_ROUTE + '/feedback', body),
                                            [confirm_body, withdraw_body, confirm_body, confirm_body]))
                self.assertTrue(all(status == 200 for status, _ in replies))
                # 撤回成功后，原确认的迟到重试仍被去重/压制。
                status, retry = ask(site, ROOT_ROUTE + '/confirmation', confirm_body)
                self.assertEqual(status, 200)
                self.assertTrue(retry['duplicate'])
                status, final = ask(site, ROOT_ROUTE, self.query | {'request_id': 'race-after'})
                self.assertEqual(status, 200)
                self.assertEqual([item['identifier'] for item in final['application_quotes']], [self.north, self.west])
                self.assertEqual(final['details']['confirmation']['active_count'], 0)
            finally:
                service.shutdown()
                thread.join(timeout=2)

    def test_backfill_only_changes_later_answers_and_receipt_keeps_historical_basis(self):
        before_order = [item['identifier'] for item in self.first['application_quotes']]
        self.assertEqual(self.first['details']['confirmation']['active_count'], 0)

        # 事后补录：时钟前进后才登记确认。
        self.now = self.t0 + 600
        self.record('confirm', 'backfill-confirm', note='值班补录')

        later = self.search(request_id='after-backfill', at=self.now)
        self.assertEqual([item['identifier'] for item in later['application_quotes']][0], self.west)
        self.assertEqual(later['details']['confirmation']['applied'][0]['action_id'], 'backfill-confirm')

        # 补录之前签发的回执回读，仍复现当时的排序依据与次序。
        old_read = self.desk.receipt(self.actor, 'first-look')
        self.assertEqual([item['identifier'] for item in old_read['application_quotes']], before_order)
        self.assertEqual(old_read['details']['confirmation']['active_count'], 0)

        # 新回执回读则复现补录后的排序依据。
        later_read = self.desk.receipt(self.actor, 'after-backfill')
        self.assertEqual([item['identifier'] for item in later_read['application_quotes']][0], self.west)
        self.assertEqual(later_read['details']['confirmation']['applied'][0]['action_id'], 'backfill-confirm')

        # 以补录之前的时刻发起的查询，看不到晚到的补录事件。
        historical = self.search(request_id='historical-at-t0', at=self.t0)
        self.assertEqual(historical['details']['confirmation']['active_count'], 0)
        self.assertEqual([item['identifier'] for item in historical['application_quotes']], before_order)

    def test_edition_change_stops_old_clue_for_changed_conditions_but_keeps_it_where_still_valid(self):
        self.confirm()
        self.republish_west(district='南区')

        changed_query = self.search(request_id='old-district-query', at=self.now, district='北区')
        self.assertNotIn(self.west, [item['identifier'] for item in changed_query['application_quotes']])
        not_applied = changed_query['details']['confirmation']['not_applied']
        self.assertEqual(len(not_applied), 1)
        self.assertEqual(not_applied[0]['identifier'], self.west)
        self.assertEqual(not_applied[0]['reason'], 'district_mismatch')

        new_condition = self.search(request_id='new-district-query', at=self.now, district='南区')
        self.assertEqual(new_condition['application_quotes'][0]['identifier'], self.west)
        self.assertEqual(new_condition['details']['confirmation']['applied'][0]['position'], 0)

        unrestricted = self.search(request_id='district-open-query', at=self.now)
        self.assertEqual(unrestricted['application_quotes'][0]['identifier'], self.west)

    def test_edition_suspension_invalidates_clue_for_the_suspended_clause(self):
        self.confirm()
        self.now = 1780000680
        rules = [{'kind': 'suspend', 'selector': 'identifier', 'subject': self.west,
                  'opens': 1780000600, 'closes': 2051193600, 'reason': 'power_notice_revoked'}]
        self.desk.manage('restrictions', {'expected_generation': 1, 'effective_at': 1780000600, 'rules': rules})
        result = self.search(request_id='suspended-query', at=self.now)
        self.assertNotIn(self.west, [item['identifier'] for item in result['application_quotes']])
        not_applied = result['details']['confirmation']['not_applied']
        self.assertEqual(not_applied[0]['reason'], 'power_notice_revoked')

    def test_unchanged_text_but_narrowed_power_band_defines_which_queries_keep_clue(self):
        self.confirm()
        # 引用原文（detail）原样保留，仅把适用功率上限从 10kW 缩窄到 6kW。
        self.republish_west(load_kw=6.0)

        for load_kw, clue_helps in ((5.0, True), (6.0, True), (8.0, False), (10.0, False)):
            with self.subTest(load_kw=load_kw):
                result = self.search(request_id=f'power-{load_kw}', at=self.now, load_kw=load_kw)
                identifiers = [item['identifier'] for item in result['application_quotes']]
                if clue_helps:
                    self.assertEqual(identifiers[0], self.west)
                    applied = result['details']['confirmation']['applied']
                    self.assertEqual([row['identifier'] for row in applied], [self.west])
                    citation = next(c for c in result['details']['citations'] if c['identifier'] == self.west)
                    self.assertTrue(citation['quote'].startswith('临电开户押金单'))
                else:
                    self.assertNotIn(self.west, identifiers)
                    not_applied = result['details']['confirmation']['not_applied']
                    self.assertEqual(not_applied[0]['reason'], 'load_band_mismatch')
                    self.assertEqual(not_applied[0]['clause_load_kw'], 6.0)
                    self.assertEqual(not_applied[0]['requested_load_kw'], load_kw)


class TestConfirmationFold(unittest.TestCase):
    def test_simultaneous_withdraw_wins_in_either_arrival_order(self):
        same_time = 100
        confirm = {'seq': 1, 'action_id': 'c1', 'kind': 'confirm', 'item_id': 'X', 'happened': same_time}
        withdraw = {'seq': 2, 'action_id': 'w1', 'kind': 'withdraw', 'item_id': 'X', 'happened': same_time}
        active, dispositions = resolve_confirmations([confirm, withdraw])
        self.assertEqual(active, {})
        self.assertEqual(dispositions[0].state, 'withdrawn')

        active, dispositions = resolve_confirmations([withdraw, confirm])
        self.assertEqual(active, {})
        self.assertEqual(dispositions[0].state, 'withdrawn')

    def test_later_new_confirmation_reopens_after_withdrawal(self):
        events = [{'action_id': 'w1', 'kind': 'withdraw', 'item_id': 'X', 'happened': 100},
                  {'action_id': 'c2', 'kind': 'confirm', 'item_id': 'X', 'happened': 200}]
        active, _ = resolve_confirmations(events)
        self.assertEqual(active['X'].action_id, 'c2')

    def test_plan_uses_events_as_ranking_clue(self):
        settings = load_settings()
        scenario = load_scenario()
        rows = scenario['catalog']['changes'][:3]
        candidates = tuple(ParagraphAnswerCandidate(
            ServiceCircularsEntry.read(row),
            DocumentLookupMatch(row['identifier'], (), 0.17, 0.85),
            CircularAgeFeature(value, 'live', 0, None))
            for row, value in zip(rows, (30, 12, 22)))
        query = scenario['query']
        terms = token_values('临电开户')
        events = ({'action_id': 'unit-confirm', 'kind': 'confirm', 'item_id': 'power-west', 'happened': query['at']},)
        view = ParagraphAnswerDecisionInput(
            PowerGlossaryInquiry('临电开户', terms, (), (), (), (), {}),
            ExhibitorAccessDemand.read(query, 'reader'), query['at'], query['limit'],
            query['subject'], query['request_id'], events, {})
        result = plan(candidates, view, settings)
        self.assertEqual(result.status, 'cited')
        self.assertEqual(result.lines[0].candidate.section_ref, 'power-west')
        self.assertEqual(result.lines[0].clue.action_id, 'unit-confirm')


if __name__ == '__main__':
    unittest.main()
