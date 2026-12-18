import test from 'node:test';
import assert from 'node:assert/strict';
import {csvDefaults,chooseColumn,csvChoice,recommendedTypes,csvOutputName,typeFor} from '../src/csvMapping.js';
import {keyTemplate,sampleKey} from '../src/jsonMapping.js';

const cols=[
  {index:1,name:'Name',field:'Name',number_field:'column_index_1',by_name:true,suggested_type:'string'},
  {index:2,name:'Item label',field:'Item label',number_field:'column_index_2',by_name:false,suggested_type:'string'},
  {index:3,name:'Count',field:'Count',number_field:'column_index_3',by_name:true,suggested_type:'integer'}
];
const data={csv_columns:cols,rows:[{'#1':'apple','#2':'Redis','#3':'17'}]};
const cfg={...csvDefaults('csv'),keys:[],columns:['#1','#2','#3'],value:'',prefix:'items:',row_in_key:true};

test('numbered columns and types default to new CSV jobs only',()=>{
  assert.equal(cfg.csv_indexed,true);
  assert.equal(csvDefaults('csv',true).csv_indexed,false);
  for(const mode of ['json','jsonl','sqlite','stream_file'])assert.equal(csvDefaults(mode).csv_indexed,false);
  assert.equal(typeFor(cfg,'#3'),'string');
  assert.deepEqual(recommendedTypes(cfg,cols),{'#3':'integer'});
});

test('the position, the cell and the input name are distinct',()=>{
  let c={...cfg,...chooseColumn(cfg,'keys',cols[1],'both')};
  assert.equal(csvChoice(c.keys,cols[1]),'both');
  assert.equal(sampleKey(c,data),'items:2:Redis:1');
  assert.equal(keyTemplate(c),'items:{@2}:{#2}:{row}');
  c={...c,...chooseColumn(c,'keys',cols[0],'name')};
  assert.equal(sampleKey(c,data),'items:2:Redis:apple:1');
  assert.equal(csvChoice(c.keys,cols[0]),'name');
  c={...c,...chooseColumn(c,'keys',cols[1],'number')};
  assert.equal(sampleKey(c,data),'items:2:apple:1');
  c={...c,...chooseColumn(c,'keys',cols[1],'position')};
  assert.equal(sampleKey(c,data),'items:Redis:apple:1');
  assert.equal(csvOutputName(data,'@2'),'column_index_2');
  assert.equal(csvOutputName(data,'#2'),'Item label');
  assert.deepEqual(cfg.keys,[]);
});

test('type follows the cell, and removing a cell clears obsolete type and SET references',()=>{
  let c={...cfg,csv_types:{'#3':'integer'},value:'#3'};
  c={...c,...chooseColumn(c,'columns',cols[2],'name')};
  assert.equal(typeFor(c,'Count'),'integer');
  assert.deepEqual(c.columns,['#1','#2','Count']);
  assert.equal(c.value,'');
  c={...c,...chooseColumn(c,'columns',cols[2],'number')};
  assert.deepEqual(c.csv_types,{});
  assert.deepEqual(c.columns,['#1','#2','@3']);
  assert.deepEqual(recommendedTypes(c,cols),{});
  c={...c,...chooseColumn(c,'columns',cols[2],'off')};
  assert.deepEqual(c.columns,['#1','#2']);
});
