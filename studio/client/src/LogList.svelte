<script lang="ts">
 import {untrack} from 'svelte'
 import {api} from './net'
 type Row={id:number,at:number,actor:string,action?:string,revision?:number,unified?:boolean}
 type Page={items:Row[],page:number,pages:number,total:number,through:number,limit:number,removable:number,live:number}
 let {kind,role,live,revision,restore,onclear,refreshKey=0}:{refreshKey?:number,kind:'events'|'releases',role:string,live:number,revision:number,restore?:(id:number)=>void,onclear?:()=>Promise<void>}=$props()
 let data=$state<Page|null>(null),error=$state(''),busy=$state(false),pending=$state<{through:number,count:number,live:number}|null>(null)
 let serial=0
 const releases=$derived(kind==='releases'),title=$derived(releases?'发布记录':'操作记录')
 async function load(page=1,through?:number){
  const ticket=++serial;busy=true;error=''
  try{
   const query=new URLSearchParams({page:String(page)});if(through!==undefined)query.set('through',String(through))
   const r=await api<Page>('logs/'+kind+'?'+query);if(ticket===serial)data=r
  }catch(e){if(ticket===serial)error=(e as Error).message}finally{if(ticket===serial)busy=false}
 }
 $effect(()=>{void live;void revision;void refreshKey;untrack(()=>{if(!pending){const n=data?.page||1;void load(n,n===1?undefined:data?.through)}})})
 async function clear(){
  if(!pending)return
  busy=true;error=''
  try{await api('logs/'+kind+'/clear',{through:pending.through,expected:pending.live});pending=null;await load();await onclear?.()}
  catch(e){error=(e as Error).message}finally{busy=false}
 }
</script>
<section class="panel" aria-label={title}>
 <div class="sectionhead"><div><h3>{title}</h3><p>{releases?'最多保留 50 条，当前生效版本始终保留。':'最多保留最近 100 条操作。'}</p></div>
 <div class="actions"><button disabled={busy||!!pending} onclick={()=>load()}>刷新记录</button>
 {#if role==='admin'}<button disabled={busy||!!pending||!data?.removable} onclick={()=>{if(data)pending={through:data.through,count:data.removable,live:data.live}}}>清空历史</button>{/if}</div></div>
 {#if pending}<div class="review-block"><p>清空 {pending.count} 条历史{title}？{releases?'保留当前生效记录，已有订阅和规则文件仍可使用。':'清空后无法从面板找回。'}之后新增的记录会保留。</p>
 <div class="actions"><button disabled={busy} onclick={()=>{pending=null;void load(data?.page||1,data?.through)}}>取消</button><button disabled={busy} onclick={clear}>确认清空</button></div></div>{/if}
 {#if error}<p class="error" role="alert">{error}</p>{/if}
 {#if data}<div class="list">{#each data.items as r (r.id)}<article><div><b>{releases?'发布 #'+r.id:r.action}</b><small>{new Date(r.at*1000).toLocaleString()} · {r.actor}</small></div>
 {#if releases}{#if r.id===data.live}<span class="tag">生效中</span>{:else if r.unified&&restore&&['admin','publisher'].includes(role)}<button disabled={busy||!!pending} onclick={()=>restore?.(r.id)}>恢复</button>{/if}{/if}</article>{:else}<p class="empty">暂无{title}。</p>{/each}</div>
 <div class="actions"><small>共 {data.total} 条 · 第 {data.page} / {data.pages} 页</small>
 <button disabled={busy||!!pending||data.page===1} onclick={()=>data&&load(data.page-1,data.through)}>上一页</button>
 <button disabled={busy||!!pending||data.page>=data.pages} onclick={()=>data&&load(data.page+1,data.through)}>下一页</button></div>
 {:else if busy}<p>正在读取记录…</p>{/if}
</section>
