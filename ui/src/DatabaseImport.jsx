import React,{useEffect,useState} from 'react';
import {t,message} from './i18n.js';
import {KeyOrder} from './JsonFieldTree.jsx';
import {dbMode,dbPrefix,dbTemplate,changeTable,recommendation,dbTypes,changeValues} from './dbMapping.js';
import './databaseImport.css';

// Key both results and in-flight requests by the entire source, not by table name alone.
function useLookup(api,key,url,body){
  const [state,set]=useState({});
  useEffect(()=>{
    if(!key){set({});return}
    const controller=new AbortController();
    const {signal}=controller;
    set({key,loading:true});
    api(url,body?JSON.parse(body):undefined,body?'POST':'GET',{signal})
      .then(data=>{if(!signal.aborted)set({key,data})})
      .catch(e=>{if(!signal.aborted)set({key,error:e.message})});
    return ()=>controller.abort();
  },[api,key,url,body]);
  return state.key===key?state:{loading:!!key};
}

export function useDatabaseCatalog(api,job,active,profile){
  const [revision,reload]=useState(0);
  const c=job.import_config,mode=job.source_mode,live=mode==='jdbc';
  const id=live?job.source_id:job.file_id;
  const db=c.db_name||'';
  const source=active&&dbMode(mode)&&id?JSON.stringify([mode,id,profile?.url,db,revision]):'';
  const path='/profiles/'+id+'/catalog?'+new URLSearchParams({database:db});
  const sqlite='/imports/preview?metadata_only=true';
  const file=table=>JSON.stringify({kind:'db-import',name:'SQLite',file_id:id,source_mode:'sqlite',import_config:{table}});
  const list=useLookup(api,source,live?path:sqlite,live?null:file(''));
  const tables=list.data?.tables||[];
  const schemas=[...new Set(tables.map(r=>r.schema))];
  const schema=schemas.length===1?schemas[0]:c.namespace;
  const matches=tables.filter(r=>r.schema===schema);
  const selected=c.table&&c.namespace===schema&&matches.some(r=>r.table===c.table);
  const detail=useLookup(api,selected?JSON.stringify([source,schema,c.table]):'',
    live?path+'&'+new URLSearchParams({namespace:schema,table:c.table}):sqlite,live?null:file(c.table));
  return {source,list,tables,schemas,schema,matches,detail,selected,ready:!!(selected&&detail.data),
    database:list.data?.database||db,refresh:()=>reload(n=>n+1)};
}

export function DatabaseSource({model,c,config,live}){
  const {source,list,tables,schemas,schema,matches,detail,selected,database,refresh}=model;
  const [query,search]=useState('');
  const databases=list.data?.databases||[];
  const alternatives=databases.filter(name=>name!==database);
  const visible=matches.filter(r=>r.table.toLowerCase().includes(query.trim().toLowerCase()));
  const options=selected&&!visible.some(r=>r.table===c.table)?[{schema,table:c.table},...visible]:visible;
  const changeDb=name=>config(changeTable(c,'','',name));
  const error=list.error||detail.error;
  if(!source)return <small>{t(live?'Select a database connection to load tables.':'Select a SQLite file to load tables.')}</small>;
  return <section className="db-catalog" aria-busy={list.loading||detail.loading}>
    <div className="key-review-heading">
      <strong role="status">{list.loading?t('Loading tables…'):list.data?
        [live?t('Connection verified'):t('SQLite file'),schemas.length===1&&schema,t('Tables')+' '+tables.length].filter(Boolean).join(' · '):t('Table')}</strong>
      <button type="button" className="quiet" disabled={!!list.loading} onClick={refresh}>{t('Refresh tables')}</button>
    </div>
    {error&&<div role="alert" className="warning-note">{message(error)}
      {live&&list.error&&c.db_name&&<button type="button" className="quiet" onClick={()=>changeDb('')}>{t('Use profile database')}</button>}
    </div>}
    {live&&databases.length>0&&<div className="db-grid">
      <label>{t('Database')}<select value={database} onChange={e=>changeDb(e.target.value)}>
        {databases.map(name=><option key={name}>{name}</option>)}</select></label>
      {schemas.length>1&&<label>{t('Schema')}<select value={schema} onChange={e=>{search('');config(changeTable(c,e.target.value,''))}}>
        <option value="">{t('Select a schema')}</option>
        {schemas.map(name=><option key={name}>{name}</option>)}</select></label>}
    </div>}
    {list.data&&!tables.length&&<div className="warning-note" role="status">
      <b>{database||'SQLite'} · {t('No importable tables')}</b>
      <p>{t(live?'Choose another database or check table permissions.':'Choose a SQLite file with regular tables.')}</p>
      {alternatives.length===1&&<button type="button" className="outline" onClick={()=>changeDb(alternatives[0])}>{t('Switch database')} → {alternatives[0]}</button>}
    </div>}
    {list.data?.limited&&<small>{t('Showing up to 5,000 tables.')}</small>}
    {matches.length>0&&<div className="db-grid">
      {matches.length>6&&<label>{t('Search tables')}<input type="search" value={query}
        onChange={e=>search(e.target.value)}/></label>}
      <label>{t('Table')}<select value={selected?c.table:''} onChange={e=>{search('');config(changeTable(c,schema,e.target.value))}}>
        <option value="">{t('Select a table.')}</option>
        {options.map(r=><option key={r.table} value={r.table}>{[r.schema,r.table].filter(Boolean).join('.')}</option>)}
      </select></label>
    </div>}
    {!!matches.length&&!visible.length&&<small role="status">{t('No matching tables.')}</small>}
    {list.data&&!!tables.length&&!selected&&<small role="status">{t(c.table?'The selected table is unavailable. Select another table.':'Select a table to enable preview.')}</small>}
    {detail.loading&&<small role="status">{t('Checking columns…')}</small>}
    {detail.data&&<div className="db-meta" role="status">
      {t('Columns')} {detail.data.columns.length} · {t('Primary key')} {detail.data.keys.join(' + ')||t('Absent')}
    </div>}
  </section>;
}

const kinds={string:'Text',integer:'Integer',number:'Decimal number',boolean:'Boolean',json:'JSON'};
export function DatabaseMapping({c,data,config,example}){
  const typed=Object.keys(c.db_types).length>0;
  const toggle=(group,name,on)=>{
    const next=on?[...c[group],name]:c[group].filter(k=>k!==name);
    config(group==='keys'?{keys:next}:changeValues(c,data,next));
  };
  return <section className="db-mapping">
    <div className="key-review-heading">
      <strong>{t('Redis key template')}</strong>
      <button type="button" className="quiet" onClick={()=>config({prefix:dbPrefix(c.table),keys:data.keys||[]})}>{t('Use table and primary key')}</button>
    </div>
    <code>{dbTemplate(c)}{c.keys.length>0&&data.rows?.length>0?' → '+example:''}</code>
    <KeyOrder keys={c.keys} change={keys=>config({keys})}/>
    {!c.keys.length&&<small role="status">{t('Select one or more unique key fields.')}</small>}
    <div className="key-review-heading">
      <strong>{t('Value fields')} · {t('Data type')}</strong>
      <button type="button" className="quiet" disabled={!c.columns.length}
        onClick={()=>config({db_types:dbTypes(data,c.columns)})}>{t('Apply suggested types')}</button>
    </div>
    <small>{t('Types are suggested from the SQL schema. Exact decimals and dates stay as text.')}</small>
    <div className="db-type-list" tabIndex={0}>
      {data.columns.map(name=>{
        const key=c.keys.includes(name),value=c.columns.includes(name),suggest=recommendation(data,name);
        return <div key={name} className="db-type">
          <div><b>{name}</b><small>{data.types?.[name]||'—'}{data.keys.includes(name)?' · PK':''}</small></div>
          <label className="checkbox"><input type="checkbox" checked={key} aria-label={t('Key fields')+' · '+name} disabled={!key&&c.keys.length>=20} onChange={e=>toggle('keys',name,e.target.checked)}/>{t('Key fields')}</label>
          <label className="checkbox"><input type="checkbox" checked={value} aria-label={t('Value fields')+' · '+name} disabled={!value&&c.columns.length>=256} onChange={e=>toggle('columns',name,e.target.checked)}/>{t('Value fields')}</label>
          <select disabled={!value} aria-label={t('Data type')+' · '+name} value={value&&typed?(Object.hasOwn(c.db_types,name)?c.db_types[name]:'string'):''}
            onChange={e=>config({db_types:{...dbTypes(data,c.columns),...c.db_types,[name]:e.target.value}})}>
            {(!value||!typed)&&<option value="" disabled>{value?'RIOTX':'—'}</option>}
            {Object.entries(kinds).map(([k,label])=><option key={k} value={k}>{t(label)}{suggest===k?' · '+t('Suggested'):''}</option>)}
          </select>
        </div>
      })}
    </div>
    {typed&&<small>{t('JSON.SET and JSON objects in SET preserve types. HSET and single values in SET store text. SQL NULL becomes null.')}</small>}
  </section>;
}
