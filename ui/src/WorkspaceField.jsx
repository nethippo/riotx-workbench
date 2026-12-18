import React,{useState} from 'react';
import {t} from './i18n.js';

export function WorkspaceField({names,value,onChange}){
  // Keep the input open even when a partial draft exactly matches an existing name.
  const [typing,setTyping]=useState(false);
  const custom=typing||!names.includes(value);
  const choose=e=>{
    const name=e.target.value;
    setTyping(!name);
    onChange(name);
  };
  return <div className="workspace-field">
    {names.length>0&&<label>{t('업무 작업공간')}
      <select value={custom?'':value} onChange={choose}>
        {names.map(name=><option key={name} value={name}>{name}</option>)}
        <option value="">{t('＋ 새 작업공간 만들기')}</option>
      </select>
    </label>}
    {custom&&<label>{names.length?t('새 작업공간 이름'):t('업무 작업공간')}
      <input required maxLength={80} pattern=".*\S.*" value={value}
        onChange={e=>{setTyping(true);onChange(e.target.value)}}/>
    </label>}
  </div>;
}
