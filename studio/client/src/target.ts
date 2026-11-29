export type Target={device?:string,profile:string,engine:string,network:string,release?:number}
export type PageName='devices'|'policy'|'maintain'|'templates'|'platform'|'rules'|'nodes'|'converter'|'subscription'

const PAGES:PageName[]=['devices','policy','maintain','templates','platform','rules','nodes','converter','subscription']
const LEGACY:Record<string,PageName>={home:'subscription',release:'maintain',system:'maintain',networks:'policy',policies:'policy'}

export function parseHash(hash:string):{page:PageName,params:URLSearchParams}{
 const raw=hash.replace(/^#/,'')
 const [name,query='']=raw.split('?')
 const key=(LEGACY[name]||name) as PageName
 return {page:PAGES.includes(key)?key:'devices',params:new URLSearchParams(query)}
}

export function targetFrom(params:URLSearchParams,fallback:Target):Target{
 const device=params.get('device')||undefined
 const release=params.get('release')
 return {device,
  profile:params.get('profile')||fallback.profile,
  engine:params.get('engine')||fallback.engine,
  network:params.get('network')||fallback.network,
  release:release?Number(release):undefined}
}

export function hashFor(page:PageName,target?:Target):string{
 if(!target)return '#'+page
 const q=new URLSearchParams()
 if(target.device)q.set('device',target.device)
 if(target.profile)q.set('profile',target.profile)
 if(target.engine)q.set('engine',target.engine)
 if(target.network)q.set('network',target.network)
 if(target.release)q.set('release',String(target.release))
 const query=q.toString()
 return '#'+page+(query?'?'+query:'')
}

export function loadTarget():Target{
 let stored:Partial<Target>={}
 try{stored=JSON.parse(sessionStorage.getItem('studio.target')||'{}')||{}}catch{}
 return {device:stored.device,profile:stored.profile||'platform-windows',engine:stored.engine||'mihomo',network:stored.network||'default',release:stored.release}
}

export function saveTarget(t:Target){
 try{sessionStorage.setItem('studio.target',JSON.stringify({device:t.device,profile:t.profile,engine:t.engine,network:t.network}))}catch{}
}

export function appFor(engine:string){
 return {mihomo:'Mihomo 配置',stash:'Stash 配置',surge:'Surge 6 配置',surge5:'Surge 5 兼容配置',shadowrocket:'Shadowrocket 远程配置'}[engine]||engine
}
