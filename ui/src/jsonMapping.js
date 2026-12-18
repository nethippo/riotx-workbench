import {csvKeyPart} from './csvMapping.js';

// A path is an array of literal names, so "a.b" and ["a","b"] stay distinct.
export const keyDefaults = {json_duplicates:'error',json_missing:'error',json_default:'',json_fallback:''};
export const jsonDefaults = {...keyDefaults,json_document:false, json_whole:false, json_path:[]};
export const isJSON = mode => mode==='json'||mode==='jsonl';
export const supportsRows = mode => mode==='csv'||isJSON(mode);
export const rowDefaults = {row_in_key:false,row_in_value:false,row_field:'row'};
export const rowSettings = (mode,existing) => ({...rowDefaults,row_in_key:!existing&&supportsRows(mode)});
export function availableRowField(columns, preferred='row') {
  if(!columns.includes(preferred))return preferred;
  let i=2;
  while(columns.includes('row_'+i))i++;
  return 'row_'+i;
}
export const jsonScope = c => c.json_document?'document':c.json_path?.length?JSON.stringify(c.json_path):'records';

export function suggestedMapping(root, preview, scope, prefix='record:', rowInKey=false) {
  const document=scope==='document';
  const path=document||scope==='records'?[]:JSON.parse(scope);
  const id=document&&root.root==='array'?null:preview.suggested_key;
  const keys=id&&!rowInKey?[id]:[];
  const nested=preview.nested?.length>0;
  const whole=document||path.length>0||(nested&&root.root!=='object');
  const all=preview.columns||[];
  const values=all.filter(k=>!keys.includes(k));
  const isBom=root.columns?.includes('bomFormat')&&root.columns.includes('serialNumber');
  if(isBom&&['record:','sbom:','sbom:component:'].includes(prefix)){
    prefix=path.length===1&&path[0]==='components'?'sbom:component:':'sbom:';
  }
  if(document&&!id&&!rowInKey)prefix='';
  return {...keyDefaults,json_document:document,json_path:path,json_whole:whole&&!document,
    command:whole?'json.set':preview.suggested_command||'hset',prefix,
    keys,columns:whole?[]:(values.length?values:all).slice(0,256),value:'',allow_update:false};
}

export function scopeLabel(path) {
  return path.reduce((s,part)=>s+(typeof part==='string'&&/^[A-Za-z_]\w*$/.test(part)?'.'+part:'['+JSON.stringify(part)+']'),'$');
}

export const fieldId=field=>JSON.stringify(field);
export const sameField=(a,b)=>fieldId(a)===fieldId(b);
export const fieldForPath=path=>path.length===1?path[0]:path;
export const fieldLabel=field=>Array.isArray(field)?scopeLabel(field):
  /[.\[\]]/.test(field)||!field?scopeLabel([field]):field;
export const isKeyField=node=>node.types.some(type=>['string','integer','array','null'].includes(type));
export const treeNode=(data,k)=>data?.field_tree?.find(n=>sameField(fieldForPath(n.path),k));
export const isArrayField=(data,k)=>treeNode(data,k)?.types.includes('array')||
  (typeof k==='string'&&Object.hasOwn(data?.array_lengths||{},k));

export function fieldBranches(nodes,query='') {
  const root={children:[]}, index=new Map();
  const filter=query.trim().toLowerCase();
  for(const node of nodes){
    const id=fieldId(node.path);
    index.set(id,{...node,id,children:[],match:!filter||scopeLabel(node.path).toLowerCase().includes(filter)});
  }
  for(const node of index.values()){
    const parent=index.get(fieldId(node.path.slice(0,-1)))||root;
    parent.children.push(node);
  }
  function visible(list){
    return list.filter(node=>{
      node.children=visible(node.children);
      return node.match||node.children.length;
    });
  }
  return visible(root.children);
}

export function moveField(keys,index,delta){
  const next=keys.slice();
  if(index>=0&&index<keys.length&&index+delta>=0&&index+delta<keys.length)
    next.splice(index+delta,0,...next.splice(index,1));
  return next;
}

export function keyTemplate(c) {
  const parts=c.keys.map(k=>k==='row'?'{field:row}':'{'+fieldLabel(k)+'}');
  if(c.row_in_key)parts.push('{row}');
  return c.prefix+parts.join(':');
}

export function sampleKey(c, data) {
  const row=data?.rows?.[0];
  const number=data?.field_tree?1:data?.row_numbers?.[0]??1;
  const part=k=>{
    if(c.csv_indexed&&data?.csv_columns)return csvKeyPart(data,k,row);
    const node=treeNode(data,k);
    if(node)return node.example;
    if(!Array.isArray(k)&&number===1&&Object.hasOwn(data?.array_lengths||{},k))return data.array_lengths[k];
    let value=row;
    for(const part of Array.isArray(k)?k:[k]){
      if(!value||typeof value!=='object'||Array.isArray(value)!==(typeof part==='number')||!Object.hasOwn(value,part))return;
      value=value[part];
    }
    if(Array.isArray(value))return value.length;
    if((typeof value==='string'||Number.isSafeInteger(value))&&String(value).trim())return value;
  };
  const parts=c.keys.map(k=>{
    const fallback=c.json_missing==='fallback'?part(c.json_fallback):
      c.json_missing==='default'&&c.json_default?.trim()?c.json_default:undefined;
    return part(k)??fallback??'{'+fieldLabel(k)+'}';
  });
  if(c.row_in_key)parts.push(String(number));
  return c.prefix+parts.join(':');
}
