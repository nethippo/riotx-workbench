"""A past CDC run must not permanently lock a reusable connection profile."""
import json,sqlite3,unittest
from copy import deepcopy
from unittest.mock import AsyncMock, patch
import httpx
from cryptography.fernet import Fernet
from backend import main as wb

class ProfileUpdateTests(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row
  self.db.execute('CREATE TABLE objects(kind TEXT,id TEXT,body TEXT,PRIMARY KEY(kind,id))')
  self.redis=AsyncMock()
  self.redis.ping.return_value=True
  self.patches=[patch.object(wb,'db',self.db),patch.object(wb,'cipher',Fernet(Fernet.generate_key())),patch.object(wb,'subscriber_tasks',{})]
  for p in self.patches:p.start()
  self.client_factory=self.enterContext(patch.object(wb,'redis_client',return_value=self.redis))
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
     r=await self.client.put('/api/profiles/reusable',json={**self.profile,'url':'redis://new.test:6380/1','password':'test-only-secret'})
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
  self.redis.ping.assert_awaited_once()
  self.redis.aclose.assert_awaited_once()

 async def test_redis_ping_failure_never_saves_or_exposes_credentials(self):
  for failure,expected in [
      (wb.redis_errors.AuthenticationError('private-secret'),'authentication'),
      (wb.redis_errors.NoPermissionError('private-secret'),'ACL'),
      (wb.redis_errors.TimeoutError('private-secret'),'timed out'),
      (TimeoutError('private-secret'),'timed out'),
      (wb.redis_errors.ConnectionError('private-secret'),'host.docker.internal'),
      (wb.redis_errors.ResponseError('private-secret'),'DB number'),
      (None,'PONG')]:
   with self.subTest(expected=expected):
    self.redis.reset_mock()
    self.redis.ping.side_effect=failure
    self.redis.ping.return_value=False
    r=await self.client.post('/api/profiles',headers={'Accept-Language':'en'},
        json={'name':'Private','url':'redis://localhost:6379/0','password':'private-secret'})
    self.assertEqual(r.status_code,422)
    self.assertIn(expected,r.json()['detail'])
    self.assertNotIn('private-secret',r.text)
    self.assertEqual(len(wb.objects('profile')),1)
    self.redis.ping.assert_awaited_once()
    self.redis.aclose.assert_awaited_once()

 async def test_failed_edit_preserves_profile_and_subscriber(self):
  before=wb.get('profile','reusable')
  observer=AsyncMock()
  wb.subscriber_tasks['reusable']=observer
  self.redis.ping.side_effect=wb.redis_errors.AuthenticationError('sensitive')
  r=await self.client.put('/api/profiles/reusable',json={**self.profile,'password':'sensitive','name':'Edited'})
  self.assertEqual(r.status_code,422)
  self.assertIn('인증',r.json()['detail'])
  self.assertNotIn('sensitive',r.text)
  self.assertEqual(self.client_factory.call_args.args[0]['password'],'sensitive')
  self.assertEqual(wb.get('profile','reusable'),before)
  self.assertIs(wb.subscriber_tasks['reusable'],observer)
  observer.cancel.assert_not_called()
  self.redis.aclose.assert_awaited_once()

 async def test_database_change_tests_saved_password_without_revealing_it(self):
  r=await self.client.put('/api/profiles/reusable',json={**self.profile,'url':'redis://old.test:6379/2','password':None})
  self.assertEqual(r.status_code,200)
  self.redis.ping.assert_awaited_once()
  self.assertEqual(self.client_factory.call_args.args[0]['password'],'test-only-secret')
  self.assertEqual(wb.secret_profile('reusable')['password'],'test-only-secret')
  self.assertNotIn('test-only-secret',r.text)

 async def test_saved_credential_cannot_be_forwarded_to_another_endpoint_by_ping(self):
  for url in ['redis://new.test:6379/0','redis://old.test:6380/0','rediss://old.test:6379/0']:
   r=await self.client.put('/api/profiles/reusable',json={**self.profile,'url':url})
   self.assertEqual(r.status_code,422)
  self.client_factory.assert_not_called()

 async def test_enterprise_seed_and_connection_test(self):
  body=dict(name='Enterprise',url='rediss://enterprise.test:12000/0',product='enterprise',
            username='operator',password='secret',connection_mode='proxy')
  r=await self.client.post('/api/profiles/test',json=body)
  self.assertEqual(r.json(),{'ok':True})
  self.assertEqual(len(wb.objects('profile')),1)
  self.redis.ping.assert_awaited_once()
  self.redis.reset_mock()
  r=await self.client.post('/api/profiles',json=body)
  self.assertEqual(r.status_code,200,r.text)
  self.assertEqual(self.client_factory.call_args.args[0]['url'],body['url'])
  self.assertEqual(self.client_factory.call_args.args[0]['username'],'operator')
  self.redis.ping.assert_awaited_once()
  self.redis.aclose.assert_awaited_once()

 async def test_concurrent_edit_during_ping_is_preserved(self):
  async def change():
   wb.save_profile({**wb.secret_profile('reusable'),'name':'More recent edit'})
   return True
  self.redis.ping.side_effect=change
  r=await self.client.put('/api/profiles/reusable',json=self.profile)
  self.assertEqual(r.status_code,409)
  self.assertEqual(wb.public_profile('reusable')['name'],'More recent edit')

 async def test_mongodb_uses_no_redis_ping(self):
  r=await self.client.post('/api/profiles',json={'name':'Mongo','url':'mongodb://mongo.test:27017','product':'mongodb'})
  self.assertEqual(r.status_code,200,r.text)
  self.client_factory.assert_not_called()

 async def test_bad_ports_never_fall_back_to_default_redis(self):
  for port in ('0','65536','invalid'):
   r=await self.client.post('/api/profiles',json={'name':'Bad port','url':f'redis://new.test:{port}/0'})
   self.assertEqual(r.status_code,422)
   self.assertIn('65535',r.text)
  self.client_factory.assert_not_called()

 async def test_cluster_ping_only_checks_configured_seed(self):
  body=dict(name='Cluster',url='redis://cluster.test:7000/0',connection_mode='cluster')
  with patch.object(wb,'node_clients') as nodes:
   r=await self.client.post('/api/profiles',json=body)
  self.assertEqual(r.status_code,200,r.text)
  self.assertTrue(r.json()['cluster'])
  self.redis.ping.assert_awaited_once()
  nodes.assert_not_called()
