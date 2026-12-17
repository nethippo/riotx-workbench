import React,{useState,useRef,useLayoutEffect} from 'react';
import {t,message} from './i18n.js';
import {redisProfile} from './Runtime2.jsx';
import {jsonDefaults,isJSON,jsonScope,suggestedMapping,scopeLabel,sampleKey} from './jsonMapping.js';
import './import.css';

export const groups={
  'file-import':['csv','json','jsonl'], 'db-import':['jdbc','sqlite'],
  'redis-import':['rdb','redis'], 'stream-import':['stream_file','redis_stream']
};
const modes={csv:'CSV',json:'JSON',jsonl:'JSON Lines',jdbc:'Database server',sqlite:'SQLite file',
  rdb:'Redis snapshot (.rdb)',redis:'Redis server',stream_file:'Stream file',redis_stream:'Redis Stream'};
const recordModes=['csv','json','jsonl','jdbc','sqlite'];
export const hasInput=j=>j?.kind==='file-import'||['sqlite','rdb','stream_file'].includes(j?.source_mode);
export const autoAllowed=j=>!(j.source_mode==='rdb'&&j.import_config.replace||j.source_mode==='stream_file'&&!j.import_config.preserve);
export const isDb=p=>['postgresql','mysql'].includes(p.product);
const defaults={...jsonDefaults,delimiter:',',encoding:'utf-8-sig',header:true,names:[],skip:0,columns:[],keys:[],prefix:'record:',
  table:'',namespace:'',command:'hset',value:'',stream:'',stream_format:'jsonl',offset:'0-0',pattern:'*',
  database:0,datatype:'',preserve:true,replace:false,rate:0,batch:50,fetch:500,timeout:120};
const split=v=>v.split(',').map(x=>x.trim()).filter(Boolean);
const port=kind=>kind==='mysql'?'3306':'5432';
const jdbcProfile=product=>({product,url:'jdbc:'+product+'://:'+port(product)+'/',name:'',username:'',password:'',connector:{tls:true}});
export function DatabaseFields({p,set,api,act,id,busy}){
  const [verified,verify]=useState('');
  const values=/^jdbc:\w+:\/\/([^:/]*):?(\d*)\/(.*)$/.exec(p.url||'');
  const parts=[values?.[1]||'',values?.[2]??port(p.product),values?.[3]||''];
  const update=(i,val)=>{parts[i]=val;set('url','jdbc:'+p.product+'://'+parts[0]+':'+parts[1]+'/'+parts[2])};
  const connector=(key,val)=>set('connector',{...p.connector,[key]:val});
  const tls=p.connector?.tls!==false;
  return <section className="import-block">
    <div className="form-grid">
      {['Host','Port','Database'].map((label,i)=><label key={label}>{t(label)}
        <input required type={i===1?'number':'text'} min={1} max={65535} value={parts[i]} onChange={e=>update(i,e.target.value)}/></label>)}
      <label>{t(tls?'CA certificate alias':'Server RSA key alias')}
        <input disabled={!tls&&p.product!=='mysql'} value={p.connector?.ca||''} placeholder={t('Optional')} onChange={e=>connector('ca',e.target.value)}/></label>
    </div>
    <label className="checkbox"><input type="checkbox" checked={tls} onChange={e=>set('connector',{tls:e.target.checked})}/>{t('Verify server certificate and hostname')}</label>
    <p className="micro">{t('Use an address reachable from the container. Localhost points to Workbench.')}</p>
    {!tls&&<p className="warning-note">{t('TLS disabled. Use only on an isolated test network.')}</p>}
    <button type="button" className="quiet" disabled={busy} onClick={()=>act(async()=>{
      await api('/profiles/test'+(id?'?ident='+id:''),p,'POST');verify(JSON.stringify(p))
    })}>{t('Test connection')}</button> {verified===JSON.stringify(p)&&<small>{t('Connection verified')}</small>}
  </section>
}

function NewDatabase({api,act,busy,done}){
  const [p,P]=useState(()=>jdbcProfile('postgresql'));
  const set=(k,v)=>P(x=>({...x,[k]:v}));
  return <section className="import-block">
    <div className="form-grid"><label>{t('Database engine')}<select value={p.product} onChange={e=>P(jdbcProfile(e.target.value))}>
      <option value="postgresql">PostgreSQL</option><option value="mysql">MySQL</option></select></label>
      {['name','username','password'].map(k=><label key={k}>{t({name:'이름',username:'JDBC 사용자',password:'비밀번호'}[k])}
        <input type={k==='password'?'password':'text'} value={p[k]} autoComplete="off" onChange={e=>set(k,e.target.value)}/></label>)}</div>
    <DatabaseFields {...{api,act,p,set,busy}}/>
    <button className="primary" disabled={busy} type="button" onClick={()=>act(async()=>done(await api('/profiles',p,'POST')))}>{t('연결 저장')}</button>
  </section>
}

function Samples({data}){
  if(!data)return null;
  const cols=Object.keys(data.rows?.[0]||{});
  return <section className="import-sample">
    <small>{t('Preview up to 20 rows')} {data.records!=null&&' · '+data.records.toLocaleString()} {data.truncated&&t(data.root?'Large values summarized':'Large sample omitted')}</small>
    {data.databases&&<p>{Object.entries(data.databases).map(([id,n])=>'DB '+id+' · '+n).join(' / ')}</p>}
    {cols.length>0&&<div tabIndex={0}><table><thead><tr>{cols.map(k=><th key={k}>{k}</th>)}</tr></thead>
      <tbody>{data.rows.map((r,i)=><tr key={i}>{cols.map(k=><td key={k}>{typeof r[k]==='string'?r[k]:JSON.stringify(r[k])}</td>)}</tr>)}</tbody></table></div>}
  </section>
}

export function ImportWizard({j,initial,s,api,act,busy,save,back,labels,clearError}){
  const [job,J]=useState(()=>({name:j.name,workspace:j.workspace,kind:j.kind,source_mode:j.source_mode,
    options_version:'2.0.0',source_id:j.source_id||'',file_id:j.file_id||'',target_id:j.target_id||'',
    import_config:{...defaults,...j.import_config},watch_file:!!j.watch_file}));
  const [page,step]=useState(0),[data,sample]=useState(null),[tables,catalog]=useState([]),[newDb,addDb]=useState(false);
  const [files,library]=useState([]),[names,rename]=useState((job.import_config.names||[]).join(', '));
  const [jsonRoot,setRoot]=useState(null);
  const wizard=useRef(null);
  useLayoutEffect(()=>{const body=wizard.current?.closest('.modal-body');if(body)body.scrollTop=0},[page]);
  const mode=job.source_mode,c=job.import_config,record=recordModes.includes(mode),file=hasInput(job);
  const jsonInput=isJSON(mode);
  const whole=jsonInput&&(c.json_document||c.json_whole);
  const [fixedKey,setFixedKey]=useState(()=>c.json_document&&!c.keys.length);
  const fixed=c.json_document&&fixedKey;
  const invalidNested=jsonInput&&c.command==='hset'&&c.columns.find(k=>data?.nested?.includes(k));
  const patch=changes=>{clearError();J(old=>({...old,...changes}))};
  const config=changes=>{clearError();J(old=>{
    const next={...old,import_config:{...old.import_config,...changes}};
    if(!autoAllowed(next))next.watch_file=false;return next;
  })};
  const reset=(kind,source_mode)=>{setRoot(null);sample(null);catalog([]);addDb(false);rename('');
    patch({kind,source_mode,source_id:'',file_id:'',watch_file:false,import_config:{...defaults,datatype:source_mode==='redis'?'string':''}})};
  const choose=(key,id)=>{setRoot(null);catalog([]);sample(null);addDb(false);patch({[key]:id,
    import_config:{...c,...jsonDefaults,namespace:'',table:'',columns:[],keys:[],value:'',allow_update:false}})};
  const text=(k,label,placeholder='')=><label>{t(label)}<input value={c[k]} placeholder={placeholder} onChange={e=>config({[k]:e.target.value})}/></label>;
  const number=(k,label,min=0)=><label>{t(label)}<input type="number" min={min} value={c[k]??''} onChange={e=>config({[k]:e.target.value===''?null:Number(e.target.value)})}/></label>;
  const toggle=(k,label)=><label className="checkbox"><input type="checkbox" checked={!!c[k]} onChange={e=>config({[k]:e.target.checked})}/>{t(label)}</label>;
  const select=(k,label,choices)=><label>{t(label)}<select value={c[k]} onChange={e=>config({[k]:e.target.value,...(k==='command'?{value:'',allow_update:false}:{})})}>
    {choices.map(([v,l])=><option key={v} value={v}>{k==='value'&&v?v:t(l)}</option>)}</select></label>;
  const sourceChoices=s.profiles.filter(p=>mode==='jdbc'?isDb(p):redisProfile(p));
  const loadTables=()=>act(async()=>{
    const v=mode==='jdbc'?await api('/profiles/'+job.source_id+'/catalog'):
      await api('/imports/preview',{...job,import_config:{...c,table:'',namespace:''}},'POST');
    catalog(v.tables);
  });
  const jsonPreview=path=>api('/imports/preview',{...job,import_config:{...c,...jsonDefaults,
    json_path:path,keys:[],columns:[],value:'',allow_update:false}},'POST');
  const recommend=(root,preview,scope)=>{
    const mapping=suggestedMapping(root,preview,scope,fixed?'record:':c.prefix);
    setFixedKey(mapping.json_document&&!mapping.keys.length);
    config(mapping);
  };
  const chooseScope=scope=>act(async()=>{
    const v=scope==='records'||scope==='document'?jsonRoot:await jsonPreview(JSON.parse(scope));
    if(v.version!==jsonRoot.version){step(0);throw Error(t('Input changed. Preview again.'))}
    recommend(jsonRoot,v,scope);
    sample(v);
  });
  const inspect=()=>act(async()=>{
    if(jsonInput){
      const root=await jsonPreview([]);
      const v=c.json_path.length?await jsonPreview(c.json_path):root;
      if(root.version!==v.version)throw Error(t('Input changed. Preview again.'));
      setRoot(root);
      if(!c.keys.length&&!c.columns.length&&!c.json_document&&!c.json_whole){
        const scope=c.json_path.length?jsonScope(c):root.root==='object'&&(root.nested?.length||!root.columns.length)?'document':'records';
        recommend(root,v,scope);
      }
      sample(v);step(1);return;
    }
    const v=await api('/imports/preview',job,'POST');
    if(v.tables){catalog(v.tables);return}
    if(mode==='rdb'&&v.databases&&!(c.database in v.databases)){sample(v);throw Error(t('Selected logical database is empty or missing.')+' '+Object.keys(v.databases).join(', '))}
    if(record){
      const cols=v.columns||[];
      const keys=c.keys.length?c.keys:v.keys?.length?v.keys:cols.includes('id')?['id']:cols.slice(0,1);
      const other=cols.filter(k=>!keys.includes(k));
      config({keys,columns:c.columns.length?c.columns:other.length?other:cols});
    }
    sample(v);step(1)
  });
  const submit=()=>act(async()=>{
    const checked=await api('/imports/preview?validate=true',job,'POST');
    if(data?.version&&checked.version!==data.version){step(0);throw Error(t('Input changed. Preview again.'))}
    save(await api(initial?'/jobs/'+initial.id:'/jobs',job,initial?'PUT':'POST'))
  });
  const fields=(key,title)=><fieldset><legend>{t(title)}</legend>
    {data?.columns?.map(k=><label key={k} className="checkbox"><input type="checkbox" checked={c[key].includes(k)}
      onChange={e=>config({[key]:e.target.checked?[...c[key],k]:c[key].filter(x=>x!==k),value:''})}/>{k}{data.keys?.includes(k)?' · PK':''}</label>)}</fieldset>;
  const key=sampleKey(c,data);
  const jsonSelection=c.json_document?t('Entire document · one key'):c.json_path.length?
    scopeLabel(c.json_path)+' · '+(jsonRoot?.arrays?.find(a=>JSON.stringify(a.path)===jsonScope(c))?.count??'') : t(jsonRoot?.root==='object'?'Selected fields':'Top-level records');
  const mappingReady=(!fixed?c.keys.length>0:!!c.prefix)&&(whole||c.columns.length>0)&&!invalidNested;
  const writeOptions=whole?[['json.set','JSON.SET'],['set','SET']]:[['hset','HSET'],['set','SET'],['json.set','JSON.SET']];
  const wholeToggle=e=>{
    const on=e.target.checked;
    const available=(data.columns||[]).filter(k=>!c.keys.includes(k));
    config({json_whole:on,columns:on?[]:(available.length?available:data.columns).slice(0,256),
      value:'',command:on&&c.command==='hset'?'json.set':c.command,allow_update:false});
  };
  const valid=!busy&&!!job.name.trim()&&!!job.workspace.trim();
  return <div ref={wizard} className="import-wizard">
    <ol>{['소스','Preview & mapping','타깃'].map((label,i)=><li key={label} aria-current={i===page?'step':undefined}>{i+1} · {t(label)}</li>)}</ol>
    <fieldset disabled={busy} className="import-body">
    {page===0&&<>
      <div className="form-grid">
        <label>{t('작업 이름')}<input value={job.name} onChange={e=>patch({name:e.target.value})}/></label>
        <label>{t('업무 작업공간')}<input value={job.workspace} onChange={e=>patch({workspace:e.target.value})}/></label>
        <label>{t('작업 유형')}<select value={job.kind} onChange={e=>reset(e.target.value,groups[e.target.value][0])}>
          {Object.keys(groups).map(k=><option key={k} value={k}>{labels[k]}</option>)}</select></label>
        <label>{t('Input source')}<select value={mode} onChange={e=>reset(job.kind,e.target.value)}>
          {groups[job.kind].map(m=><option key={m} value={m}>{t(modes[m])}</option>)}</select></label>
      </div>
      {file?<><div className="form-grid">
        <label>{t('입력 파일')}<select value={job.file_id} onChange={e=>choose('file_id',e.target.value)}>
          <option value="">{t('업로드 파일 선택')}</option>{s.files.map(f=><option key={f.id} value={f.id}>{f.name} · {f.id.slice(0,5)}</option>)}</select></label>
        <label>{t('파일 업로드')} · 100 MiB<input type="file" onChange={e=>{const f=e.target.files?.[0];if(!f)return;act(async()=>{
          const fd=new FormData();fd.append('file',f);choose('file_id',(await api('/files',fd,'POST')).id)})}}/></label>
      </div><details onToggle={e=>{if(e.currentTarget.open)act(async()=>library(await api('/imports/library')))}}><summary>{t('Server input volume')}</summary>
        {!files.length?<small>{t('No registered files')}</small>:files.map(name=><button type="button" className="quiet" key={name}
        onClick={()=>act(async()=>choose('file_id',(await api('/imports/library',{name},'POST')).id))}>{name}</button>)}</details>
      </>:<><div className="form-grid"><label>{t('소스 연결')}<select value={job.source_id} onChange={e=>choose('source_id',e.target.value)}>
        <option value="">{t('선택 안 함')}</option>{sourceChoices.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        {mode==='jdbc'&&<button className="quiet" onClick={()=>addDb(!newDb)}>{newDb?t('취소'):t('연결 추가')}</button>}</div>
        {newDb&&<NewDatabase {...{api,act,busy}} done={p=>choose('source_id',p.id)}/>}</>}
      {['sqlite','jdbc'].includes(mode)&&<><div className="form-grid"><button className="quiet" disabled={!job.source_id&&!job.file_id} onClick={loadTables}>{t('Load tables')}</button>
        <label>{t('Table')}<select value={JSON.stringify([c.namespace,c.table])} onChange={e=>{
          const [namespace,table]=JSON.parse(e.target.value);config({namespace,table,keys:[],columns:[],value:''})}}>
          <option value={'["",""]'}>{t('Select a table.')}</option>
          {c.table&&!tables.length&&<option value={JSON.stringify([c.namespace,c.table])}>{c.table}</option>}
          {tables.map(r=><option key={r.schema+'.'+r.table} value={JSON.stringify([r.schema,r.table])}>{[r.schema,r.table].filter(Boolean).join('.')}</option>)}
        </select></label></div>
        <details><summary>{t('Primary key range')}</summary><div className="form-grid">{number('start','From (inclusive)',undefined)}{number('end','To (exclusive)',undefined)}</div></details>
        {mode==='jdbc'&&toggle('count_rows','Count rows (additional query)')}</>}
      {mode==='stream_file'&&<><div className="form-grid">{select('stream_format','Format',[['jsonl','JSONL'],['json','JSON'],['csv','CSV'],['xrange','XRANGE JSON']])}
        {text('stream','Stream key','orders:events')}</div>{toggle('preserve','Preserve message IDs')}
        {!c.preserve&&<p className="warning-note">{t('New IDs can duplicate events on replay. Automatic replay is disabled.')}</p>}</>}
      {mode==='redis_stream'&&<div className="form-grid">{text('stream','Stream key')}{text('offset','Read after ID')}</div>}
      {['redis','rdb'].includes(mode)&&<div className="form-grid">
        {mode==='rdb'&&number('database','Logical database')}{text('pattern','키 패턴')}
        {mode==='redis'?select('datatype','Data type',[['string','String'],['hash','Hash']]):select('datatype','Data type',[['','All types'],...['string','hash','list','zset','set','stream'].map(k=>[k,k])])}</div>}
      {(mode==='csv'||mode==='stream_file'&&c.stream_format==='csv')&&<>
        <div className="form-grid">{select('encoding','Encoding',[['utf-8-sig','UTF-8'],['cp949','CP949'],['latin-1','Latin-1']])}
          {select('delimiter','Delimiter',[[',',','],[';',';'],['\t','Tab'],['|','|']])}{number('skip','Skip lines')}{toggle('header','First row contains column names')}</div>
        {!c.header&&<label>{t('Columns separated by commas')}<input value={names} onChange={e=>{rename(e.target.value);config({names:split(e.target.value)})}}/></label>}</>}
    </>}
    {page===1&&<>
      {mode==='json'&&jsonRoot&&<div className="json-scope">
        <label>{t('JSON input scope')}
          <select value={jsonScope(c)} onChange={e=>chooseScope(e.target.value)}>
            <option value="document">{t('Entire document · one key')}</option>
            <option value="records">{t(jsonRoot.root==='object'?'Selected fields':'Top-level records')}</option>
            {jsonRoot.arrays.map(({path,count})=><option key={JSON.stringify(path)} value={JSON.stringify(path)}>
              {scopeLabel(path)} · {count.toLocaleString()} {t('items')}
            </option>)}
          </select>
        </label>
        <small>{c.json_document?t('All fields and nested values are retained.') : c.json_path.length?t('Each array item becomes one Redis key.'):t('Map the fields below.')}</small>
      </div>}
      {!(c.json_document&&jsonRoot?.root==='array')&&<Samples data={data}/>}
      {record&&<>
        {jsonInput&&!c.json_document&&<label className="checkbox"><input type="checkbox" checked={c.json_whole} onChange={wholeToggle}/>{t('Keep every field in each record')}</label>}
        {c.json_document&&jsonRoot?.root!=='array'&&data.columns.length>0&&<label className="checkbox">
          <input type="checkbox" checked={fixed} onChange={e=>{
            const on=e.target.checked;
            setFixedKey(on);
            config({keys:on||!data.suggested_key?[]:[data.suggested_key],prefix:on?'':'record:',allow_update:false});
          }}/>
          {t('Use a fixed Redis key')}</label>}
        {!fixed&&<div className="import-fields">{fields('keys','Key fields')}{!whole&&fields('columns','Value fields')}</div>}
        {jsonInput&&!fixed&&data.suggested_key&&<small>{t('Suggested key field')} · {data.suggested_key}</small>}
        {jsonInput&&c.keys.some(k=>Object.hasOwn(data.array_lengths||{},k))&&
          <small>{t('Array key fields use the number of items. Equal counts can produce duplicate keys.')}</small>}
        <div className="form-grid">{text('prefix',fixed?'Redis key':'Key prefix')}{select('command','Redis 쓰기 명령',writeOptions)}
          {c.command==='set'&&!whole&&select('value','String value',[['','Whole record'],...c.columns.map(k=>[k,k])])}</div>
        {invalidNested&&<p role="alert" className="warning-note">{t('Nested values require SET or JSON.SET.')} · {invalidNested}</p>}
        {jsonInput&&data.nested?.length>0&&<small>{t('JSON.SET is recommended for nested data. SET stores JSON as text.')}</small>}
        <code>{c.command.toUpperCase()} {key}</code>
        {c.command!=='hset'&&!c.value&&!whole&&<small>{t('Whole record includes the key fields.')}</small>}</>}
      {mode==='redis'&&<>{text('prefix','Key prefix')}<p className="micro">{t('Text keys only. Use Redis replication to preserve expiry and other data types.')}</p></>}
      {mode==='redis_stream'&&<div className="form-grid">{text('prefix','Key prefix')}<label>{t('Key fields')}<input value={c.keys.join(',')} onChange={e=>config({keys:split(e.target.value)})}/></label></div>}
      {mode==='rdb'&&<><p>{t('Original expiry times are preserved. Existing keys are skipped by default.')}</p>{toggle('replace','Replace existing keys')}</>}
      {mode==='stream_file'&&<code>XADD {data.rows?.[0]?.stream} {data.rows?.[0]?.id}</code>}
    </>}
    {page===2&&<>
      <label>{t('타깃 연결')}<select value={job.target_id} onChange={e=>patch({target_id:e.target.value,import_config:{...c,allow_update:false}})}>
        <option value="">{t('선택 안 함')}</option>{s.profiles.filter(redisProfile).map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
      {jsonInput&&<small>{jsonSelection}</small>}
      <code>{t(modes[mode])} → {record?c.command.toUpperCase()+' '+key:job.kind}</code>
      {(record||mode==='redis'||mode==='redis_stream')&&toggle('allow_update',c.command==='hset'&&!(mode==='redis'&&c.datatype==='string')?'Allow changes to matching hash fields':'Allow replacement of existing values')}
      {file&&autoAllowed(job)&&<label className="checkbox"><input type="checkbox" checked={job.watch_file} onChange={e=>patch({watch_file:e.target.checked})}/>{t('파일 교체 시 자동 가져오기 (첫 실행 후)')}</label>}
      {mode!=='rdb'&&<details><summary>{t('Transfer settings')}</summary><div className="form-grid">
        {mode!=='stream_file'&&number('batch','쓰기 배치',1)}{number('rate','Writes per second (0 = unlimited)')}
        {['jdbc','sqlite'].includes(mode)&&<>{number('fetch','JDBC fetch size',1)}{number('timeout','Query timeout (seconds)',1)}</>}</div></details>}
      <p className="micro">{t('Saving validates the configuration. Run the saved job to start writing.')}</p>
    </>}
    </fieldset>
    <div className="modal-actions">
      <button className="quiet" disabled={busy} onClick={()=>{clearError();if(page)step(page-1);else back(job)}}>{page?t('Previous'):t('Other job types')}</button>
      <button className="primary" disabled={!valid||(page===0&&(!(file?job.file_id:job.source_id)||(['sqlite','jdbc'].includes(mode)&&!c.table)))||
        (page===1&&record&&!mappingReady)||(page===2&&(!job.target_id||(record||mode==='redis'||mode==='redis_stream')&&!c.allow_update))}
        onClick={()=>page===0?inspect():page===1?step(2):submit()}>{busy?t('Checking…'):t(['Preview','Next','Validate and save'][page])}</button>
    </div>
  </div>
}

export function ImportStatus({run}){
  const state=run?.import_status;
  if(!state)return null;
  return <div className="import-progress"><strong>{t('Import progress')} · {t(state.phase)}</strong>
    {['records','processed','created','updated','expired','added','skipped','conflict','unknown','last_id','stream_length','rate'].map(k=>
      state[k]!=null&&<span key={k}>{t(k)} <b>{state[k]}</b></span>)}
    {state.partial&&<span role="alert">{t('Some writes may have completed. Check the logs before retrying.')}</span>}</div>
}
