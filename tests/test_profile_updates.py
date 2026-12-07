"""A past CDC run must not permanently lock a reusable connection profile."""
import json,sqlite3,unittest
from copy import deepcopy
from unittest.mock import patch
import httpx
from cryptography.fernet import Fernet
from backend import main as wb

class ProfileUpdateTests(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row
  self.db.execute('CREATE TABLE objects(kind TEXT,id TEXT,body TEXT,PRIMARY KEY(kind,id))')
  self.patches=[patch.object(wb,'db',self.db),patch.object(wb,'cipher',Fernet(Fernet.generate_key())),patch.object(wb,'subscriber_tasks',{})]
  for p in self.patches:p.start()
  self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=wb.app),base_url='http://workbench.test')
  self.profile=wb.save_profile(dict(id='reusable',name='Reusable connection',url='redis://old.test:6379/0',password='test-only-secret',product='redis',connector={},observe=False))
 async def asyncTearDown(self):
  await self.client.aclose()
  for p in reversed(self.patches):p.stop()
  self.db.close()
 async def test_completed_cdc_source_or_target_history_does_not_lock_profile(self):
  for kind in ['databricks-import','snowflake-import']:
   for field in ['source_id','target_id']:
    with self.subTest(kind=kind,field=field):
     history=dict(id='history',status='SUCCEEDED',snapshot={'kind':kind,field:'reusable','id':'deleted-job'})
     wb.put('run',history);before=deepcopy(wb.objects('run'))
     r=await self.client.put('/api/profiles/reusable',json={**self.profile,'url':'redis://new.test:6380/1','password':None})
     self.assertEqual(r.status_code,200,r.text)
     self.assertEqual(r.json()['url'],'redis://new.test:6380/1')
     self.assertEqual(wb.secret_profile('reusable')['password'],'test-only-secret')
     self.assertEqual(wb.objects('run'),before)
     self.assertNotIn('test-only-secret',r.text)
     # Reset only the profile address so each subtest exercises a real edit.
     wb.save_profile({**wb.secret_profile('reusable'),'url':'redis://old.test:6379/0'})
 async def test_new_connection_is_independent_of_existing_cdc_history(self):
  wb.put('run',dict(id='history',status='SUCCEEDED',snapshot={'kind':'databricks-import','target_id':'reusable'}))
  r=await self.client.post('/api/profiles',json={'name':'New connection','url':'redis://new.test:6379/0'})
  self.assertEqual(r.status_code,200);self.assertNotEqual(r.json()['id'],'reusable')
  self.assertEqual(wb.secret_profile('reusable')['url'],'redis://old.test:6379/0')
