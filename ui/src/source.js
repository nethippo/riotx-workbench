import {t} from './i18n.js';
const REDIS_SOURCES = new Set(['pubsub','replicate','compare','stats','file-export','db-export','stream-export']);
export function sourceContext(job, state) {
  if(['databricks-import','snowflake-import'].includes(job?.kind)){const profile=state.profiles.find(p=>p.id===job.source_id);return {profile,name:profile?.name||t('로컬 생성 데이터 검증 · 외부 연결 없음'),label:t('소스 행 수'),telemetry:{keys:null,complete:false,scope:t('소스 행 수는 관측될 때만 표시합니다')}}}
  if(job?.kind==='mongo-import'){const profile=state.profiles.find(p=>p.id===job.source_id),run=[...state.runs].reverse().find(r=>r.job_id===job.id);return {profile,name:profile?.name||t('입력 데이터'),label:t('소스 문서 수'),telemetry:{keys:run?.audit_status?.source_documents,complete:run?.audit_status?.source_documents!=null,updated_at:run?.started_at,scope:t('실행 시작 시 조회 범위 문서 수')}}}
  if(['jdbc','redis_stream'].includes(job?.source_mode)){
    const profile=state.profiles.find(p=>p.id===job.source_id);
    const run=[...(state.runs||[])].reverse().find(r=>r.job_id===job.id&&r.snapshot?.revision===job.revision);
    const keys=run?.import_status?.records;
    return {profile,name:[profile?.name,job.import_config.table||job.import_config.stream].filter(Boolean).join(' / '),label:t(job.source_mode==='jdbc'?'소스 행 수':'Input events'),
      telemetry:{keys,complete:keys!=null,scope:t('소스 행 수는 관측될 때만 표시합니다'),updated_at:run?.started_at}};
  }
  if (job?.kind === 'file-import'||['rdb','sqlite','stream_file'].includes(job?.source_mode)) {
    const file = state.files.find(f=>f.id===job.file_id), status=job.source_status||{};
    return {profile:null, name:file?.name||t('입력 파일 미선택'), label:t(({rdb:'소스 키 수',sqlite:'소스 행 수',stream_file:'Input events'})[job.source_mode]||'소스 입력 레코드 수'),
      telemetry:{keys:status.records,complete:status.stable&&!status.error,updated_at:status.checked_at,
        scope:t('입력 원본 레코드 · 쓰기 후 키 수와 다를 수 있음')},file,status};
  }
  const profile=REDIS_SOURCES.has(job?.kind)||['redis','redis_stream'].includes(job?.source_mode)?state.profiles.find(p=>p.id===job.source_id):null;
  return {profile,name:profile?.name||t('입력 데이터'),label:profile?t('소스 키 수'):t('소스 생성 수'),
    telemetry:profile?state.telemetry[profile.id]||{}:{keys:job?.kind==='gen'?job.options?.count:null,
      complete:job?.kind==='gen',updated_at:state.time,scope:t('작업에 정의된 입력')}};
}
