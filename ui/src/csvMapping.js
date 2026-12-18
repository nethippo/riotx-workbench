// #n resolves the original cell, @n is the one-based position itself.
// Names are literal aliases only when the server found a unique, valid header.
export const csvDefaults = (mode,existing=false)=>({csv_indexed:mode==='csv'&&!existing,csv_types:{}});
export const cellId=col=>'#'+col.index;
export const numberId=col=>'@'+col.index;
export const cellRef=(refs,col)=>refs.find(k=>k===cellId(col)||(col.by_name&&k===col.name));
export const columnFor=(columns,ref)=>columns.find(col=>cellRef([ref],col)||ref===numberId(col));
export const typeFor=(cfg,ref)=>Object.hasOwn(cfg.csv_types,ref)?cfg.csv_types[ref]:'string';

export function csvChoice(refs,col){
  const cell=cellRef(refs,col);
  if(refs.includes(numberId(col)))return cell?'both':'number';
  if(!cell)return 'off';
  return cell===cellId(col)?'position':'name';
}

export function chooseColumn(cfg,group,col,choice){
  const old=cfg[group],previous=cellRef(old,col),number=numberId(col);
  const part=choice==='name'?col.name:cellId(col);
  const add=choice==='off'?[]:choice==='both'?[number,part]:choice==='number'?[number]:[part];
  const matches=k=>k===previous||k===number;
  const index=old.findIndex(matches);
  const refs=old.filter(k=>!matches(k));
  refs.splice(index<0?refs.length:index,0,...add);
  if(group==='keys')return {keys:refs};
  const types=Object.fromEntries(Object.entries(cfg.csv_types).filter(([k])=>!matches(k)));
  if(previous&&add.includes(part)&&typeFor(cfg,previous)!=='string')types[part]=typeFor(cfg,previous);
  return {columns:refs,csv_types:types,value:refs.includes(cfg.value)?cfg.value:''};
}

export function recommendedTypes(cfg,columns){
  return Object.fromEntries(columns.flatMap(col=>{
    const ref=cellRef(cfg.columns,col);
    return ref&&col.suggested_type!=='string'?[[ref,col.suggested_type]]:[];
  }));
}

export function csvKeyPart(data,ref,row){
  const col=columnFor(data.csv_columns,ref);
  if(!col)return;
  if(ref===numberId(col))return col.index;
  const cell=row?.[cellId(col)];
  if(typeof cell==='string'&&cell.trim())return cell;
}

export function csvOutputName(data,ref){
  const col=columnFor(data.csv_columns,ref);
  if(!col)return ref;
  return ref===numberId(col)?col.number_field:col.field;
}
