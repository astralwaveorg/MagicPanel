<script lang="ts">
 import {onMount} from 'svelte'
 import {api,entries,type State} from './net'
 import type {Target} from './target'
 let {workspace,target,onTarget,notify}:{workspace:State,target:Target,onTarget:(t:Target)=>void,notify:(v:string)=>void}=$props()
 let domain=$state('api.example.com'),ip=$state(''),port=$state(''),process=$state(''),network=$state('tcp')
 let cmpNet=$state(''),cmpRelease=$state(''),result=$state<any>(null),error=$state(''),busy=$state(false),scenarios=$state<any[]>([]),saveName=$state('')
 const profiles=$derived(entries(workspace.profiles))
 let scenarioError=$state('')
 function pick(field:string,value:string){onTarget({...target,[field]:value,device:undefined})}
 async function run(){
  busy=true;error='';result=null
  try{
   const request:Record<string,unknown>={domain:domain.trim(),ip:ip.trim(),process:process.trim(),network}
   if(port.trim())request.port=Number(port)
   const body:any={target:target.profile,engine:target.engine,network:target.network,request}
   if(cmpNet&&cmpNet!==target.network)body.compare={network:cmpNet}
   else if(cmpRelease)body.compare={release:Number(cmpRelease)}
   result=await api('replay',body)
  }catch(e){error=(e as Error).message}finally{busy=false}
 }
 async function loadScenarios(){scenarioError='';try{scenarios=await api('scenarios')}catch(e){scenarioError=(e as Error).message}}
 onMount(()=>{void loadScenarios();void run()})
 async function saveScenario(){
  if(!saveName.trim()){error='请填写场景名称';return}
  busy=true;error=''
  try{
   const request:Record<string,unknown>={domain:domain.trim(),ip:ip.trim(),process:process.trim(),network}
   if(port.trim())request.port=Number(port)
   await api('edit',{revision:workspace.revision,op:'scenario_save',data:{name:saveName.trim(),request,target:target.profile,engine:target.engine,network:target.network}})
   saveName='';notify('场景已保存');await loadScenarios()
  }catch(e){error=(e as Error).message}finally{busy=false}
 }
 function applyScenario(s:any){domain=s.request.domain||'';ip=s.request.ip||'';port=s.request.port?String(s.request.port):'';process=s.request.process||'';network=s.request.network||'tcp';void run()}
 function first(r:any){
  if(!r)return {title:'—',detail:''}
  if(r.status==='undecidable')return {title:'不确定',detail:r.reason||'缺少判定条件'}
  if(r.status!=='match')return {title:'没有命中',detail:'会落到兜底之外，请检查配置'}
  return {title:r.rule,detail:(r.kind==='group'?'策略组 '+r.destination+'（'+(r.selection||'')+'）':'内置 '+r.destination)}
 }
 function groupHint(r:any){
  if(!r||r.status!=='match')return ''
  if(r.kind!=='group')return '直接使用内置策略，没有物理出口。'
  const members=(r.members||[]).slice(0,4).join(' / ')
  return '候选：'+members+(r.physical?'':' · 具体节点由客户端决定，不能推定')
 }
</script>
<div class="title"><div><h1>规则与回放</h1><p>按选定的设备、应用、线路和版本，返回第一条可以判定的匹配。</p></div><span class="version">发布 #{result?.release||workspace.live?.id}</span></div>
{#if error}<div class="error" role="alert">{error}</div>{/if}
<section class="panel">
 <div class="filters">
  <label>平台<select value={target.profile} onchange={e=>pick('profile',e.currentTarget.value)}>{#each profiles as [k,p]}<option value={k}>{p.name}</option>{/each}</select></label>
  <label>客户端<select value={target.engine} onchange={e=>pick('engine',e.currentTarget.value)}>{#each Object.keys(workspace.profiles[target.profile]?.adapters||{}) as k}<option value={k}>{k}</option>{/each}</select></label>
  <label>线路<select value={target.network} onchange={e=>pick('network',e.currentTarget.value)}>{#each entries(workspace.networks) as [k,n]}<option value={k}>{n.name}</option>{/each}</select></label>
 </div>
 <div class="filters">
  <label>域名<input bind:value={domain} placeholder="api.example.com"></label>
  <label>目标 IP<input bind:value={ip} placeholder="10.0.0.1"></label>
  <label>端口<input bind:value={port} inputmode="numeric" placeholder="443"></label>
  <label>进程<input bind:value={process} placeholder="chrome.exe"></label>
  <label>协议<select bind:value={network}><option value="tcp">TCP</option><option value="udp">UDP</option><option value="">未指定</option></select></label>
 </div>
 <div class="filters">
  <label>对比线路<select bind:value={cmpNet}><option value="">不对比</option>{#each entries(workspace.networks) as [k,n]}<option value={k}>{n.name}</option>{/each}</select></label>
  <label>对比发布<select bind:value={cmpRelease} onchange={()=>cmpNet=''}><option value="">不对比</option>{#each workspace.releases as r}<option value={String(r.id)}>发布 #{r.id}</option>{/each}</select></label>
  <label>保存为场景<input bind:value={saveName} placeholder="例如：会议移动网络"></label>
 </div>
 <div class="actions"><button class="solid" disabled={busy} onclick={run}>{busy?'计算中…':'回放'}</button><button disabled={busy||!saveName.trim()} onclick={saveScenario}>保存场景</button></div>
</section>
{#if scenarioError}<p class="error" role="alert">未能读取已保存的场景：{scenarioError} <button onclick={loadScenarios}>重试读取</button></p>{/if}
{#if scenarios.length}<section class="panel"><div class="sectionhead"><div><h3>已保存的场景</h3><p>场景只是已知样例，不代表对任意请求的等价性证明。</p></div></div>
 <div class="list">{#each scenarios as s}<article><div><b>{s.name}</b><small>{s.request.domain||s.request.ip||s.request.process||''} {s.network}</small></div><button onclick={()=>applyScenario(s)}>回放</button></article>{/each}</div></section>{/if}
{#if result}
<div class="health-grid">
 {#each [['当前（'+ (workspace.networks[result.right?.network]?.name||target.network) +'）',result.right],cmpNet||cmpRelease?['对比',result.left]:null] as col}
 {#if col}{@const r=col[1]}{@const f=first(r)}
 <section class="panel"><small>{col[0]}</small><h3>{f.title}</h3>
  {#if r?.rule_index}<p>第 {r.rule_index} 条 · 规则标识 {r.rule_id||'未知'}</p>{/if}
  <p>{f.detail}</p>
  {#if r?.ruleset}<p>规则集 {r.ruleset.name} · 内容版本 {String(r.ruleset.version).slice(0,12)}…</p>{/if}
  {#if r?.kind==='group'}<p>{groupHint(r)}</p>{/if}
  {#if r?.hypothetical}<p class="intro">若前面无法判定的规则不匹配，才会命中：{r.hypothetical.rule}（第 {r.hypothetical.rule_index} 条）。</p>{/if}
  {#if r?.request}<small>{r.request}</small>{/if}
 </section>
 {/if}
 {/each}
</div>
<p class="intro">这里的结果来自已发布配置的静态回放，不是设备上的实际命中。没有回执的设备保持“未知”。</p>
{/if}
