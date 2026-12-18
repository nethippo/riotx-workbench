import test from 'node:test';
import assert from 'node:assert/strict';
import {dbDefaults,dbMapping,dbTemplate,changeTable,changeValues} from '../src/dbMapping.js';

const meta={keys:['PlaylistId','TrackId'],columns:['TrackId','PlaylistId','Active','Price'],
  suggested_types:{PlaylistId:'integer',TrackId:'integer',Active:'boolean',Price:'string'}};
const initial={...dbDefaults,prefix:'record:'};
const table=changeTable(initial,'public','PlaylistTrack','chinook');
const mapping={...table,...dbMapping(table,meta,'chinook')};

test('use the original table name and declared primary key order',()=>{
  assert.equal(dbTemplate(mapping),'db:PlaylistTrack:#{PlaylistId}:#{TrackId}');
  assert.deepEqual(mapping.columns,['Active','Price']);
  assert.deepEqual(mapping.db_types,{Active:'boolean',Price:'string'});
  assert.equal(mapping.db_name,'chinook');
});
test('manual changes survive another preview, including legacy untyped jobs',()=>{
  const edited={...mapping,prefix:'kept:',keys:['TrackId'],db_types:{Active:'string'}};
  assert.deepEqual({...edited,...dbMapping(edited,meta,'chinook')},edited);
  assert.deepEqual(dbMapping({...edited,db_types:{}},meta,'chinook').db_types,{});
  assert.equal(changeTable(edited,'public','Item').prefix,'kept:');
});
test('clear obsolete mappings and update only the default prefix on table change',()=>{
  const changed=changeTable({...mapping,start:10,value:'Price',allow_update:true},'public','Item');
  assert.equal(changed.prefix,'db:Item:');
  assert.deepEqual([changed.keys,changed.columns,changed.db_types,changed.value,changed.allow_update,changed.start],
    [[],[],{},'',false,null]);
  assert.equal(changeTable(changed,'','','postgres').db_name,'postgres');
});
test('only selected values get types and removing the single SET field clears it',()=>{
  const c={...mapping,value:'Price',db_types:{Active:'string'}};
  assert.deepEqual(changeValues(c,meta,['Active','TrackId']),{
    columns:['Active','TrackId'],db_types:{Active:'string',TrackId:'integer'},value:''});
});
test('a missing primary key requires an explicit key and a key-only table still has values',()=>{
  assert.deepEqual(dbMapping(table,{...meta,keys:[]},'chinook').keys,[]);
  const pair=dbMapping(table,{...meta,columns:meta.keys},'chinook');
  assert.deepEqual(pair.columns,meta.keys);
  assert.deepEqual(pair.db_types,{PlaylistId:'integer',TrackId:'integer'});
});
