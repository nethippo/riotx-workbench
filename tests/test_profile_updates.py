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
  self.redis.cluster.side_effect=wb.redis_errors.ResponseError("This instance has cluster support disabled")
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
  self.assertEqual(r.json(),{'ok':True,'verification':{'mode':'proxy'}})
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

 def cluster_seed(self, **overrides):
  self.redis.cluster.side_effect=None
  self.redis.cluster.return_value={'cluster_state':'ok','cluster_slots_assigned':'16384',**overrides}
  return dict(name='Cluster',url='redis://cluster.test:7000/0',connection_mode='cluster')

 async def test_cluster_test_and_save_check_all_primaries_for_both_products(self):
  for product in ('redis','enterprise'):
   body=self.cluster_seed() | {'product':product}
   for path in ('/api/profiles/test','/api/profiles'):
    with self.subTest(product=product,path=path):
     count=len(wb.objects('profile'))
     clients=[(str(i),AsyncMock()) for i in range(3)]
     for _,node in clients:node.ping.return_value=True
     with patch.object(wb,'node_clients',return_value=clients) as nodes:
      r=await self.client.post(path,json=body)
     self.assertEqual(r.status_code,200,r.text)
     self.assertEqual(r.json()['verification'],{'mode':'cluster','primaries':3,'slots':16384})
     self.assertTrue(nodes.call_args.args[0]['cluster'])
     self.redis.cluster.assert_awaited_with('INFO')
     for _,node in clients:
      node.ping.assert_awaited_once()
      node.aclose.assert_awaited_once()
     if path.endswith('/test'):
      self.assertEqual(len(wb.objects('profile')),count)
     else:
      self.assertTrue(r.json()['cluster'])
      self.assertNotIn('verification',wb.secret_profile(r.json()['id']))

 async def test_no_cluster_db_other_than_zero(self):
  for product in ('redis','enterprise'):
   r=await self.client.post('/api/profiles/test',json={**self.cluster_seed(),'url':'redis://host/1','product':product})
   self.assertEqual(r.status_code,422)
   self.assertIn('DB 0',r.text)
  self.client_factory.assert_not_called()

 async def test_node_failure_does_not_update_profile_or_reveal_addresses(self):
  before=wb.get('profile','reusable')
  body=self.cluster_seed()
  a,b=AsyncMock(),AsyncMock()
  a.ping.return_value=True
  b.ping.side_effect=wb.redis_errors.ConnectionError('private endpoint')
  with patch.object(wb,'node_clients',return_value=[('a',a),('b',b)]):
   r=await self.client.put('/api/profiles/reusable',json={**body,'password':'private'})
  self.assertEqual(r.status_code,422)
  self.assertIn('1/2',r.text)
  self.assertNotIn('private',r.text)
  self.assertEqual(wb.get('profile','reusable'),before)
  for c in (self.redis,a,b):c.aclose.assert_awaited_once()

 async def test_unhealthy_cluster_and_slot_gaps_fail_before_node_connections(self):
  for info in ({'cluster_state':'fail'},{'cluster_slots_assigned':'16000'}):
   with patch.object(wb,'node_clients') as nodes:
    r=await self.client.post('/api/profiles',json=self.cluster_seed(**info))
   self.assertEqual(r.status_code,422)
   nodes.assert_not_called()
  self.assertEqual(len(wb.objects('profile')),1)

 async def test_failed_topology_discovery_rejects_save(self):
  with patch.object(wb,'node_clients',side_effect=wb.redis_errors.RedisClusterException('sensitive')):
   r=await self.client.post('/api/profiles',json=self.cluster_seed())
  self.assertEqual(r.status_code,422)
  self.assertIn('CLUSTER SLOTS',r.text)
  self.assertNotIn('sensitive',r.text)

 async def test_product_specific_routing_mismatch(self):
  for product,hint in [('redis','Select Cluster'),('enterprise','OSS Cluster compatible')]:
   body=self.cluster_seed() | {'connection_mode':'proxy','product':product}
   with patch.object(wb,'node_clients') as nodes:
    r=await self.client.post('/api/profiles/test',json=body,headers={'Accept-Language':'en'})
   self.assertEqual(r.status_code,422)
   self.assertIn(hint,r.text)
   nodes.assert_not_called()

 async def test_cluster_acl_denied_is_not_a_successful_cluster_test(self):
  body=self.cluster_seed()
  self.redis.cluster.side_effect=wb.redis_errors.NoPermissionError('sensitive')
  self.redis.info.side_effect=wb.redis_errors.NoPermissionError('sensitive')
  r=await self.client.post('/api/profiles/test',json=body)
  self.assertEqual(r.status_code,422)
  self.assertIn('ACL',r.text)
  self.assertNotIn('sensitive',r.text)
  r=await self.client.post('/api/profiles/test',json={**body,'connection_mode':'proxy'})
  self.assertTrue(r.json()['verification']['ping_only'])
  self.redis.info.side_effect=None
  self.redis.info.return_value={'cluster_enabled':1}
  r=await self.client.post('/api/profiles',json={**body,'connection_mode':'proxy'})
  self.assertEqual(r.status_code,422)

 async def test_legacy_modes_are_resolved_by_stored_flag(self):
  for flag in (True,False):
   expected='cluster' if flag else 'proxy'
   p=wb.Profile(name='old',url='redis://old.test:6379',cluster=flag)
   self.assertEqual(p.connection_mode,expected)
   old=wb.save_profile({**p.model_dump(),'connection_mode':'legacy'})
   self.assertEqual(old['connection_mode'],expected)
   self.assertEqual(wb.secret_profile(old['id'])['connection_mode'],'legacy')
