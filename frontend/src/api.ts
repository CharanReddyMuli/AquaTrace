export type Sensor='temperature'|'tds'|'turbidity';
export const sensors:Sensor[]=['temperature','tds','turbidity'];
export const labels:Record<Sensor,string>={temperature:'Temperature',tds:'TDS',turbidity:'Turbidity'};
export const units:Record<Sensor,string>={temperature:'°C',tds:'ppm',turbidity:'NTU'};
export const permissions=['readings.view','readings.create_manual','readings.edit_title','readings.edit_description','readings.set_location','readings.delete','readings.export','devices.view','devices.manage','dashboard.customize','members.invite','members.manage','group.settings.manage'];
export async function api<T=any>(path:string,method='GET',body?:unknown):Promise<T>{const r=await fetch('/api/v1'+path,{method,credentials:'same-origin',headers:{'Content-Type':'application/json','X-AquaTrace-CSRF':'1'},body:body===undefined?undefined:JSON.stringify(body)}); if(!r.ok){let message=`Request failed (${r.status})`;try{const j=await r.json();message=typeof j.detail==='string'?j.detail:Array.isArray(j.detail)?j.detail.map((e:any)=>`${e.loc.join('.')}: ${e.msg}`).join('; '):message;}catch{}throw new Error(message);}return r.json() as Promise<T>;}
export function qs(p:Record<string,string|number|boolean|undefined>){const q=new URLSearchParams();for(const [k,v] of Object.entries(p))if(v!==undefined&&v!=='')q.set(k,String(v));return '?'+q.toString();}
export async function download(query:string){const r=await fetch('/api/v1/readings/export'+query);if(!r.ok)throw new Error('Export denied or range too large');const url=URL.createObjectURL(await r.blob());const a=document.createElement('a');a.href=url;a.download='readings.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
export function classify(value:number|null,cuts?:number[]){const names=['Very low','Low','Normal','High','Very high'];const colors=['#4385e8','#0899b5','#28966c','#d98a32','#d64b59'];if(value===null||!cuts)return {label:'Unclassified',color:'#718096'};const n=cuts.filter(c=>value>=c).length;return {label:names[n],color:colors[n]};}
export const fmt=(v:number|null|undefined)=>v==null?'—':v.toLocaleString(undefined,{maximumFractionDigits:2});
export const date=(v:string|null)=>v?new Date(v).toLocaleString():'Never';
export const go=(p:string)=>{location.hash=p;};
