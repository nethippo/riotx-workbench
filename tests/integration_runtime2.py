"""Run only inside the disposable riotx-features compose network."""
import json,time,urllib.request,urllib.error
from pathlib import Path
import redis
BASE='http://127.0.0.1:8088/api'
checks=[]
def api(path,body=None,expected=200):
 req=urllib.request.Request(BASE+path,data=json.dumps(body).encode()if body is not None else None,headers={'Content-Type':'application/json'})
 try:
  with urllib.request.urlopen(req,timeout=20)as r:code,data=r.status,json.load(r)
 except urllib.error.HTTPError as e:code,data=e.code,json.load(e)
 assert code==expected,(path,code,data)
 return data
def wait(fn,seconds=40):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  v=fn()
  if v:return v
  time.sleep(.2)
 raise AssertionError('Timed out')
def check(name):checks.append(name);print('PASS',name,flush=True)
def run(job,terminal=True):
 r=api('/jobs/'+job['id']+'/runs',{})
 if terminal:
  r=wait(lambda:next((x for x in api('/state')['runs']if x['id']==r['id']and x['status']not in {'QUEUED','RUNNING','STARTING','CANCELLING'}),None),90)
  assert r['status']=='SUCCEEDED',(r,api('/runs/'+r['id']+'/logs')[-12:])
 return r
def job(**kw):return api('/jobs',dict(name='Runtime2 validation',workspace='Runtime2 validation',**kw))
s=api('/state');assert s['demo_enabled'];source=next(p for p in s['profiles']if p['url']=='redis://source:6379/0');target=next(p for p in s['profiles']if p['url']=='redis://target:6379/0')
S=redis.Redis(host='source');T=redis.Redis(host='target');F=redis.Redis(host='source4')
# Fresh names, never flush any database.
prefix='runtime2:'+str(int(time.time()))+':'
S.set(prefix+'str',b'\x00\xff'+('한글'.encode())*90000);S.hset(prefix+'hash',mapping={str(i):str(i)for i in range(1100)});S.rpush(prefix+'list',*range(1100));S.sadd(prefix+'set',*range(1100));S.zadd(prefix+'zset',{str(i):i/10 for i in range(1100)});S.xadd(prefix+'stream',{'v':'one'},id='1000-0');S.xadd(prefix+'stream',{'v':'two'},id='1001-0');S.set(prefix+'ttl','expires',ex=120)
j=job(kind='replicate',engine='sync',source_id=source['id'],target_id=target['id'],options={'mode':'SCAN','key-pattern':prefix+'*','source-resp':'RESP2','target-resp':'RESP2','chunk':100,'verify':'FULL'})
r=run(j)
def value(c,k):
 typ=c.type(k)
 return {b'string':c.get,b'hash':c.hgetall,b'list':lambda k:c.lrange(k,0,-1),b'set':c.smembers,b'zset':lambda k:c.zrange(k,0,-1,withscores=True),b'stream':lambda k:c.xrange(k)}[typ](k)
for k in S.scan_iter(prefix+'*'):
 assert S.type(k)==T.type(k),(k,'type');assert value(S,k)==value(T,k),(k,'value')
 if S.pttl(k)>0:assert abs(S.pttl(k)-T.pttl(k))<2500,(k,'ttl')
assert r['metrics_port']is None;assert r['snapshot']['_execution']['command']=='sync'
check('sync SCAN: typed values, 540KiB string, chunked collections, Stream IDs, TTL and immutable engine snapshot')
# Ensure data verify is permitted but all source deletion names remain blocked.
for key in ['delete-source','source-tls-verify']:
 api('/jobs',dict(j,options={key:True if key=='delete-source'else'NONE'}),expected=422)
check('sync source deletion and TLS verification bypass blocked')
fp=api('/profiles',dict(name='Isolated Redis4',url='redis://source4:6379/0',observe=True));F.set(prefix+'old','redis4');F.hset(prefix+'oldhash',mapping={'a':'b'});j4=job(kind='replicate',engine='sync',source_id=fp['id'],target_id=target['id'],options={'mode':'SCAN','key-pattern':prefix+'old*','verify':'FULL','source-resp':'RESP2','target-resp':'RESP2'});run(j4);assert T.get(prefix+'old')==b'redis4';assert T.hgetall(prefix+'oldhash')=={b'a':b'b'}
check('Redis4 source to Redis8 target with RESP2')
# Reactive LIVE: a complete seed scan must precede mutation assertions.
live=job(kind='replicate',engine='sync',source_id=source['id'],target_id=target['id'],options={'mode':'LIVE','key-pattern':prefix+'live:*','verify':'NONE','stream-poll':'100ms','stream-reconcile':'1s','source-resp':'RESP2','target-resp':'RESP2'})
S.set(prefix+'live:seed','barrier');lr=run(live,False);wait(lambda:T.get(prefix+'live:seed')==b'barrier')
S.set(prefix+'live:change','old');wait(lambda:T.get(prefix+'live:change')==b'old');S.delete(prefix+'live:change');S.hset(prefix+'live:change',mapping={'new':'type'});wait(lambda:T.type(prefix+'live:change')==b'hash'and T.hget(prefix+'live:change','new')==b'type')
S.set(prefix+'live:expires','x',px=1500);wait(lambda:T.exists(prefix+'live:expires'));wait(lambda:not S.exists(prefix+'live:expires')and not T.exists(prefix+'live:expires'))
stream=prefix+'live:stream';S.xadd(stream,{'v':'one'},id='2000-0');S.xadd(stream,{'v':'two'},id='2001-0');wait(lambda:T.xlen(stream)==2);S.xdel(stream,'2000-0');wait(lambda:T.xrange(stream)==S.xrange(stream));S.xadd(stream,{'v':'three'},id='2002-0');S.xtrim(stream,maxlen=1,approximate=False);wait(lambda:T.xrange(stream)==S.xrange(stream));S.delete(stream);wait(lambda:not T.exists(stream));S.xadd(stream,{'v':'new'},id='3000-0');wait(lambda:T.xrange(stream)==S.xrange(stream))
api('/runs/'+lr['id']+'/cancel',{});wait(lambda:next(x for x in api('/state')['runs']if x['id']==lr['id'])['status']=='CANCELLED')
check('sync LIVE: scan barrier, type change, TTL expiry, Stream XDEL/XTRIM/delete/recreate and cancellation')
for kind in ['databricks-import','snowflake-import']:
 c=job(kind=kind,target_id=target['id'],connector={'generated':True,'tables':['demo.public.orders'],'keys':{'demo.public.orders':['id']},'columns':['id','status','amount'],'count':12})
 cr=run(c);streams=list(T.scan_iter('wb:cdc:'+c['id']+':data:*'));assert streams,(kind,'no output')
 assert all(T.type(k)==b'stream'for k in streams);assert sum(T.xlen(k)for k in streams)==12
 state=api('/runs/'+cr['id']+'/connector-state');assert state['validation']=='generated-only';assert state['source']=='redis-read';assert 'offset' in state['checkpoint_metadata'][0]['key']
 check(kind+' generated mode: 12 Redis Stream records and scoped checkpoint metadata (external account unverified)')
# Target subscriber and source bridge subscription must both be ready.
sub=T.pubsub();sub.psubscribe('mirror:'+prefix+'channel:*');wait(lambda:sub.get_message(timeout=.1))
pub=job(kind='pubsub',source_id=source['id'],target_id=target['id'],options={'channel-pattern':prefix+'channel:*','channel-proc':"'mirror:' + channel",'message-limit':3,'idle-timeout':'10s','queue':100})
pr=run(pub,False);wait(lambda:S.pubsub_numpat()>1)
# Pub/Sub subscription timing is confirmed by PUBLISH's returned recipient count.
wait(lambda:S.publish(prefix+'channel:one','first')>0);msgs=[]
for i in [2,3]:S.publish(prefix+'channel:one','private-message-'+str(i))
while len(msgs)<3:
 m=wait(lambda:sub.get_message(ignore_subscribe_messages=True,timeout=.1));msgs.append(m)
assert msgs[-1]['data']==b'private-message-3';wait(lambda:next(x for x in api('/state')['runs']if x['id']==pr['id'])['status']=='SUCCEEDED')
logs=api('/runs/'+pr['id']+'/logs');assert 'private-message'not in json.dumps(logs);assert 'mirror:'+prefix not in json.dumps(logs)
sub.close();check('Pub/Sub pattern and channel transform, 3-message limit, target delivery and masked logs')
Path('/evidence/runtime2-results.json').write_text(json.dumps({'passed':len(checks),'checks':checks,'external_cdc':'not-verified'},ensure_ascii=False,indent=2));print('DONE',len(checks),flush=True)
