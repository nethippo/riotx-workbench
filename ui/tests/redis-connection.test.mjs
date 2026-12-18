import test from 'node:test';
import assert from 'node:assert/strict';
import {connectionMode, modeLabels, verificationMessage} from '../src/redisConnection.js';
import {setLanguage} from '../src/i18n.js';

test('legacy connections follow the saved routing flag and explicit modes win',()=>{
  assert.equal(connectionMode({}),'proxy');
  assert.equal(connectionMode({connection_mode:'legacy',cluster:true}),'cluster');
  assert.equal(connectionMode({connection_mode:'proxy',cluster:true}),'proxy');
  assert.equal(connectionMode({connection_mode:'cluster',cluster:false}),'cluster');
});
test('product labels and checked counts distinguish test and save in both languages',()=>{
  const result={mode:'cluster',primaries:3,slots:16384};
  setLanguage('en');
  assert.deepEqual(modeLabels('redis'),{proxy:'Single endpoint (proxy endpoint)',cluster:'Cluster'});
  assert.deepEqual(modeLabels('enterprise'),{proxy:'Single endpoint',cluster:'OSS Cluster compatible'});
  assert.match(verificationMessage(result,false),/Primaries 3 · Slots 16,384/);
  assert.doesNotMatch(verificationMessage(result,false),/saved/);
  assert.match(verificationMessage({mode:'proxy',ping_only:true},true),/Only PING/);
  setLanguage('ko');
  assert.equal(modeLabels('redis').cluster,'클러스터');
  assert.match(verificationMessage(result,true),/저장 완료.*기본 노드 3 · 슬롯 16,384/);
});
