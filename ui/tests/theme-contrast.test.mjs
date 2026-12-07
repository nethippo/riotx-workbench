import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const css=readFileSync(new URL('../src/theme-tokens.css',import.meta.url),'utf8');
const palette=theme=>{
 const body=css.match(new RegExp('html\\[data-theme="'+theme+'"\\]\\s*\\{([^}]+)\\}'))?.[1];
 assert.ok(body,'Theme palette exists: '+theme);
 return Object.fromEntries([...body.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map(m=>[m[1],m[2].trim()]));
};
function luminance(hex){
 let h=hex.slice(1);if(h.length===3)h=[...h].map(x=>x+x).join('');
 assert.match(h,/^[\da-f]{6}$/i);
 return [0,2,4].map(i=>parseInt(h.slice(i,i+2),16)/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4).reduce((sum,x,i)=>sum+x*[.2126,.7152,.0722][i],0);
}
for(const theme of ['light','dark'])test(theme+' text, action and status roles meet contrast requirements',()=>{
 const p=palette(theme);
 for(const [a,b,min]of [['--text','--bg',4.5],['--text','--panel',4.5],['--text-muted','--panel',4.5],['--primary-text','--accent',4.5],['--primary-text','--accent-hover',4.5],['--success','--success-bg',4.5],['--warning','--warning-bg',4.5],['--error','--error-bg',4.5],['--input-border','--panel',3],['--focus-ring','--panel',3],['--source','--source-bg',4.5],['--target','--target-bg',4.5]]){
  const [hi,lo]=[luminance(p[a]),luminance(p[b])].sort((x,y)=>y-x),contrast=(hi+.05)/(lo+.05);
  assert.ok(contrast>=min,`${theme} ${a}/${b}: ${contrast.toFixed(2)} < ${min}`);
 }
});
