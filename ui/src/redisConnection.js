import {t} from './i18n.js';

export function connectionMode(profile) {
  if (['proxy','cluster'].includes(profile.connection_mode)) return profile.connection_mode;
  return profile.cluster ? 'cluster' : 'proxy';
}

export function modeLabels(product) {
  return product === 'enterprise'
    ? {proxy:t('단일 엔드포인트'),cluster:'OSS Cluster compatible'}
    : {proxy:t('단일 엔드포인트 (프록시 포함)'),cluster:t('클러스터')};
}

export function verificationMessage(result, saved) {
  const summary = saved ? t('Redis PING 성공. 연결을 저장했습니다.') : t('Redis PING 성공.');
  if (result?.mode === 'cluster') {
    return [t(saved?'클러스터 확인 및 저장 완료':'클러스터 확인 완료'),t('기본 노드')+' '+result.primaries,t('슬롯')+' '+result.slots.toLocaleString('en-US')].join(' · ');
  }
  return result?.ping_only ? summary+' '+t('클러스터 정보를 조회할 수 없어 PING만 확인했습니다.') : summary;
}
