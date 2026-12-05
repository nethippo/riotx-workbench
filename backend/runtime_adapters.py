"""Versioned CLI contracts: no Redis I/O, credential persistence or shell execution."""
import hashlib
import re
from copy import deepcopy
from urllib.parse import urlparse

CLOUD = {'databricks', 'snowflake'}
CDC = {'databricks-import', 'snowflake-import'}
REDIS = {'redis', 'enterprise'}
ENGINES = {'legacy', 'sync', 'managed'}


def engine(job):
    if job.get('kind') != 'replicate':
        return job.get('kind')
    return job.get('engine') or ('managed' if job.get('duplicate_policy', 'off') != 'off' else 'legacy')


def cli(job):
    return 'sync' if engine(job) == 'sync' else 'diff' if job['kind'] == 'compare' else job['kind']


def help_supported(kind, text, code):
    canonical = '(?:diff|compare)' if kind == 'compare' else re.escape(kind)
    return code == 0 and bool(re.search(r'Usage:\s+riotx\s+' + canonical + r'(?:\s|\[)', text))


def validate_profile(product, url, fields):
    if product not in CLOUD:
        return
    if not re.fullmatch(r'jdbc:' + product + r'://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?(?:/[a-zA-Z0-9_./-]*)?', url):
        raise ValueError('Use a JDBC URL without credentials or query properties')
    if set(fields) - {'http_path', 'warehouse', 'role'}:
        raise ValueError('Unsupported connector profile field')
    if product == 'databricks' and not re.fullmatch(r'/sql/1\.0/warehouses/[a-zA-Z0-9-]+', fields.get('http_path', '')):
        raise ValueError('A Databricks SQL warehouse HTTP path is required')
    for key in ['warehouse', 'role']:
        if fields.get(key) and not re.fullmatch(r'[a-zA-Z0-9_.$-]+', fields[key]):
            raise ValueError('Invalid warehouse or role')


def validate_job(job):
    kind = job['kind']; opts = job.get('options', {}); selected = engine(job)
    if kind == 'sync':
        raise ValueError('Select sync as a replication engine')
    if kind == 'replicate':
        if selected not in ENGINES:
            raise ValueError('Unknown replication engine')
        managed = job.get('duplicate_policy', 'off') != 'off'
        if (selected == 'managed') != managed:
            raise ValueError('Replication engine and duplicate policy are incompatible')
        if selected == 'sync':
            if job.get('arguments') or job.get('redis_command'):
                raise ValueError('Sync does not accept import arguments')
            if str(opts.get('verify', 'QUICK')).upper() not in {'QUICK', 'FULL', 'NONE'}:
                raise ValueError('Invalid data verification mode')
            for key in ['chunk', 'readers', 'writers', 'in-flight', 'pending-keys', 'max-streams', 'scan-count', 'batch', 'limit']:
                if key in opts and (type(opts[key]) is not int or not 1 <= opts[key] <= 1000000):
                    raise ValueError('Sync resource limits must be positive bounded integers')
            if opts.get('ttl-proc') and opts.get('no-ttl'):
                raise ValueError('TTL transform and no-ttl are incompatible')
            if opts.get('ignore-existing') and str(opts.get('mode','SCAN')).upper() != 'SCAN':
                raise ValueError('Skip existing keys is restricted to SCAN')
    if kind == 'pubsub':
        if not opts.get('channel') and not opts.get('channel-pattern'):
            raise ValueError('Choose a channel or channel pattern')
        if job.get('arguments') or job.get('redis_command') or job.get('duplicate_policy','off') != 'off':
            raise ValueError('Pub/Sub does not support import or duplicate policies')
        for key in ['channel', 'channel-pattern']:
            val=opts.get(key, [])
            if isinstance(val, str): val=[val]
            if not isinstance(val,list) or len(val)>100 or any(not isinstance(v,str) or not 1<=len(v)<=200 or '\x00' in v for v in val):
                raise ValueError('Invalid channel scope')
        for key in ['queue','message-limit']:
            if key in opts and (type(opts[key]) is not int or not 1<=opts[key]<=1000000):
                raise ValueError('Invalid Pub/Sub resource limit')
    if kind in CDC:
        c=job.get('connector',{}); tables=c.get('tables',[])
        if job.get('arguments') or job.get('redis_command') or job.get('duplicate_policy','off')!='off':
            raise ValueError('CDC uses the connector form and Redis Streams output')
        if not isinstance(tables,list) or not 1<=len(tables)<=32 or len(set(tables))!=len(tables) or any(not isinstance(v,str) or not re.fullmatch(r'[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*){0,2}',v) for v in tables):
            raise ValueError('Choose unique qualified table names')
        if any(len(t.split('.'))!=3 for t in tables):
            raise ValueError('Use catalog.schema.table or database.schema.table names')
        allowed={'generated','tables','columns','keys','projection','snapshot','snapshot_chunk_size','pool','stream_limit','poll','allow_source_objects','count'}
        if set(c)-allowed:
            raise ValueError('Unsupported CDC setting')
        if type(c.get('generated',False))is not bool:
            raise ValueError('Invalid generator mode')
        if c.get('snapshot','INITIAL') not in {'INITIAL','NEVER'}:
            raise ValueError('Invalid snapshot mode')
        for name,low,high,default in [('pool',len(tables)+2,64,max(10,len(tables)+2)),('stream_limit',1,10000000,10000),('snapshot_chunk_size',1,100000,1000),('count',1,10000,100)]:
            value=c.get(name,default)
            if type(value)is not int or not low<=value<=high:
                raise ValueError('Invalid CDC resource limit: '+name)
        if not re.fullmatch(r'\d+(?:ms|s|m)',c.get('poll','5s')):
            raise ValueError('Invalid CDC poll duration')
        for name in ['columns']:
            value=c.get(name,['id','status','amount'])
            if not isinstance(value,list) or not 1<=len(value)<=100 or any(not isinstance(v,str) or not re.fullmatch(r'[a-zA-Z_]\w*',v)for v in value):
                raise ValueError('Invalid generator columns')
        for name in ['keys','projection']:
            value=c.get(name,{})
            if not isinstance(value,dict) or set(value)-set(tables):
                raise ValueError('Column mappings must refer to configured tables')
            for columns in value.values():
                if not isinstance(columns,list)or not columns or any(not isinstance(v,str)or not re.fullmatch(r'[a-zA-Z_]\w*',v)for v in columns):
                    raise ValueError('Invalid table column mapping')
        if kind=='databricks-import' and any(not c.get('keys',{}).get(t)for t in tables):
            raise ValueError('Databricks tables need stable key columns')
        if opts:
            raise ValueError('CDC options must be configured in the connector form')
        if kind=='snowflake-import' and not c.get('generated') and c.get('allow_source_objects') is not True:
            raise ValueError('Snowflake source Stream object management needs explicit consent')


def cdc_identity(job):
    c=job.get('connector',{})
    return [job['kind'],job.get('source_id'),job.get('target_id'),c.get('generated',False),c.get('tables'),c.get('keys'),c.get('projection'),c.get('columns')]


def cdc_arguments(job, profile):
    validate_job(job)
    c=job['connector']; scope='wb:cdc:'+job.get('id','preview')+':'
    args=['--threads=1', '--snapshot='+c.get('snapshot','INITIAL'), '--poll='+c.get('poll','5s'),
          '--stream-prefix='+scope+'data:', '--offset-key='+scope+'offsets', '--offset-prefix='+scope+'checkpoint:',
          '--source-name=wb-'+job.get('id','preview'), '--stream-limit='+str(c.get('stream_limit',10000))]
    env={}
    if c.get('generated'):
        args+=['--gen',*c.get('columns',['id','status','amount']), '--count='+str(c.get('count',100))]
    else:
        expected=job['kind'].removesuffix('-import')
        if profile.get('product') != expected or not profile.get('password'):
            raise ValueError('Choose a connector profile with stored credentials')
        validate_profile(expected,profile['url'],profile.get('connector',{}))
        args+=['--jdbc-url='+profile['url']+(';transportMode=http;ssl=1'if expected=='databricks'else''), '--jdbc-pool='+str(c.get('pool',max(10,len(c['tables'])+2)))]
        if expected=='databricks':
            args+=['--http-path='+profile['connector']['http_path'],'--token-env=WB_DATABRICKS_PAT', '--snapshot-chunk-size='+str(c.get('snapshot_chunk_size',1000))]
            env['WB_DATABRICKS_PAT']=profile['password']
        else:
            env.update(RIOT_JDBC_USER=profile.get('username',''),RIOT_JDBC_PASS=profile['password'])
            for name in ['warehouse','role']:
                if profile.get('connector',{}).get(name):args+=['--'+name+'='+profile['connector'][name]]
    # Variadic --table-keys consumes following positionals: place TABLE first.
    args+=c['tables']
    for name,flag in [('keys','table-keys'),('projection','table-columns')]:
        for table,columns in c.get(name,{}).items():args+=['--'+flag+'='+table+':'+','.join(columns)]
    return args,env,scope


def normalize_options(job):
    opts=deepcopy(job.get('options',{}))
    if engine(job)=='sync':
        if 'ttl-tolerance' in opts:
            value=str(opts['ttl-tolerance'])
            m=re.fullmatch(r'(\d+)(ms|s|m)?',value)
            if not m:raise ValueError('Use ms, s or m for TTL tolerance')
            opts['ttl-tolerance']=str(int(m[1])*{'ms':1,'s':1000,'m':60000,None:1}[m[2]])+'ms'
    return opts


def progress_initial(job):
    cmd=cli(job)
    return {'source':'log-observation' if cmd in {'sync','pubsub'} else 'native-prometheus',
            'phase':'starting','verification':'NOT_RUN','copied':None,'forwarded':None,
            'observed_lines':0,'last_event':None,'coverage':'best-effort'if cmd in {'sync','pubsub'}else'unknown',
            'connector_validation':'generated-only'if job.get('connector',{}).get('generated')else'not-verified'if job['kind']in CDC else None}


def observe_line(progress, line):
    """Parse explicit native summaries; never infer from key totals or exit zero."""
    p=dict(progress);p['observed_lines']+=1;p['last_event']=line[:300]
    lower=line.lower()
    if re.search(r'(?:starting|started|begin).*snapshot',lower):p['phase']='snapshot-observed'
    if re.search(r'(?:starting|started|polling).*(?:tail|cdf|cdc)',lower):p['phase']='cdc-observed'
    if 'starting sync' in lower:p['phase']='sync-observed'
    if 'sync completed' in lower:p['phase']='completed-observed'
    summary=re.search(r'(\d+) keys synced, (\d+) deleted, (\d+) skipped, (\d+) errors, (\d+) notifications rejected, (\d+) gaps',lower)
    if summary:
        p.update(zip(['copied','deleted','skipped','errors','notifications_rejected','gaps'],map(int,summary.groups())))
        p['source']='native-summary'
        if p['notifications_rejected'] or p['gaps']:p['coverage']='gap-observed'
    elif re.search(r'notification.*(?:lost|overflow)|connection.*(?:lost|reconnect)',lower):p['coverage']='gap-possible'
    if 'with errors' in lower:p['errors_observed']=True
    compared=re.search(r'comparison completed: (\d+) compared, (\d+) matching, (\d+) mismatched',lower)
    if compared:
        total,matching,mismatch=map(int,compared.groups())
        p.update(compared=total,matching=matching,mismatched=mismatch,
                 verification='MISMATCH' if mismatch else 'MATCH' if total else 'EMPTY_SCOPE',source='native-summary')
    if re.search(r'(?:comparison|verification).*(?:skip|disabled)',lower):p['verification']='SKIPPED'
    m=re.search(r'\b(?:copied|forwarded)\s*[:=]\s*(\d+)\b',line,re.I)
    if m:p['forwarded'if 'forwarded'in m[0].lower()else'copied']=int(m[1]);p['source']='native-summary'
    return p


def mask_pubsub(line, masked):
    return 'Pub/Sub event '+hashlib.sha256(line.encode()).hexdigest()[:12] if masked else line
