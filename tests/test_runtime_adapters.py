"""Versioned engine contracts protect old jobs and scoped CDC restarts."""
import unittest
from copy import deepcopy
from backend import runtime_adapters as a
from backend.inheritance import effective_job
class AdapterTests(unittest.TestCase):
 def job(self):return dict(id='fixed',kind='databricks-import',source_id='s',target_id='t',connector=dict(generated=True,tables=['demo.public.orders'],keys={'demo.public.orders':['id']},columns=['id','status','amount'],count=10))
 def test_usage_not_exit_status(self):
  self.assertFalse(a.help_supported('sync','Usage: riotx [OPTIONS] COMMAND',0))
  self.assertTrue(a.help_supported('sync','Usage: riotx sync [OPTIONS]',0))
  self.assertTrue(a.help_supported('compare','Usage: riotx diff [OPTIONS]',0))
  self.assertFalse(a.help_supported('sync','Usage: riotx sync [OPTIONS]',1))
 def test_existing_engine_inference(self):
  self.assertEqual(a.engine({'kind':'replicate'}),'legacy')
  self.assertEqual(a.engine({'kind':'replicate','duplicate_policy':'observe'}),'managed')
  self.assertEqual(a.cli({'kind':'replicate','engine':'sync'}),'sync')
 def test_scopes_stable_and_isolated(self):
  j=self.job();x=a.cdc_arguments(j,{})
  self.assertEqual(x,a.cdc_arguments(deepcopy(j),{}));self.assertEqual(x[1],{})
  self.assertIn('--threads=1',x[0]);self.assertEqual(x[0][x[0].index('--gen')+1:x[0].index('--gen')+4],['id','status','amount'])
  j['id']='other';self.assertNotEqual(a.cdc_arguments(j,{})[2],x[2])
 def test_pool_keys_and_source_changes_guarded(self):
  for change in [dict(pool=2),dict(keys={}),dict(tables=['demo.public.orders','demo.public.orders']),dict(snapshot='RESET'),dict(offset_clear=True)]:
   j=self.job();j['connector'].update(change)
   with self.subTest(change=change),self.assertRaises(ValueError):a.validate_job(j)
 def test_secrets_environment_only(self):
  j=self.job();j['connector']['generated']=False
  args,env,_=a.cdc_arguments(j,dict(product='databricks',url='jdbc:databricks://example.test:443/default',password='test-only-secret',connector={'http_path':'/sql/1.0/warehouses/abc'}))
  self.assertNotIn('test-only-secret',' '.join(args));self.assertEqual(env['WB_DATABRICKS_PAT'],'test-only-secret')
 def test_no_fake_counters_or_verification(self):
  p=a.progress_initial({'kind':'replicate','engine':'sync'})
  p=a.observe_line(p,'Process ended: COMPLETED / exit 0.')
  self.assertIsNone(p['copied']);self.assertEqual(p['verification'],'NOT_RUN')
  self.assertEqual(a.observe_line(p,'copied: 45')['copied'],45)
 def test_native_summary_does_not_turn_zero_gaps_into_a_warning(self):
  p=a.progress_initial({'kind':'replicate','engine':'sync'})
  line='INFO Pipeline - Sync completed (completed): 7 keys synced, 0 deleted, 0 skipped, 0 errors, 0 notifications rejected, 0 gaps, 2 stream entries written'
  p=a.observe_line(p,line)
  self.assertEqual(p['coverage'],'best-effort');self.assertEqual(p['copied'],7)
  p=a.observe_line(p,'INFO SyncOperator - Comparison completed: 7 compared, 7 matching, 0 mismatched')
  self.assertEqual(p['verification'],'MATCH');self.assertEqual(p['compared'],7)
  p=a.observe_line(p,line.replace('0 gaps','2 gaps'));self.assertEqual(p['coverage'],'gap-observed')
 def test_pubsub_payload_masking(self):
  self.assertNotIn('secret-payload',a.mask_pubsub('secret-payload',True))
  with self.assertRaises(ValueError):a.validate_job({'kind':'pubsub','options':{}})
 def test_sync_resource_and_policy_validation(self):
  for opts in [{'chunk':0},{'verify':'BAD'},{'ttl-proc':'0','no-ttl':True},{'mode':'LIVE','ignore-existing':True}]:
   with self.subTest(opts=opts),self.assertRaises(ValueError):a.validate_job(dict(kind='replicate',engine='sync',options=opts))
 def test_sync_comparison_maps_scope_and_verify(self):
  p=dict(id='p',kind='replicate',engine='sync',workspace='w',name='p',revision=2,source_id='s',target_id='t',options={'include':['x:*'],'exclude':['x:private:*'],'verify':'FULL','ttl-tolerance':'2s','batch':123})
  c=dict(id='c',kind='compare',parent_job_id='p')
  r=effective_job(c,[p],['--key-include','--key-exclude','--quick','--ttl-tolerance','--batch'])
  self.assertEqual(r['options']['key-include'],['x:*']);self.assertFalse(r['options']['quick'])
  self.assertEqual(r['options']['ttl-tolerance'],'2000ms');self.assertNotIn('batch',r['options'])
  p['options']['key-proc']="'changed:' + key"
  self.assertIn('inheritance_error',effective_job(c,[p],[]))
if __name__=='__main__':unittest.main()
