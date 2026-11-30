<script lang="ts">
 import {api} from './net'
 import Icon from './Icon.svelte'
 import {engineNames} from './formats'
 let {release,notify}:{release:number,notify:(message:string)=>void}=$props()
 const choices=[
  ['mihomo','openwrt',engineNames.mihomo],['stash','ios',engineNames.stash],['clash-classic','openwrt','经典 Clash（兼容节点）'],
  ['surge','ios','Surge 6'],['surge5','ios','Surge 5'],['shadowrocket','ios','Shadowrocket']
 ]
 let selected=$state('mihomo'),manual=$state(''),error=$state(''),busy=$state(false),help=$state(false)
 async function copy(){
  const row=choices.find(x=>x[0]===selected)!
  manual='';error='';busy=true
  try{
   const meta=await api('subscription/nodes?'+new URLSearchParams({template:'platform-'+row[1],type:selected}))
   if(!meta.count){error='当前没有通过检测且适用于此引擎的节点。';return}
   try{await navigator.clipboard.writeText(meta.url);notify('已复制 '+row[2]+' 的纯节点地址，共 '+meta.count+' 个节点')}
   catch{manual=meta.url}
  }catch(e){error=(e as Error).message}finally{busy=false}
 }
</script>
{#if release}
<section class="node-feeds" aria-label="纯节点订阅">
 <div class="feed-controls">
  <button type="button" class="feed-label" aria-label="纯节点订阅说明" aria-expanded={help} aria-controls="node-feed-help" onclick={()=>help=!help}>
   纯节点订阅<Icon name="info" size={15}/>
  </button>
  <select aria-label="节点格式" disabled={busy} bind:value={selected} onchange={()=>{manual='';error=''}}>
   {#each choices as row}<option value={row[0]}>{row[2]}</option>{/each}
  </select>
  <button class="copy-feed" aria-label="复制纯节点地址" disabled={busy} onclick={copy}><Icon name="copy" size={15}/>{#if busy}核对中…{:else}复制<span class="copy-object">地址</span>{/if}</button>
 </div>
 <div id="node-feed-help" hidden={!help} class="feed-note">只提供可用节点，适用于自有模板。地址共享，不能按设备撤销。 <a href="#subscription?use=router-nodes">路由器节点订阅</a></div>
 {#if error}<p role="alert" class="error">{error}</p>{/if}
 {#if manual}<label class="manual">手动复制纯节点地址<textarea readonly value={manual} rows="2"></textarea></label>{/if}
</section>
{/if}

<style>
 .node-feeds{container-type:inline-size;inline-size:100%;max-inline-size:28.5rem;min-inline-size:0}
 .feed-controls{display:grid;grid-template-columns:max-content minmax(0,1fr) max-content;align-items:center;gap:6px}
 .feed-controls select,.copy-feed,.feed-label{height:40px;min-height:40px;margin:0}
 .feed-controls select{font-size:14px;padding:0 28px 0 10px;background-position:right 8px center}
 .feed-label,.copy-feed{white-space:nowrap}
 .feed-label{border:0;background:transparent;padding:0 4px;color:var(--muted);gap:5px}
 .copy-feed{padding:0 11px;gap:0}.copy-feed :global(svg){margin-right:5px}
 .feed-note,.manual,.error{margin:6px 0 0;font-size:13px;overflow-wrap:anywhere}
 .feed-note{color:var(--muted)}.feed-note a{white-space:nowrap}
 @media(max-width:780px){
  .feed-controls select,.copy-feed,.feed-label{height:44px;min-height:44px}
  .feed-controls select{font-size:16px}
 }
 @container (min-width:23.61rem) and (max-width:26rem){
  .copy-object,.copy-feed :global(svg){display:none}.copy-feed{min-width:48px;padding-inline:8px}
 }
 @container (max-width:23.6rem){
  .feed-controls{grid-template-columns:minmax(0,1fr) max-content;gap:3px 6px}
  .feed-label{grid-column:1/-1;justify-self:start;min-height:28px;height:28px;padding:0}
 }
</style>
