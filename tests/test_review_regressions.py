import sqlite3
import unittest
from unittest.mock import AsyncMock, patch

from cryptography.fernet import Fernet
from fastapi import HTTPException
from backend import main as wb
from backend.audit import Audit
from backend.comparison_results import from_logs, overall_status
from backend.ingest import SafeWriter
from backend.target_keys import selection


class ReviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE objects(kind TEXT,id TEXT,body TEXT,PRIMARY KEY(kind,id))')
        for name,value in {'db':self.db, 'cipher':Fernet(Fernet.generate_key())}.items():
            self.enterContext(patch.object(wb,name,value))
        self.source = wb.save_profile({'id':'s','name':'source','url':'redis://host:6379/0'})
        self.target = wb.save_profile({'id':'t','name':'target','url':'redis://host:6379/1'})

    def test_partial_evidence_in_new_and_stored_results(self):
        run={'status':'SUCCEEDED','exit_code':0,'snapshot':{'kind':'compare'}}
        logs=[{'origin':'riotx','message':'Comparing 100% [=] 10/10 (0 / 0) ?/sOK 1'}]
        self.assertEqual(from_logs(run,logs)['status'],'UNDETERMINED')
        old=run|{'comparison_result':{'status':'SAME','matching':1,'source_total':10}}
        self.assertEqual(wb.public_run(old)['comparison_result']['status'],'UNDETERMINED')
        self.assertEqual(old['comparison_result']['status'],'SAME')

    def test_target_extra_overrides_overall_match(self):
        self.assertEqual(overall_status({'status':'SAME','target_check':{'status':'COMPLETE','count':1,'scanned':2}}),'DIFFERENT')
        self.assertEqual(overall_status({'status':'SAME','target_check':{'status':'INCOMPLETE'}}),'INCOMPLETE')

    def test_target_key_selection(self):
        selected=selection({'key-include':['order:*','cat:??'],'key-exclude':[r'order:\*']})
        self.assertTrue(selected('cat:😀'.encode()))
        self.assertTrue(selected(b'order:9'))
        self.assertFalse(selected(b'order:*'))
        self.assertFalse(selected(b'foreign:1'))

    async def test_active_run_outlives_history_window(self):
        def add(ident,status):
            wb.put('run',{'id':ident,'status':status,'snapshot':{'kind':'replicate'}})
        add('live','RUNNING')
        for i in range(205):
            add(str(i),'SUCCEEDED')
        runs=(await wb.state())['runs']
        self.assertEqual(len(runs),201)
        self.assertEqual(runs[0]['id'],'live')

    async def test_pubsub_treats_db_numbers_as_one_service(self):
        with patch.object(wb,'build_command'):
            with self.assertRaises(HTTPException) as error:
                await wb.preflight({'kind':'pubsub','source_id':'s','target_id':'t'})
            self.assertEqual(error.exception.status_code,409)
            await wb.preflight({'kind':'replicate','source_id':'s','target_id':'t'})

    def test_cdc_route_change_requires_fresh_checkpoint_but_password_rotation_works(self):
        job={'id':'cdc','kind':'databricks-import','target_id':'t','connector':{'generated':True}}
        wb.put('run',{'id':'r','job_id':'cdc','snapshot':job|{'_endpoint_signature':wb.endpoint_signature(job)}})
        wb.save_profile(wb.secret_profile('t')|{'password':'rotated'})
        wb.check_cdc_checkpoint(job)
        wb.save_profile(wb.secret_profile('t')|{'url':'redis://new-host:6379/0'})
        with self.assertRaises(HTTPException):
            wb.check_cdc_checkpoint(job)
        wb.check_cdc_checkpoint(job|{'id':'fresh'})

    async def test_expiry_during_bloom_or_audit_wait(self):
        target=AsyncMock()
        audit=Audit(self.db,wb.cipher,'ttl')
        writer=SafeWriter(target,{'url':'redis://target'},{},audit,'observe')
        with patch('backend.ingest.time.monotonic',return_value=11):
            self.assertEqual(await writer.write(b'k',b'v',expires_at=10),'expired')
        target.eval.assert_not_awaited()
        self.assertEqual(audit.summary()['expired'],1)
