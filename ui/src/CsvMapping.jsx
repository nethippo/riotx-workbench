import React from 'react';
import {t} from './i18n.js';
import {KeyOrder} from './JsonFieldTree.jsx';
import {cellId,numberId,cellRef,csvChoice,chooseColumn,recommendedTypes,typeFor} from './csvMapping.js';

const kinds={string:'Text',integer:'Integer',number:'Decimal number',boolean:'Boolean',json:'JSON'};
const options={off:'Not used',position:'Cell value',name:'By name',number:'Column number',both:'Number and cell'};
function Binding({cfg,col,group,config}){
  const refs=cfg[group],current=csvChoice(refs,col);
  const label=t(group==='keys'?'Key fields':'Value fields')+' · '+cellId(col);
  const limit=group==='keys'?20:256;
  const size=value=>value==='off'?0:value==='both'?2:1;
  return <select aria-label={label} value={current}
    onChange={e=>config(chooseColumn(cfg,group,col,e.target.value))}>
    {Object.entries(options).map(([value,title])=>{
      const disabled=value==='name'&&!col.by_name||refs.length-size(current)+size(value)>limit;
      const suffix={off:'',position:' '+cellId(col),number:' '+numberId(col),
        name:col.by_name?' · '+col.name:' · '+t('Unavailable'),both:''};
      return <option key={value} value={value} disabled={disabled}>{t(title)+suffix[value]}</option>;
    })}
  </select>
}

export function CsvMapping({data,cfg,config}){
  const cols=data.csv_columns;
  const suggested=recommendedTypes(cfg,cols);
  return <section className="csv-mapping" aria-label={t('CSV column mapping')}>
    <div className="key-review-heading">
      <strong>{t('CSV column mapping')}</strong>
      <button type="button" className="quiet" disabled={!Object.keys(suggested).length}
        onClick={()=>config({csv_types:{...cfg.csv_types,...suggested}})}>{t('Apply suggested types')}</button>
    </div>
    <small>{t('#2 uses the second cell. @2 uses the number 2. Keys keep the original cell text.')}</small>
    {cols.length>256&&<small className="warning-note">{t('This file has more than 256 columns. Choose up to 256 value fields.')}</small>}
    {cols.some(col=>!col.by_name)&&<small>{t('Blank, duplicate or invalid names are disabled. Select the cell by number instead.')}</small>}
    <div className="csv-mapping-list" tabIndex={0}>
      {cols.map(col=>{
        const cell=cellRef(cfg.columns,col),number=cfg.columns.includes(numberId(col));
        const kind=cell?typeFor(cfg,cell):'integer';
        const example=col.examples[kind];
        return <div key={col.index} className="csv-mapping-row">
          <div className="csv-field-name">
            <b>{cellId(col)}</b><span>{col.name||t('No header')}</span>
            {!col.by_name&&<small>{t('Use column number')}</small>}
            {cell&&col.suggested_type!=='string'&&kind!==col.suggested_type&&
              <small>{t('Suggested')} · {t(kinds[col.suggested_type])}</small>}
          </div>
          <label>{t('Key fields')}<Binding {...{cfg,col,config}} group="keys"/></label>
          <label>{t('Value fields')}<Binding {...{cfg,col,config}} group="columns"/></label>
          <label>{t('Data type')}
            <select aria-label={t('Data type')+' · '+cellId(col)} disabled={!cell}
              value={cell||number?kind:''} onChange={e=>config({csv_types:{...cfg.csv_types,[cell]:e.target.value}})}>
              {!cell&&!number&&<option value="">—</option>}
              {Object.entries(kinds).map(([value,label])=><option key={value} value={value}>
                {t(label)}{cell&&col.suggested_type===value&&value!=='string'?' · '+t('Suggested'):''}
              </option>)}
            </select>
          </label>
          {(cell||number)&&<div className="csv-field-preview">
            {number&&<span>{col.number_field} = {col.index}</span>}
            {cell&&<span className={example===undefined?'warning-note':''}>
              {col.field} = {example??t('Cannot convert the sample')}
            </span>}
          </div>}
        </div>
      })}
    </div>
    <KeyOrder keys={cfg.keys} change={keys=>config({keys})}/>
    <small>{t('Text is the default. Suggestions use up to 20 records. All selected conversions are checked before writing.')}</small>
    <small>{t(cfg.command==='hset'?'HSET stores converted values as text.':
      cfg.command==='set'&&cfg.value&&!cfg.row_in_value?'SET writes the selected field as text.':'The JSON object retains the selected data types.')}</small>
  </section>
}
