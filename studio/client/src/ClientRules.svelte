<script lang="ts">
 import {onMount} from 'svelte'
 import {api,entries,type Profile,type State} from './net'
 import type {Target} from './target'
 import SortList from './SortList.svelte'
 import {engineNames,formats} from './formats'
 let {workspace,target,onTarget,refresh,notify,go}:{workspace:State,target:Target,onTarget:(t:Target)=>void,refresh:()=>Promise<void>,notify:(v:string)=>void,go:(a:string,id?:string)=>Promise<void>}=$props()
 let asset=$state(''),offset=$state(0),request=$state(0),err=$state(''),draft=$state(''),editing=$state(false),saving=$state(false),editRev=0
 let result=$state<{release:number,device?:string,desktop_skipped?:number,lines?:string[],resources?:{key:string,name:string}[],count?:number,error?:string,binary?:boolean,bytes?:number}|null>(null)
 let delivery=$state<Record<string,Profile>>({})
 onMount(async()=>{try{const r=await api('subscription');delivery=r.deliveryProfiles||r.profiles||{}}catch{/* keep the base profiles */}})
 let profiles=$derived({...delivery,...workspace.profiles})
 let pf=$derived(profiles[target.profile]),opts=$derived(pf?formats(pf):[]),native=$derived(['surge','surge5','shadowrocket'].includes(target.engine)),editable=$derived(!!workspace.profiles[target.profile])
 function pick(k:string){onTarget({...target,profile:k,device:undefined,engine:Object.keys(profiles[k]?.adapters||{})[0]||target.engine});reset()}
 function pickEngine(k:string){onTarget({...target,engine:k,device:undefined});reset()}
 function pickNet(k:string){onTarget({...target,network:k});reset()}
 function reset(){asset='';offset=0;editing=false;err=''}
 function edit(){editRev=workspace.revision;draft=(pf?.native_rules?.[target.engine]||[]).join('\n');editing=true}
 async function save(){saving=true;err='';try{await api('edit',{op:'native_rules',revision:editRev,data:{profile:target.profile,engine:target.engine,content:draft}});editing=false;await refresh();request++;notify('客户端规则已保存到草稿')}catch(e){err=(e as Error).message}finally{saving=false}}
 $effect(()=>{const params=new URLSearchParams({profile:target.profile,engine:target.engine,network:target.network,asset,offset:String(offset),device:target.device||''});void request;void workspace.live.id;if(!target.profile||!target.engine)return
  let active=true;err='';result=null;api('released-rules?'+params).then(x=>{if(active)result=x}).catch(e=>{if(active)err=e.message});return()=>{active=false}})
</script>
<section class="panel rule-output">
 <div class="sectionhead"><div><h2>{target.device?'这台设备的生效规则':'客户端分流规则'}</h2>{#if target.device}<small>来自设备独立订阅。</small>{/if}</div>
  {#if target.device}<button onclick={()=>onTarget({...target,device:undefined})}>看共享配置</button>{/if}</div>
 <div class="filters"><label>查看平台<select aria-label="查看平台" value={target.profile} onchange={e=>pick(e.currentTarget.value)} disabled={editing}>{#each entries(profiles) as [k,p]}<option value={k}>{p.name||k}</option>{/each}</select></label>
 <label>输出格式<select aria-label="输出格式" value={target.engine} onchange={e=>pickEngine(e.currentTarget.value)} disabled={editing||!!target.device}>{#each opts as k}<option value={k}>{engineNames[k]||k}</option>{/each}</select></label>
 <label>查看线路<select aria-label="查看线路" value={target.network} onchange={e=>pickNet(e.currentTarget.value)} disabled={editing}>{#each entries(workspace.networks) as [k,n]}<option value={k}>{n.name}</option>{/each}</select></label></div>
 {#if !editable}<p class="intro">Linux / OpenWrt 的产物由 Windows Mihomo 派生，只保留了节点、组和规则。要修改它，请到 Windows 平台的模板编辑；改动会随下一次发布生效。这里只核对已发布结果。</p>{/if}
 {#if !editing&&editable&&pf&&['admin','editor'].includes(workspace.role)&&!target.device}{#key target.profile+target.engine}
 <SortList kind="rules" template={pf.adapters[target.engine]||pf.adapters.stash||pf.adapters.mihomo} label="调整基础模板规则" hint="修改这个基础模板的规则草稿。使用它的客户端共同生效；线路例外仍保留，正式配置在发布后更新。" {refresh} {notify}/>
 {#if native}<SortList kind="native" profile={target.profile} engine={target.engine} label="调整专属规则顺序" hint="只调整此客户端自己的规则。专属规则优先于基础模板，对该平台的所有线路生效。" {refresh} {notify}/>{/if}{/key}{/if}
 {#if native&&!editing&&editable&&['admin','editor'].includes(workspace.role)&&!target.device}<button onclick={edit}>编辑此客户端的专属规则</button>{/if}
 {#if editing}<div class="review-block"><label>{engineNames[target.engine]} 专属规则<textarea rows="6" bind:value={draft} disabled={saving} placeholder="DOMAIN-SUFFIX,example.com,DIRECT"></textarea></label>
 <p>每行填写「类型,匹配值,去向」，可用域名、关键词、IP 网段和 {target.engine==='shadowrocket'?'DST-PORT':'DEST-PORT'}。发布后优先于共享规则，作用于此模板下该客户端的所有线路。</p>
 <div class="actions"><button class="solid" disabled={saving} onclick={save}>保存到草稿</button><button disabled={saving} onclick={()=>editing=false}>取消</button></div></div>{/if}
 {#if err}<p class="error" role="alert">{err}</p><button onclick={()=>request++}>重试读取</button>{/if}
 {#if result}<div class="sectionhead"><h3>发布 #{result.release} · {asset?'规则集正文':'匹配顺序'}</h3>{#if result.count!==undefined}<small>共 {result.count} 行{result.count>100?' · '+(offset+1)+'–'+Math.min(offset+100,result.count):''}</small>{/if}{#if asset}<button onclick={()=>{asset='';offset=0}}>返回规则</button>{/if}</div>
 {#if result.desktop_skipped}<p>此 iOS 配置已略过 {result.desktop_skipped} 条桌面进程规则。域名、端口及 IP 规则仍按下方顺序匹配。</p>{/if}
 {#if result.error}<p class="error">此格式未生成：{result.error}</p>{:else if result.binary}<p>MRS 二进制规则集 · {result.bytes} 字节。选择 Apple 文本格式可查看转换后的规则集。</p>
 {:else}<pre class="rules-code">{result.lines?.join('\n')}</pre>
 {#if (result.count||0)>100}<div class="actions"><button disabled={offset===0} onclick={()=>offset-=100}>上一页</button><button disabled={offset+100>=(result?.count||0)} onclick={()=>offset+=100}>下一页</button></div>{/if}
 {#if result.resources?.length}<details><summary>引用的规则集 · {result.resources.length}</summary><div class="actions">{#each result.resources as r}<button onclick={()=>{asset=r.key;offset=0}}>{r.name}</button>{/each}</div></details>{/if}{/if}{:else if !err}<p>正在读取发布结果…</p>{/if}
</section>
