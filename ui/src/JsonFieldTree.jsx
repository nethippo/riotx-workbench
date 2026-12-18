import React,{useMemo,useState} from 'react';
import {ArrowDown,ArrowUp,CaretRight,X} from '@phosphor-icons/react';
import {t} from './i18n.js';
import {fieldBranches,fieldForPath,fieldId,fieldLabel,isKeyField,moveField,scopeLabel} from './jsonMapping.js';

export function KeyOrder({keys,change}){
  if(!keys.length)return null;
  return <ol className="json-key-order" aria-label={t('Key field order')}>
    {keys.map((key,i)=>{
      const name=fieldLabel(key);
      const action=(label,icon,click,disabled=false)=><button type="button" className="tree-icon"
        title={t(label)} aria-label={t(label)+' · '+name} onClick={click} disabled={disabled}>{icon}</button>;
      return <li key={fieldId(key)}>
        <b>{i+1}</b><span title={name}>{name}</span>
        {keys.length>1&&action('Move field up',<ArrowUp/>,()=>change(moveField(keys,i,-1)),i===0)}
        {keys.length>1&&action('Move field down',<ArrowDown/>,()=>change(moveField(keys,i,1)),i===keys.length-1)}
        {action('Remove key field',<X/>,()=>change(keys.filter((_,j)=>j!==i)))}
      </li>
    })}
  </ol>;
}

export function JsonFieldTree({data,keys,change,chooseScope,scopes}){
  const [filter,search]=useState('');
  const [expanded,toggle]=useState({});
  const nodes=data.field_tree;
  const branches=useMemo(()=>fieldBranches(nodes,filter),[nodes,filter]);
  const selected=new Set(keys.map(fieldId));
  const arrays=new Set(scopes.map(item=>fieldId(item.path)));
  const render=node=>{
    const {path,id,types,children}=node;
    const name=path.at(-1),label=scopeLabel(path),field=fieldForPath(path);
    const active=selected.has(fieldId(field));
    const checkedParent=keys.some(k=>Array.isArray(k)&&k.length>path.length&&path.every((v,i)=>k[i]===v));
    const open=expanded[id]??(!!filter.trim()||checkedParent||(path.length===1&&types.includes('object')&&nodes.length<=60));
    const short=typeof name==='number'?'['+name+']':(name||'""');
    const array=types.includes('array');
    return <li key={id}>
      <div className="json-branch" data-active={active} title={label}>
        {children.length?<button type="button" className="tree-icon" aria-expanded={open}
          aria-label={t(open?'Collapse branch':'Expand branch')+' · '+label}
          onClick={()=>toggle(old=>({...old,[id]:!open}))}><CaretRight weight="bold"/></button>:<span className="tree-indent"/>}
        {isKeyField(node)?<label className="checkbox">
          <input type="checkbox" checked={active} aria-label={label}
            disabled={!active&&keys.length>=20}
            onChange={()=>change(active?keys.filter(k=>fieldId(k)!==fieldId(field)):[...keys,field])}/>
          <span>{short}</span>
        </label>:<button type="button" className="tree-group" disabled={!children.length}
          onClick={()=>toggle(old=>({...old,[id]:!open}))}>{short}</button>}
        <small>{array?t('Item count'):types.join(' / ')}</small>
        {node.example!==undefined&&<span className="json-example">{node.example}</span>}
        {arrays.has(id)&&<button type="button" className="quiet" onClick={()=>chooseScope(id)}>{t('Import each item')}</button>}
      </div>
      {children.length>0&&open&&<ul>{children.map(render)}</ul>}
    </li>;
  };
  return <section className="json-fields" aria-label={t('JSON field tree')}>
    <div className="key-review-heading">
      <strong>{t('JSON field tree')}</strong>
      <input type="search" aria-label={t('Search field paths')} placeholder={t('Search field paths')}
        value={filter} onChange={e=>{search(e.target.value);toggle({})}}/>
    </div>
    <div className="json-tree-scroll" tabIndex={0}>
      {branches.length?<ul>{branches.map(render)}</ul>:<small>{t('No matching fields')}</small>}
    </div>
    <KeyOrder keys={keys} change={change}/>
    <small>{t('Choose fields in key order. Paths start at the current record.')}</small>
    {keys.length>=20&&<small>{t('Select up to 20 key fields.')}</small>}
    {data.tree_limited&&<small>{t('The tree shows a limited sample, including up to three items per array.')}</small>}
  </section>;
}
