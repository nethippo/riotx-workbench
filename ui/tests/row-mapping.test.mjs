import test from 'node:test';
import assert from 'node:assert/strict';
import {rowSettings, availableRowField, keyTemplate, sampleKey, suggestedMapping} from '../src/jsonMapping.js';

test('only new CSV, JSON and JSON Lines jobs start with row keys',()=>{
  for(const mode of ['csv','json','jsonl']){
    assert.deepEqual(rowSettings(mode),{row_in_key:true,row_in_value:false,row_field:'row'});
    assert.equal(rowSettings(mode,{id:'saved'}).row_in_key,false);
  }
  for(const mode of ['sqlite','jdbc','stream_file','redis','redis_stream','rdb']){
    assert.equal(rowSettings(mode).row_in_key,false);
  }
});

test('row keys retain all flat fields, support compound keys and preserve the actual row column',()=>{
  const data={root:'array',suggested_key:'id',columns:['id','row','name'],rows:[{id:0,row:'north'}]};
  const c={...rowSettings('json'),...suggestedMapping(data,data,'records','record:',true)};
  assert.deepEqual(c.keys,[]);
  assert.deepEqual(c.columns,data.columns);
  assert.equal(keyTemplate(c),'record:{row}');
  assert.equal(sampleKey(c,data),'record:1');
  c.keys=['id','row'];
  assert.equal(keyTemplate(c),'record:{id}:{field:row}:{row}');
  assert.equal(sampleKey(c,data),'record:0:north:1');
  assert.equal(sampleKey(c,{...data,row_numbers:[3]}),'record:0:north:3');
  c.row_in_key=false;
  assert.equal(sampleKey(c,data),'record:0:north');
  assert.equal(availableRowField(data.columns),'row_2');
  assert.equal(availableRowField(['row','row_2']),'row_3');
  assert.equal(availableRowField(data.columns,'position'),'position');
});

test('array scopes and single documents support generated row keys',()=>{
  const root={root:'object',columns:['bomFormat','serialNumber','components']};
  const data={columns:['bom-ref'],suggested_key:'bom-ref'};
  const result=suggestedMapping(root,data,'["components"]','record:',true);
  assert.equal(result.prefix,'sbom:component:');
  assert.deepEqual(result.keys,[]);
  assert.equal(result.json_whole,true);
  const array=suggestedMapping({root:'array'},data,'document','record:',true);
  assert.equal(array.prefix,'record:');
  assert.deepEqual(array.keys,[]);
});
