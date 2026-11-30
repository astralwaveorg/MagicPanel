export type Profile={name:string,platform:string,policy:string,adapters:Record<string,string>,native_rules?:Record<string,string[]>}
export type Network={name:string,rules:{first?:string[],omit?:string[],targets?:Record<string,string>},groups:Record<string,{prefer:string[],type:string}>}
export type Device={scope?:string,legacy_links?:number,id:string,name:string,template:string,profile:string,network?:string,engine:string,app?:string,enabled:boolean,format?:string,
 stage?:string,published_release?:number,content_release?:number|null,format_matches?:boolean,published_format?:string,
 stale_confirmation?:boolean,downloaded_at?:number,download_release?:number,download_count?:number,
 confirmed_at?:number,confirm_release?:number,reported_at?:number,samples?:number,
 readiness?:{state:string,reason:string,claimable:boolean,egress?:{group?:string,first?:string,note?:string}},
 overrides?:Record<string,{groups?:Record<string,{type?:string,prefer?:string[]}>,rules?:Record<string,unknown>}>}
export type Business={id?:string,name:string,domains:string[],process:string[],must:boolean,group?:string,
 members?:string[],samples?:{request:string,result:Record<string,unknown>}[],process_unsupported?:string}
export type Intent={mode:'direct'|'proxy'|'split',mode_name?:string,asked:boolean,business:Business[]}
export type Readiness={state:string,reason:string,claimable:boolean}
export type Group={name:string,type:string,proxies?:string[],use?:string[]}
export type Target={id:string,name:string,engine:string,platform:string,policy:string,groups:string[]}
export type Detail={group_roles?:Record<string,string>,shared_groups?:string[],node_groups?:Record<string,{pattern:string,source:string}>,name:string,engine:string,order:string[],resolved_rules?:Record<string,string>,nodes:{name:string,type:string,id:string,version:number,manual_id?:string,pool?:boolean,health?:string,checked?:number,queued?:boolean,ms?:number,source:string,alias?:string,disabled?:boolean}[],groups:Group[],settings:Record<string,unknown>}
export type State={user:string,role:string,rule_state?:Record<string,{disabled?:boolean}>,revision:number,live:{id:number,revision:number},profiles:Record<string,Profile>,networks:Record<string,Network>,policies:Record<string,{name:string,order:string[]}>,templates:Target[],devices:Device[],rules:Record<string,string>,pool_count:number,sources:any[],resources:any[],releases:any[],auto:{enabled:boolean,error:string},intent:Intent,publishedProfiles:string[],liveIntent:{mode:string,business:unknown[]}}
export type ReadinessEntry=Readiness&{error?:string,nodes?:number,excluded?:number,empty?:number,retained_from?:number,incompatible?:number,qualified?:boolean,optional?:boolean,egress?:{group?:string,type?:string,members?:string[],first?:string,physical?:boolean,note?:string}}
export async function api<T=any>(path:string,body?:unknown):Promise<T>{
 const res=await fetch('/api/'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-Studio':'1'},body:JSON.stringify(body)})
 if(!res.ok){const r=await res.json().catch(()=>({}));throw Error(r.detail||(res.status===401?'请登录':'请求未完成'))}return res.json()
}
export type Option=[string,string]
export type Field={key:string,label:string,kind?:'select'|'area'|'password'|'text'|'ordered'|'payload',options?:Option[],value?:string,hint?:string,required?:boolean}
export type Form={title:string,desc?:string,fields:Field[],action?:string,run:(v:Record<string,string>)=>Promise<void>|void}
export const entries=<T>(r:Record<string,T>)=>Object.entries(r)
export const choices=(arr:string[]):Option[]=>arr.map(x=>[x,x])
export const lines=(s:string)=>s.split('\n').map(x=>x.trim()).filter(Boolean)
