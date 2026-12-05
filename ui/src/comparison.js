import {t} from './i18n.js';
const RESULT={SAME:'같음',DIFFERENT:'다름',EMPTY:'비교 대상 없음',ERROR:'비교 오류',UNDETERMINED:'판정 불가',INCOMPLETE:'비교 미완료'};
export function comparisonStatus(run){
 const active={QUEUED:'대기 중',STARTING:'시작 중',RUNNING:'비교 중',CANCELLING:'종료 중',CANCELLED:'비교 취소됨',UNKNOWN:'비교 미완료'};
 if(!run)return {label:t('미실행'),tone:'idle'};
 if(active[run.status])return {label:t(active[run.status]),tone:run.status.toLowerCase()};
 const result=run.comparison_result?.status||(run.status==='FAILED'?'ERROR':'UNDETERMINED');
 return {label:t(RESULT[result]||'판정 불가'),tone:({SAME:'same',DIFFERENT:'different',ERROR:'comparison-error'})[result]||'undetermined'};
}

export function comparisonProcessStatus(run){
 if(!run)return t('미실행');
 if(run.status==='FAILED')return t(run.comparison_result?.status==='DIFFERENT'?'비교 완료':'실행 오류');
 if(run.status==='SUCCEEDED')return t('비교 완료');
 return comparisonStatus(run).label;
}
