// A path is an array of literal names, so "a.b" and ["a","b"] stay distinct.
export const jsonDefaults = {json_document:false, json_whole:false, json_path:[]};
export const isJSON = mode => mode==='json'||mode==='jsonl';
export const jsonScope = c => c.json_document?'document':c.json_path?.length?JSON.stringify(c.json_path):'records';

export function suggestedMapping(root, preview, scope, prefix='record:') {
  const document=scope==='document';
  const path=document||scope==='records'?[]:JSON.parse(scope);
  const id=document&&root.root==='array'?null:preview.suggested_key;
  const keys=id?[id]:[];
  const nested=preview.nested?.length>0;
  const whole=document||path.length>0||(nested&&root.root!=='object');
  const all=preview.columns||[];
  const values=all.filter(k=>!keys.includes(k));
  const isBom=root.columns?.includes('bomFormat')&&root.columns.includes('serialNumber');
  if(isBom&&['record:','sbom:','sbom:component:'].includes(prefix)){
    prefix=path.length===1&&path[0]==='components'?'sbom:component:':'sbom:';
  }
  if(document&&!id)prefix='';
  return {json_document:document,json_path:path,json_whole:whole&&!document,
    command:whole?'json.set':preview.suggested_command||'hset',prefix,
    keys,columns:whole?[]:(values.length?values:all).slice(0,256),value:'',allow_update:false};
}

export function scopeLabel(path) {
  return path.reduce((s,part)=>s+(/^[A-Za-z_]\w*$/.test(part)?'.'+part:'['+JSON.stringify(part)+']'),'$');
}

export function sampleKey(c, data) {
  return c.prefix+c.keys.map(k=>{
    const row=data?.rows?.[0];
    if(data?.array_lengths && Object.hasOwn(data.array_lengths,k))return data.array_lengths[k];
    if(Array.isArray(row?.[k]))return row[k].length;
    if(row&&Object.hasOwn(row,k)&&['string','number'].includes(typeof row[k]))return row[k];
    return '{'+k+'}';
  }).join(':');
}
