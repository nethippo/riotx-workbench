import React,{useEffect,useState} from 'react';
import {t as tr,message} from './i18n.js';
import {connectionMode,modeLabels} from './redisConnection.js';

export function EnterpriseFields({p,set}){
 const product=p.product||'redis',enterprise=product==='enterprise';
 const mode=connectionMode(p);
 const selectMode=value=>{
  set('connection_mode',value);
  set('cluster',value==='cluster');
 };
 const changeProduct=value=>{
  set('product',value);
  selectMode('proxy');
  set('deployment','standard');
  set('bloom_enabled',value==='enterprise');
  if(!['redis','enterprise'].includes(value))set('observe',false);
  if(['mysql','postgresql'].includes(value)){
   set('url','jdbc:'+value+'://:'+(value==='mysql'?'3306':'5432')+'/');
   set('connector',{tls:true});set('password','');
  }else if(['mysql','postgresql'].includes(product)){
   set('url','');set('connector',{});set('password','');
  }
 };
 return <section className="ingest-fields profile-product">
  <div className="profile-mode">
  <label>{tr('제품 유형')}<select value={product} onChange={e=>changeProduct(e.target.value)}>
   <option value="redis">Redis Open Source</option><option value="enterprise">Redis Enterprise Software</option>
   <option value="postgresql">PostgreSQL</option><option value="mysql">MySQL</option>
   <option value="mongodb">MongoDB</option><option value="databricks">Databricks</option><option value="snowflake">Snowflake</option>
  </select></label>
  {(product==='redis'||enterprise)&&
   <label>{tr('연결 방식')}<select value={mode} onChange={e=>selectMode(e.target.value)}>
    {Object.entries(modeLabels(product)).map(([value,label])=><option key={value} value={value}>{label}</option>)}
   </select></label>}
  </div>
  {(product==='redis'||enterprise)&&<>
   <p className="micro">{mode==='cluster'
    ?tr(enterprise?'이 DB에 OSS Cluster API가 활성화되어 있어야 합니다. DB 0과 각 노드의 프록시 연결을 검사합니다.':'시작 노드 주소를 입력하세요. DB 0과 모든 기본 노드의 연결을 검사합니다.')
    :tr(enterprise?'Redis Enterprise의 데이터베이스 엔드포인트로 연결합니다.':'단일 Redis 서버 또는 요청을 라우팅하는 프록시 주소를 입력하세요.')}</p>
   {enterprise&&<label>{tr('배포 형태')}<select value={p.deployment||'standard'} onChange={e=>{set('deployment',e.target.value);if(e.target.value==='active-active')set('bloom_enabled',false)}}>
    <option value="standard">Standard</option><option value="active-active">Active-Active</option>
   </select></label>}
   <label className="checkbox"><input type="checkbox" checked={p.bloom_enabled??enterprise} disabled={p.deployment==='active-active'} onChange={e=>set('bloom_enabled',e.target.checked)}/>{tr('Bloom 사전 검사 사용')}</label>
   {p.bloom_enabled&&<p className="micro">{tr('Bloom 명령을 사용할 수 없으면 키 존재 여부를 직접 확인합니다.')}</p>}
  </>}
  {product==='mongodb'&&<p className="micro">{tr('mongodb:// 또는 mongodb+srv:// URL을 입력하세요. 인증 정보는 별도 필드에 입력합니다.')}</p>}
 </section>
}

export function IngestJobFields({j,set}){
 const ingest=j.ingest||{},[filter,FILTER]=useState(()=>JSON.stringify(ingest.filter||{},null,2));
 const patch=(k,v)=>set('ingest',{...ingest,[k]:v});
 return <section className="ingest-fields"><h3>{tr('중복 처리')}</h3><label>{tr('기존 키 정책')}<select value={j.duplicate_policy||'off'} onChange={e=>{set('duplicate_policy',e.target.value)}}>{j.kind!=='mongo-import'&&j.engine!=='managed'&&<option value="off">{tr('기존 RIOTX 실행 · 키별 감사 없음')}</option>}<option value="observe">{tr('소스 기준 갱신 · 중복 관찰')}</option><option value="skip">{tr('기존 키 유지 · 일괄 전용')}</option></select></label><p className="micro">{tr('Bloom 양성은 실제 키로 재확인합니다. LIVE는 갱신을 계속하며 기존 키 유지 정책을 사용할 수 없습니다. 관리형 Redis 복제는 struct를 끄고 DUMP/RESTORE를 사용합니다.')}</p>{j.kind==='mongo-import'&&<><h3>{tr('MongoDB 일괄 가져오기')}</h3><div className="form-grid"><label>{tr('데이터베이스')}<input required value={ingest.database||''} onChange={e=>patch('database',e.target.value)}/></label><label>{tr('컬렉션')}<input required value={ingest.collection||''} onChange={e=>patch('collection',e.target.value)}/></label><label>{tr('Redis 키 접두사')}<input value={ingest.key_prefix||''} placeholder="mongo:db:collection:" onChange={e=>patch('key_prefix',e.target.value)}/></label><label>{tr('저장 형식')}<select value={ingest.storage||'json'} onChange={e=>patch('storage',e.target.value)}><option value="json">Redis JSON</option><option value="string">JSON String</option></select></label><label>{tr('BSON 변환')}<select value={ingest.bson_mode||'canonical'} onChange={e=>patch('bson_mode',e.target.value)}><option value="canonical">Canonical Extended JSON</option><option value="relaxed">Relaxed Extended JSON</option></select></label><label>{tr('문서 TTL · 초, 0은 만료 없음')}<input type="number" min="0" value={ingest.ttl_seconds||0} onChange={e=>patch('ttl_seconds',Number(e.target.value))}/></label></div><label>{tr('조회 필터 JSON')}<textarea value={filter} rows={4} onChange={e=>{FILTER(e.target.value);try{const parsed=JSON.parse(e.target.value);set('ingest',{...ingest,filter:parsed,filter_invalid:false})}catch{patch('filter_invalid',true)}}}/></label>{ingest.filter_invalid&&<p role="alert" className="warning-note">{tr('필터 JSON을 확인하세요')}</p>}<label>{tr('가져올 필드 · 쉼표 구분, 비워두면 전체')}<input value={(ingest.fields||[]).join(',')} onChange={e=>patch('fields',e.target.value.split(',').map(x=>x.trim()).filter(Boolean))}/></label><p className="warning-note">{tr('일괄 읽기는 동일 시점 스냅샷을 보장하지 않습니다. 실행 중 원본 변경을 제한하세요. 재개에는 동일한 BSON 타입의 _id 정렬을 사용합니다.')}</p></>}</section>
}

export function IngestDefaults({api,act,initial}){
 const [v,V]=useState(initial||{}),[saved,SAVED]=useState(false);const set=(k,x)=>{V(s=>({...s,[k]:x}));SAVED(false)};
 useEffect(()=>{if(!initial)api('/ingest/defaults').then(V)},[]);
 return <section className="ingest-fields"><h3>{tr('가져오기와 중복 검사 기본값')}</h3><label className="checkbox"><input type="checkbox" checked={v.bloom_enabled!==false} onChange={e=>set('bloom_enabled',e.target.checked)}/>{tr('Bloom 사전 검사 사용')}</label><div className="form-grid">{[['bloom_capacity','예상 고유 키 수',100,100000000,100],['bloom_error_rate','오탐률',0.000001,0.1,0.001],['chunk_mib','분할 파일 목표 · MiB',1,64,1],['max_document_mib','단일 문서·키 최대 · MiB',1,64,1],['retention_days','감사 기록 보존 · 일',1,90,1]].map(([k,label,min,max,step])=><label key={k}>{tr(label)}<input type="number" min={min} max={max} step={step} value={v[k]??''} onChange={e=>set(k,Number(e.target.value))}/></label>)}</div><label className="checkbox"><input type="checkbox" checked={!!v.record_key_names} onChange={e=>set('record_key_names',e.target.checked)}/>{tr('감사 기록에 키 이름 보관')}</label><p className="micro">{tr('키 이름은 암호화해 저장하며 타깃 프로필의 키 마스킹이 꺼져 있어야 원문을 기록합니다. 이미 실행한 작업의 설정은 바뀌지 않습니다.')}</p><button className="outline" onClick={()=>act(async()=>{await api('/ingest/defaults',v,'PUT');SAVED(true)})}>{tr('가져오기 기본값 저장')}</button>{saved&&<span role="status">{tr('저장됨')}</span>}</section>
}

const OUTCOMES={created:'신규 생성',updated:'갱신',skipped:'건너뜀',deleted:'삭제 반영',error:'실패',unknown:'결과 불명',pending:'처리 중'};
export function AuditDashboard({run,api,act,onEvent,busy}){
 const [summary,S]=useState(null),[page,P]=useState({items:[]}),[after,A]=useState(0),[history,H]=useState([]),[error,E]=useState('');
 useEffect(()=>{A(0);H([]);S(null);P({items:[]})},[run?.id]);
 useEffect(()=>{if(!run)return;let live=true;const load=async()=>{try{const [x,y]=await Promise.all([api('/runs/'+run.id+'/audit/summary'),api('/runs/'+run.id+'/audit/keys?after='+after)]);if(live){S(x);P(y);E('')}}catch(e){if(live)E(e.message)}};load();const timer=setInterval(load,2000);return()=>{live=false;clearInterval(timer)}},[run?.id,after]);
 if(!run||run.engine!=='workbench-managed'&&!summary?.available)return null;
 return <section className="audit-dashboard" aria-label={tr('중복 키 대시보드')}><div className="section-title"><h2>{tr('중복 키 대시보드')}</h2><small>{tr(summary?.status?.bloom_state==='off'?'Bloom 꺼짐':summary?.status?.bloom_state==='confirmed'?'Bloom 사용 확인':summary?.status?.bloom_state==='fallback'?'Bloom 대체 방식':'Bloom 기본 가정')} · {summary?.status?.phase}</small></div><div className="audit-counters">{[['unique_duplicate_keys','중복 고유 키'],['duplicate_events','중복 확인 횟수'],['created','신규 생성'],['updated','갱신'],['skipped','건너뜀'],['unknown','결과 불명']].map(([k,label])=><div key={k}><span>{tr(label)}</span><b>{summary?.[k]||0}</b></div>)}</div>{summary?.status?.coverage==='live-best-effort'&&<p className="warning-note">{tr('LIVE 이벤트는 Pub/Sub 기반 최선 노력 관측입니다. 연결 단절 시 누락될 수 있습니다.')}</p>}<p className="micro">{tr('고유 키 수와 처리 횟수는 다릅니다. 중복은 값 동일 여부가 아니라 확인 시점의 키 존재를 의미합니다. 키 이름은 보존 기간과 마스킹 설정을 따릅니다.')}</p>{error&&<p role="alert">{message(error)}</p>}<div className="audit-table"><table><thead><tr>{['키 이름','확인 횟수','처리','로그'].map(x=><th key={x}>{tr(x)}</th>)}</tr></thead><tbody>{page.items.map(e=><tr key={e.key_hash}><td><code>{e.key}</code></td><td>{e.hits}</td><td>{tr(OUTCOMES[e.outcome]||e.outcome)}</td><td><button className="quiet" onClick={()=>onEvent(e.id)}>{tr('이벤트 보기')}</button></td></tr>)}</tbody></table></div>{!page.items.length&&<p className="micro">{tr('확인된 중복 키가 없습니다.')}</p>}<div className="endpoint-actions"><button className="quiet" disabled={!history.length} onClick={()=>{A(history.at(-1));H(h=>h.slice(0,-1))}}>{tr('이전')}</button><button className="quiet" disabled={!page.next_cursor} onClick={()=>{H(h=>[...h,after]);A(page.next_cursor)}}>{tr('다음')}</button><button className="quiet" onClick={()=>onEvent(null)}>{tr('최근 처리 이벤트')}</button>{run.snapshot?.kind==='mongo-import'&&['FAILED','CANCELLED','UNKNOWN'].includes(run.status)&&<button disabled={busy} onClick={()=>act(()=>api('/runs/'+run.id+'/resume',{},'POST'))}>{tr('체크포인트에서 재개')}</button>}</div>{summary?.status?.records_read!=null&&<p className="micro">{tr('읽은 문서')} {summary.status.records_read} · {tr('완료한 파일')} {summary.status.chunks_complete||0}/{summary.status.chunks||0} · {tr('임시 파일 바이트')} {summary.status.staging_bytes||0}</p>}</section>
}

export function AuditLog({run,eventId,api,onBack}){
 const [items,I]=useState([]),[error,E]=useState('');
 useEffect(()=>{I([]);E('');if(!run)return;let current=true;api('/runs/'+run.id+'/audit/events'+(eventId?'?event_id='+encodeURIComponent(eventId):'?latest=true')).then(x=>{if(current)I(x.items)}).catch(e=>{if(current)E(e.message)});return()=>{current=false}},[run?.id,eventId]);
 return <div className="panel"><h2>{tr('처리 이벤트 로그')}</h2><button className="quiet" onClick={onBack}>{tr('프로세스 로그로 돌아가기')}</button>{error&&<p role="alert">{message(error)}</p>}{!items.length&&<p className="micro">{tr('이벤트가 없거나 보존 기간이 지났습니다.')}</p>}{items.map(e=><article className="audit-event" key={e.id}><b>{tr(OUTCOMES[e.outcome]||e.outcome)}</b><time>{new Date(e.time).toLocaleString()}</time><code>{e.key}</code><dl><dt>Event ID</dt><dd>{e.id}</dd><dt>{tr('판단 근거')}</dt><dd>{e.evidence}</dd><dt>{tr('단계')}</dt><dd>{e.phase}</dd><dt>Bloom</dt><dd>{String(e.bloom)}</dd></dl>{e.error_type&&<p>{e.error_type}</p>}</article>)}</div>
}
