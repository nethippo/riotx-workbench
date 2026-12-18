export const dbMode=mode=>mode==='jdbc'||mode==='sqlite';
export const dbPrefix=table=>'db:'+table+':';
export const dbTemplate=c=>c.prefix+c.keys.map(k=>'#{'+k+'}').join(':');
export const dbDefaults={db_name:'',db_types:{},namespace:'',table:'',start:null,end:null,count_rows:false};
export function changeTable(c,namespace,table,db_name=c.db_name){
  const automatic=c.prefix==='record:'||c.prefix===dbPrefix(c.table);
  return {namespace,table,db_name,db_types:{},keys:[],columns:[],value:'',allow_update:false,
    start:null,end:null,prefix:automatic?(table?dbPrefix(table):'record:'):c.prefix};
}
export const recommendation=(data,name)=>Object.hasOwn(data.suggested_types||{},name)?data.suggested_types[name]:'string';
export const dbTypes=(data,columns)=>Object.fromEntries(columns.map(k=>[k,recommendation(data,k)]));
export function dbMapping(c,data,database){
  const chosen=c.keys.length||c.columns.length;
  const keys=chosen?c.keys:(data.keys||[]);
  const available=data.columns.filter(k=>!keys.includes(k));
  const columns=chosen?c.columns:(available.length?available:data.columns).slice(0,256);
  return {keys,columns,db_name:database||'',db_types:chosen?c.db_types:dbTypes(data,columns)};
}
export function changeValues(c,data,columns){
  const types=Object.fromEntries(columns.map(k=>[k,Object.hasOwn(c.db_types,k)?c.db_types[k]:recommendation(data,k)]));
  return {columns,db_types:types,value:columns.includes(c.value)?c.value:''};
}
