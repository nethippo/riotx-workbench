import test from 'node:test';
import assert from 'node:assert/strict';
import {fieldBranches,fieldForPath,fieldLabel,isArrayField,keyTemplate,moveField,sameField,sampleKey,scopeLabel} from '../src/jsonMapping.js';

const data={field_tree:[
  {path:['customer.id'],types:['string'],example:'literal'},
  {path:['customer'],types:['object']},
  {path:['customer','id'],types:['integer'],example:'0'},
  {path:['customer','region'],types:['string'],example:'kr'},
  {path:['customer','tags'],types:['array'],example:'2'},
  {path:['customer','tags',0],types:['object']},
  {path:['customer','tags',0,'a.b'],types:['string'],example:'tag'}
],rows:[{customer:'{3}'}],truncated:true};

test('tree filters retain ancestor branches without modifying the source',()=>{
  const [root]=fieldBranches(data.field_tree,'a.b');
  assert.equal(root.children.length,1);
  assert.deepEqual(root.children[0].children[0].children[0].path,['customer','tags',0,'a.b']);
  assert.equal(fieldBranches(data.field_tree).length,2);
  assert.equal(fieldBranches(data.field_tree,'unmatched').length,0);
  assert.equal(data.field_tree.some(n=>'children' in n),false);
  assert.equal(fieldForPath(['customer.id']),'customer.id');
  assert.equal(sameField('customer.id',['customer','id']),false);
  assert.equal(sameField(['customer','id'],['customer','id']),true);
});

test('literal names, nested fields, arrays and row numbers form ordered namespaces',()=>{
  const cfg={prefix:'users:',keys:['customer.id',['customer','id'],['customer','region'],['customer','tags',0,'a.b']],row_in_key:true};
  assert.equal(sampleKey(cfg,data),'users:literal:0:kr:tag:1');
  assert.equal(keyTemplate(cfg),'users:{$["customer.id"]}:{$.customer.id}:{$.customer.region}:{$.customer.tags[0]["a.b"]}:{row}');
  assert.equal(isArrayField(data,['customer','tags']),true);
  assert.equal(sampleKey({...cfg,keys:[['customer','tags']]},data),'users:2:1');
  const reordered=moveField(cfg.keys,2,-1);
  assert.equal(sampleKey({...cfg,keys:reordered},data),'users:literal:kr:0:tag:1');
  assert.equal(sampleKey(cfg,data),'users:literal:0:kr:tag:1');
  assert.equal(scopeLabel(['a',0,'0','id']),'$.a[0]["0"].id');
  assert.equal(fieldLabel('customer.id'),'$["customer.id"]');
});

test('fallback paths work when an object or array item is missing',()=>{
  const cfg={prefix:'x:',keys:[['tags',2,'value']],json_missing:'fallback',json_fallback:['customer','id']};
  assert.equal(sampleKey(cfg,data),'x:0');
  assert.equal(sampleKey(cfg,{rows:[{tags:[{},{},{value:'ok'}]}]}),'x:ok');
  assert.equal(sampleKey(cfg,{rows:[{tags:{2:{value:'no'}},customer:{id:1}}]}),'x:1');
  assert.equal(sampleKey({...cfg,json_missing:'error'},data),'x:{$.tags[2].value}');
});
