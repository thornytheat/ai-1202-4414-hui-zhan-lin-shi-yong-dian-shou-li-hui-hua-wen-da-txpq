from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest

from exhibitpower.desk import PowerDesk
from exhibitpower.fixtures import follow_changes, load_scenario, load_settings, stage_initial
from exhibitpower.server import ROOT_ROUTE, Service


@contextmanager
def running(desk):
    with Service(('127.0.0.1', 0), desk, 'terminal-operator', {'staff':'staff-roster-demo'}) as service:
        thread = Thread(target=service.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            yield 'http://127.0.0.1:' + str(service.server_port)
        finally:
            service.shutdown()
            thread.join(timeout=2)


def ask(site, route, body=None, token=None):
    headers = {'Content-Type':'application/json'}
    if token is not None:
        headers['Authorization'] = 'Bearer ' + token
    request = Request(site+route, data=json.dumps(body).encode() if body is not None else None, headers=headers)
    try:
        with urlopen(request, timeout=5) as result:
            return result.status, json.load(result)
    except HTTPError as error:
        with error:
            return error.code, json.load(error)


class TestBusinessEntry(unittest.TestCase):
    def setUp(self):
        self.sample = load_scenario()
        self.modified = load_scenario(True)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.now = self.sample['query']['at']
        self.desk = PowerDesk(Path(temp.name)/'live.sqlite3', load_settings(), lambda: self.now)
        self.assertTrue(stage_initial(self.desk, self.sample))

    def test_http_normal_and_dirty_version_lifecycle(self):
        with running(self.desk) as site:
            self.assertEqual(ask(site,'/healthz')[1]['status'],'ok')
            self.assertIn(f'POST {ROOT_ROUTE}',ask(site,'/routes')[1]['routes'])
            status, ordinary = ask(site, ROOT_ROUTE, self.sample['query'])
            self.assertEqual(status,200)
            self.assertEqual(ordinary['outcome'],'cited')
            self.assertGreater(len(ordinary['application_quotes']),0)
            self.assertEqual(ask(site,'/api/admin/editions')[0],401)
            self.assertEqual(ask(site,'/api/admin/editions',token='terminal-operator')[0],200)
            report = follow_changes(self.desk, self.modified)
            self.assertGreaterEqual(sum(len(report[role]['rejected']) for role in ('feed','observations','lexicon')), 7)
            self.now = self.modified['query']['at']
            modified_status, modified = ask(site, ROOT_ROUTE, self.modified['query'])
            self.assertEqual(modified_status,200)
            self.assertEqual(modified['binding']['query_editions']['catalog']['generation'],2)
            self.assertNotEqual(ordinary['binding']['retrieval_key'], modified['binding']['retrieval_key'])
            self.assertEqual(ask(site, ROOT_ROUTE+'/receipt?request_id=first-look')[0],409)
            self.assertEqual(ask(site, ROOT_ROUTE+'/receipt?request_id=after-feed')[1],modified)

    def test_cli_walkthrough_runs_the_same_path(self):
        command = [sys.executable,'-m','exhibitpower','demo','--dirty']
        env = os.environ | {'PYTHONPATH': str(Path(__file__).resolve().parents[1]/'src')}
        proc = subprocess.run(command, capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(proc.returncode,0,proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data['initial']['outcome'],'cited')
        self.assertEqual(data['current']['binding']['query_editions']['observations']['generation'], 2)

    def test_simultaneous_retries_return_a_single_receipt(self):
        with running(self.desk) as site, ThreadPoolExecutor(max_workers=3) as pool:
            replies = list(pool.map(lambda work: ask(site, ROOT_ROUTE,self.sample['query']), range(3)))
        self.assertEqual(replies[0],replies[-1])
        self.assertTrue(all(status == 200 for status, _ in replies))
        with self.desk.ledger.transaction() as tx:
            self.assertEqual(tx.sql.execute('SELECT COUNT(*) FROM receipts').fetchone()[0],1)

    def test_rollback_must_not_resurrect_suspended_result(self):
        # TRAP-35
        follow_changes(self.desk, self.modified)
        self.now = self.modified['query']['at'] + 1
        self.desk.manage('restore', {'target_generation':1,'expected_generation':2,'effective_at': self.now})
        suspend = [{'kind':'suspend','selector':'category','subject':item['category'],
                    'opens':self.now,'closes':self.now+100,'reason':'site_suspended'}
                   for item in self.sample['catalog']['changes']]
        self.desk.manage('restrictions', {'expected_generation':2,'effective_at':self.now,'rules':suspend})
        result = self.desk.search(self.modified['query'] | {'request_id':'after-restore','at':self.now},'reader')
        self.assertEqual(result['binding']['query_editions']['catalog']['generation'],3)
        self.assertEqual(result['retrieval']['fallback'],'all_candidates_filtered')
        self.assertEqual(result['application_quotes'],[])


from exhibitpower.storage import Problem


class TestBoundEvidence(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.normal = load_scenario()
        self.start = self.normal['query']['at']
        self.now = self.start
        self.app = PowerDesk(Path(workspace.name)/'citations.sqlite3',load_settings(),lambda:self.now)
        stage_initial(self.app,self.normal)

    def portions(self, reply):
        return {citation['identifier'] for citation in reply['details'].get('citations',[])}

    def test_private_clause_only_contributes_to_authorised_search(self):
        open_result = self.app.search(self.normal['query'],'reader')
        staff_result = self.app.search(self.normal['query'],'staff')
        private_id = self.normal['catalog']['changes'][1]['identifier']
        self.assertNotIn(private_id,self.portions(open_result))
        self.assertIn(private_id,self.portions(staff_result))
        denied = self.app.search(self.normal['query'] | {'request_id':'no-text','text':'qzzzz'},'reader')
        self.assertEqual(denied['application_quotes'],[])

    def test_policy_time_boundary_expires_same_version_receipt(self):
        grant = self.normal['policy']['rules'][0] | {'closes':self.start+10}
        self.app.manage('restrictions',{'expected_generation':1,'effective_at':self.start,'rules':[grant]})
        answer = self.app.search(self.normal['query'],'staff')
        private_ref = self.normal['catalog']['changes'][1]['identifier']
        self.assertIn(private_ref,self.portions(answer))
        self.now += 10
        with self.assertRaises(Problem) as stale:
            self.app.receipt('staff',self.normal['query']['request_id'])
        self.assertEqual(stale.exception.code,'eligibility_changed')
        historic = self.app.search(self.normal['query'] | {'request_id':'history-read'},'staff')
        self.assertNotIn(private_ref,self.portions(historic))

    def test_policy_release_rechecks_followup_before_reusing_context(self):
        start = self.app.search(self.normal['query'],'staff')
        self.now += 11
        self.app.manage('restrictions',{'expected_generation':1,'effective_at':self.now,'rules':[]})
        next_turn = self.normal['query'] | {'request_id':'followup','from_request':start['request_id'],
                                            'text':'那个', 'at':self.now}
        with self.assertRaises(Problem) as removed:
            self.app.search(next_turn,'staff')
        self.assertEqual(removed.exception.code,'edition_changed')
