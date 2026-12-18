import React,{useState} from 'react';
import {File} from '@phosphor-icons/react';
import {t} from './i18n.js';

export function ImportFilePicker({fileId,files,choose,api,act,showLibrary=false}){
  const [changing,change]=useState(false);
  const [library,setLibrary]=useState([]);
  const [recent,setRecent]=useState(null);
  const selected=files.find(f=>f.id===fileId)??(recent?.id===fileId?recent:null);
  const pick=item=>{
    if(!item)return;
    setRecent(item);
    if(item.id!==fileId)choose(item.id);
    change(false);
  };
  if(fileId&&!changing)return <section className="selected-input-file" aria-label={t('입력 파일')}>
    <File size={18} aria-hidden="true"/>
    <div aria-live="polite">
      <small>{t('입력 파일')} · {fileId.slice(0,5)}</small>
      <strong title={selected?.name}>{selected?.name||fileId}</strong>
    </div>
    <button type="button" className="quiet" onClick={()=>change(true)}>{t('Change file')}</button>
  </section>;
  return <section className="input-file-picker">
    <div className="form-grid">
      <label>{t('입력 파일')}<select value="" onChange={e=>pick(files.find(f=>f.id===e.target.value))}>
        <option value="">{t('업로드 파일 선택')}</option>
        {files.map(f=><option key={f.id} value={f.id}>{f.name} · {f.id.slice(0,5)}</option>)}
      </select></label>
      <label>{t('파일 업로드')} · 100 MiB<input type="file" onChange={e=>{
        const file=e.target.files?.[0];
        e.target.value='';
        if(file)act(async()=>{
          const body=new FormData();
          body.append('file',file);
          pick(await api('/files',body,'POST'));
        });
      }}/></label>
    </div>
    {showLibrary&&<details onToggle={e=>{if(e.currentTarget.open)act(async()=>setLibrary(await api('/imports/library')))}}><summary>{t('Server input volume')}</summary>
      {!library.length?<small>{t('No registered files')}</small>:library.map(name=>
        <button type="button" className="quiet" key={name} onClick={()=>act(async()=>pick(await api('/imports/library',{name},'POST')))}>{name}</button>
      )}
    </details>}
    {fileId&&<button type="button" className="quiet" onClick={()=>change(false)}>{t('취소')}</button>}
  </section>;
}
