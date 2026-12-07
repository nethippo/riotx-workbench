import {t} from './i18n.js';

const RESULT={SAME:'소스 기준 일치',DIFFERENT:'다름',EMPTY:'비교할 소스 키 없음',ERROR:'비교 오류',UNDETERMINED:'판정 불가',INCOMPLETE:'비교 미완료'};
const ACTIVE={QUEUED:'대기 중',STARTING:'시작 중',RUNNING:'비교 중',CANCELLING:'종료 중',CANCELLED:'비교 취소됨',UNKNOWN:'비교 미완료'};

export function comparisonStatus(run){
 if(!run)return {label:t('미실행'),tone:'idle'};
 if(ACTIVE[run.status])return {label:t(ACTIVE[run.status]),tone:run.status.toLowerCase()};
 const result=run.comparison_result;
 const status=result?.status||(run.status==='FAILED'?'ERROR':'UNDETERMINED');
 const reverse=result?.target_check;
 const label=t(RESULT[status]||'판정 불가');
 const tone=({SAME:'same',DIFFERENT:'different',ERROR:'comparison-error'})[status]||'undetermined';
 if(!['SAME','DIFFERENT','EMPTY'].includes(status))return {label,tone};
 if(!reverse)return {label,tone,detail:t('타깃 전용 키 미확인')};
 if(reverse.status!=='COMPLETE')return {label,detail:t(reverse.status==='UNSUPPORTED'?'역방향 검사 불가':'역방향 검사 미완료'),tone:status==='DIFFERENT'?tone:'undetermined'};
 if(reverse.count || reverse.outside_source_type){
  const count=t('타깃 전용 키 {n}개').replace('{n}',reverse.count);
  const type=reverse.outside_source_type?t('타입 범위 차이 {n}개').replace('{n}',reverse.outside_source_type):'';
  const missing=result.counts?.MISSING;
  const summary=missing>0 && missing===result.different?t('타깃에 누락 {n}개').replace('{n}',missing):label;
  return {label:summary,detail:[count,type].filter(Boolean).join(' · '),tone:'different'};
 }
 if(status==='EMPTY' && reverse.scanned===0)return {label:t('양쪽 범위에 키 없음'),tone:'undetermined'};
 if(status==='SAME' && reverse.scanned>0)return {label:t('양방향 일치'),tone:'same'};
 if(status==='SAME'||status==='EMPTY')return {label,detail:t('양방향 판정 불가'),tone:'undetermined'};
 return {label,tone,detail:t('타깃 전용 키 {n}개').replace('{n}',0)};
}

export function comparisonProcessStatus(run){
 if(!run)return t('미실행');
 if(run.status==='FAILED')return t(run.comparison_result?.status==='DIFFERENT'?'비교 완료':'실행 오류');
 if(run.status==='SUCCEEDED')return t('비교 완료');
 return comparisonStatus(run).label;
}
