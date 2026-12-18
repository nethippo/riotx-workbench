import test from 'node:test';
import assert from 'node:assert/strict';
import {jsonScope, suggestedMapping, sampleKey, scopeLabel} from '../src/jsonMapping.js';

const root={root:'object',columns:['$schema','serialNumber','bomFormat','components'],
  rows:[{serialNumber:'sample'}],nested:['components'],suggested_key:'serialNumber',suggested_command:'json.set'};

test('a whole document gets a field-derived key and selecting fields restores the field list',()=>{
  const doc=suggestedMapping(root,root,'document');
  assert.equal(jsonScope(doc),'document');
  assert.equal(doc.command,'json.set');
  assert.equal(sampleKey(doc,root),'sbom:sample');
  const selection=suggestedMapping(root,root,'records',doc.prefix);
  assert.equal(selection.json_whole,false);
  assert.equal(selection.command,'json.set');
  assert.deepEqual(selection.columns,['$schema','bomFormat','components']);
});

test('components use one key per full item and reset overwrite consent',()=>{
  const items={columns:['bom-ref','name'],rows:[{'bom-ref':'one'}],suggested_key:'bom-ref'};
  const cfg=suggestedMapping(root,items,'["components"]','sbom:');
  assert.equal(jsonScope(cfg),'["components"]');
  assert.equal(sampleKey(cfg,items),'sbom:component:one');
  assert.equal(cfg.json_whole,true);
  assert.equal(cfg.command,'json.set');
  assert.equal(cfg.allow_update,false);
  assert.equal(suggestedMapping(root,items,'["components"]','custom:').prefix,'custom:');
  assert.equal(scopeLabel(['a.b','items','x y']),'$["a.b"].items["x y"]');
});

test('array documents and documents without a key require an explicit fixed key',()=>{
  for(const preview of [{root:'array',suggested_key:'id'},{root:'object',suggested_key:null}]){
    const cfg=suggestedMapping(preview,preview,'document');
    assert.deepEqual(cfg.keys,[]);
    assert.equal(cfg.prefix,'');
  }
});

test('flat record mapping retains the hash default and numeric zero keys',()=>{
  const data={root:'array',suggested_key:'id',columns:['id','name'],rows:[{id:0}]};
  const cfg=suggestedMapping(data,data,'records');
  assert.equal(cfg.command,'hset');
  assert.equal(sampleKey(cfg,data),'record:0');
  assert.deepEqual(cfg.columns,['name']);
});

test('array key previews use the item count while the sample and literal strings stay intact',()=>{
  const cfg={prefix:'sbom:',keys:['components']};
  const data={rows:[{components:'[759]'}],array_lengths:{components:759},truncated:true};
  assert.equal(sampleKey(cfg,data),'sbom:759');
  assert.equal(data.rows[0].components,'[759]');
  assert.equal(sampleKey(cfg,{rows:[{components:[{id:1},{id:2}]}]}),'sbom:2');
  assert.equal(sampleKey(cfg,{array_lengths:{components:0},rows:[]}), 'sbom:0');
  assert.equal(sampleKey({...cfg,keys:['id','components']},
    {rows:[{id:'[42]',components:[]}]}),'sbom:[42]:0');
});

test('missing-key replacements only affect key previews and scope changes reset policies',()=>{
  const cfg={keys:['name','version'],prefix:'part:',json_missing:'fallback',json_fallback:'bom-ref'};
  const data={rows:[{name:'lib','bom-ref':0}]};
  assert.equal(sampleKey(cfg,data),'part:lib:0');
  assert.equal(sampleKey({...cfg,json_missing:'default',json_default:'none'},data),'part:lib:none');
  assert.equal(sampleKey({...cfg,json_missing:'error'},data),'part:lib:{version}');
  assert.equal(data.rows[0].version,undefined);
  const next=suggestedMapping(root,root,'document');
  assert.equal(next.json_duplicates,'error');
  assert.equal(next.json_missing,'error');
});
