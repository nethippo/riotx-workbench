import React,{useEffect,useState} from 'react';
import {t,message} from './i18n.js';
import {keyDefaults,isJSON,sameField,fieldLabel,fieldId,fieldForPath,isKeyField} from './jsonMapping.js';

const reasons={
  duplicate:'Duplicate input key',missing:'Missing or invalid key field.',
  row_collision:'The row number field already exists. Choose another name.',
  invalid_integer:'Expected a signed 64-bit integer.',invalid_number:'Expected a finite number.',
  invalid_boolean:'Expected true, false, yes, no, 1 or 0.',invalid_json:'Expected a JSON object or array.',
  substituted:'Key field replaced',missing_value:'Missing value field',
  nested_value:'Nested values require SET or JSON.SET.',invalid_key:'Invalid key prefix'
};

export function useJsonKeyCheck(api,job,version,enabled,canReveal){
  const [result,setResult]=useState(null);
  const [attempt,retry]=useState(0);
  const [reveal,showKeys]=useState(false);
  const cfg=job.import_config;
  const ready=enabled&&version&&(cfg.json_missing!=='default'||cfg.json_default.trim())&&
    (cfg.json_missing!=='fallback'||cfg.json_fallback);
  const url='/imports/file-keys?version='+encodeURIComponent(version||'')+'&reveal='+!!(canReveal&&reveal);
  const token=ready?JSON.stringify([job,url,attempt]):null;
  useEffect(()=>{
    if(!token)return;
    const controller=new AbortController();
    const timer=setTimeout(async()=>{
      try{
        const data=await api(url,job,'POST',{signal:controller.signal});
        if(!controller.signal.aborted)setResult({token,data});
      }catch(e){
        if(!controller.signal.aborted)setResult({token,error:e.message});
      }
    },350);
    return ()=>{clearTimeout(timer);controller.abort()};
  },[token,api]);
  const current=token&&result?.token===token?result:null;
  return {data:current?.data,error:current?.error,ready,canReveal,reveal,showKeys,
    retry:()=>retry(n=>n+1),download:async()=>{
      const blob=await api(url+'&download=true',job,'POST',{download:true});
      const href=URL.createObjectURL(blob);
      const a=document.createElement('a');
      a.href=href;a.download='file-key-issues.csv';a.click();
      setTimeout(()=>URL.revokeObjectURL(href),1000);
    }};
}

const num=n=>n.toLocaleString();
const percent=(n,total)=>(100*n/total).toLocaleString(undefined,{maximumFractionDigits:2})+'%';

function Results({review,cfg,config,act,fixed}){
  const [expanded,expand]=useState(false);
  const {data:r,ready,error,retry}=review;
  if(!ready)return <small>{t(cfg.json_missing==='fallback'?'Select a fallback key field.':'Enter a non-empty replacement for missing key fields.')}</small>;
  if(error)return <div role="alert" className="warning-note">{message(error)} <button type="button" className="quiet" onClick={retry}>{t('Retry check')}</button></div>;
  if(!r)return <small role="status">{t('Checking all input keys…')}</small>;
  const suggested=r.suggested_key;
  const selected=cfg.keys.length===1&&sameField(cfg.keys[0],suggested);
  const mapped=fixed||cfg.row_in_key||cfg.keys.length>0;
  return <>
    <div className="key-review-heading" aria-live="polite">
      <strong>{t('Full input check')}</strong>
      <span className={r.valid&&mapped?'key-review-pass':'warning-note'}>
        {!mapped?t('Select a key field'):r.valid?t('Ready to import'):r.blocked?t('Blocked rows')+' · '+num(r.blocked):t('Select a key field')}
      </span>
    </div>
    <dl className="key-counts">
      {[['Input rows',r.records],['Unique keys',r.unique],['Duplicate rows',r.duplicates],['Missing key fields',r.missing]].map(([label,count])=>
        <div key={label}><dt>{t(label)}</dt><dd>{num(count)}</dd></div>)}
    </dl>
    {r.fields.length>0&&<div className="key-table" tabIndex={0}><table>
      <thead><tr><th>{t('Key fields')}</th><th>{t('Distinct values')}</th><th>{t('Distinct / total')}</th><th>{t('Missing or invalid')}</th></tr></thead>
      <tbody>{r.fields.map(f=><tr key={f.name}><th>{f.name}</th><td>{num(f.distinct)}</td><td>{percent(f.distinct,r.records)}</td><td>{num(f.missing)}</td></tr>)}</tbody>
    </table></div>}
    {!fixed&&suggested&&<div className="key-review-heading">
      <small>{t('Verified key field')} · <b>{fieldLabel(suggested)}</b></small>
      {!selected&&<button type="button" className="quiet" onClick={()=>config({...keyDefaults,keys:[suggested],allow_update:false})}>{t('Use suggested field')}</button>}
    </div>}
    {r.substituted>0&&<small>{t('Rows with replacement keys')} · {num(r.substituted)}</small>}
    {r.issue_count>0&&<details open={expanded} onToggle={e=>expand(e.currentTarget.open)}>
      <summary>{t('Key issues')} · {num(r.issue_count)}</summary>
      <div className="key-review-heading">
        {review.canReveal?<label className="checkbox"><input type="checkbox" checked={review.reveal} onChange={e=>review.showKeys(e.target.checked)}/>{t('Show key names in report and CSV')}</label>:<small>{t('Key names are masked.')}</small>}
        <button type="button" className="quiet" onClick={()=>act(review.download)}>{t('Download all issues as CSV')}</button>
      </div>
      {r.issue_count>r.issues.length&&<small>{t('Showing the first 100 issues.')}</small>}
      <div className="key-table" tabIndex={0}><table>
        <thead><tr>{['Row number','Reason','Field','First row',r.masked?'Key hash':'Redis key'].map(h=><th key={h}>{t(h)}</th>)}</tr></thead>
        <tbody>{r.issues.map((x,i)=><tr key={i}><td>{x.row}</td><td>{t(reasons[x.reason])}</td><td>{x.field||'—'}</td><td>{x.first??'—'}</td><td>{x.key??'—'}</td></tr>)}</tbody>
      </table></div>
    </details>}
  </>;
}

export function JsonKeyReview({review,cfg,config,data,act,mode,fixed}){
  const change=patch=>config({...patch,allow_update:false});
  const fields=data.field_tree?.filter(isKeyField).map(n=>fieldForPath(n.path))??data.columns;
  return <section className="key-review" aria-label={t('Full input check')}>
    <Results {...{review,cfg,config,act,fixed}}/>
    {isJSON(mode)&&!cfg.json_document&&!cfg.row_in_key&&<label>{t('Duplicate keys in this file')}
      <select value={cfg.json_duplicates} onChange={e=>change({json_duplicates:e.target.value})}>
        <option value="error">{t('Stop before writing')}</option>
        <option value="skip">{t('Skip duplicates · keep first row')}</option>
        <option value="overwrite">{t('Overwrite duplicates · keep last row')}</option>
      </select>
    </label>}
    {isJSON(mode)&&cfg.keys.length>0&&<div className="form-grid">
      <label>{t('Missing key policy')}
        <select value={cfg.json_missing} onChange={e=>change({json_missing:e.target.value,json_default:'',json_fallback:''})}>
          <option value="error">{t('Stop before writing')}</option>
          <option value="default">{t('Use a default value')}</option>
          <option value="fallback">{t('Use another field')}</option>
        </select>
      </label>
      {cfg.json_missing==='default'&&<label>{t('Default key value')}<input maxLength={1024} value={cfg.json_default} onChange={e=>change({json_default:e.target.value})}/></label>}
      {cfg.json_missing==='fallback'&&<label>{t('Fallback key field')}
        <select value={cfg.json_fallback?fieldId(cfg.json_fallback):''} onChange={e=>change({json_fallback:e.target.value?JSON.parse(e.target.value):''})}>
          <option value="">{t('Select a key field')}</option>
          {fields.filter(k=>k&&!cfg.keys.some(key=>sameField(key,k))).map(k=><option key={fieldId(k)} value={fieldId(k)}>{fieldLabel(k)}</option>)}
        </select>
      </label>}
    </div>}
    <small>{t('These rules apply within the input file. Confirm updates to existing Redis keys separately.')}</small>
  </section>
}
