import test from 'node:test';
import assert from 'node:assert/strict';
import {comparisonStatus,comparisonProcessStatus} from '../src/comparison.js';
import {setLanguage} from '../src/i18n.js';
const storage={setItem(){}};
test('comparison verdicts are localized independently of process lifecycle',()=>{
 for(const [lang,same,different,error]of [['ko','소스 기준 일치','다름','비교 오류'],['en','Source keys match','Different','Comparison error']]){
  setLanguage(lang,storage);
  assert.equal(comparisonStatus({status:'SUCCEEDED',comparison_result:{status:'SAME'}}).label,same);
  const r={status:'FAILED',comparison_result:{status:'DIFFERENT'}};
  assert.equal(comparisonStatus(r).label,different);assert.equal(comparisonStatus(r).tone,'different');assert.equal(r.status,'FAILED');
  assert.equal(comparisonStatus({status:'FAILED'}).label,error);
 }
 setLanguage('ko',storage);
});
test('success without evidence, cancellation and empty scope do not claim same',()=>{
 setLanguage('en',storage);
 assert.equal(comparisonStatus({status:'SUCCEEDED'}).label,'Undetermined');
 assert.equal(comparisonStatus({status:'CANCELLED',comparison_result:{status:'SAME'}}).label,'Comparison cancelled');
 assert.equal(comparisonStatus({status:'SUCCEEDED',comparison_result:{status:'EMPTY'}}).label,'No source keys to compare');
 assert.equal(comparisonProcessStatus({status:'FAILED',comparison_result:{status:'DIFFERENT'}}),'Comparison completed');
 assert.equal(comparisonProcessStatus({status:'FAILED'}),'Execution error');
 setLanguage('ko',storage);
});

test('both directions, extra keys, empty and incomplete outcomes retain their scope',()=>{
 setLanguage('en',storage);
 const status=(source,status,count,scanned)=>comparisonStatus({status:'SUCCEEDED',comparison_result:{
  status:source,target_check:{status,count,scanned}
 }});
 assert.equal(status('SAME','COMPLETE',0,3).label,'Match in both directions');
 assert.equal(status('SAME','COMPLETE',1,4).tone,'different');
 assert.match(status('SAME','COMPLETE',1,4).detail,/1/);
 assert.equal(status('EMPTY','COMPLETE',0,0).label,'No keys in either scope');
 assert.equal(status('SAME','INCOMPLETE',0,0).detail,'Reverse check incomplete');
 assert.equal(comparisonStatus({status:'SUCCEEDED',comparison_result:{status:'SAME'}}).detail,'Target-only keys not checked');
 setLanguage('ko',storage);
});
