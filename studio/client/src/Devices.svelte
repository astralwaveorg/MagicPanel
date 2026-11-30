<script lang="ts">
 import {api,type State,type Intent} from './net'
 import {clients,install} from './clients'
 import {appFor,type Target} from './target'
 import SavedConfigs from './SavedConfigs.svelte'
 import NodeFeeds from './NodeFeeds.svelte'
 let {workspace,go,notify,refresh,navigate,openTarget}:{workspace:State,go:(a:string,id?:string)=>Promise<void>,notify:(v:string)=>void,refresh:()=>Promise<void>,navigate:(page:string,t?:Partial<Target>)=>void,openTarget:(t:Target)=>void}=$props()
 let plan=$state<any>(null),error=$state(''),busy=$state(false),wizard=$state(false)
 let name=$state(''),url=$state(''),mode=$state<Intent['mode']>('proxy'),advanced=$state(false),interval=$state('21600'),managed=$state('yes')
 let expandedDevice=$state('')
 let links=$state<Record<string,string>>({})
 const stages:Record<string,string>={draft:'尚未发布',published:'已发布',downloaded:'设备已拉取',confirmed:'设备已确认',observed:'已收到命中反馈'}
 const readinessLabels:Record<string,string>={ready:'可以导入',direct:'纯直连',direct_with_exceptions:'仍有代理例外',no_proxy:'没有代理出口',direct_only:'默认出口是直连',blocked:'不可交付',retained:'沿用旧版',partial:'部分组无候选',missing:'尚未发布'}
 let sourceId=$state('')
 $effect(()=>{if(workspace.devices.length)void loadPlan()})
 async function loadPlan(){const d=workspace.devices[0];if(!d)return;try{plan=await api('plan?'+new URLSearchParams({template:d.template,network:d.network||'default'}))}catch{plan=null}}
 let sources=$derived(workspace.sources||[])
 let pending=$derived(sources.some((x:any)=>x.pending))
 let hasSource=$derived(sources.length>0)
 let hasNodes=$derived(workspace.pool_count>0)
 function primary():{label:string,action:string,why:string}{
  if(pending)return {label:'正在检查来源…',action:'',why:'首次抓取正在后台进行。失败时保留上次可用的快照和表单内容。'}
  if(!workspace.devices.length&&!hasSource&&!hasNodes)return {label:'接入第一个来源',action:'onboard',why:workspace.intent.mode==='direct'?'你选择了纯直连，也可以不接来源直接领取。':'先粘贴一个节点来源，Studio 会编译出可导入的配置。'}
  if(!workspace.devices.length)return {label:'生成默认订阅',action:'claim',why:hasNodes?'选平台和客户端即可复制地址。需要不同线路或输出选项时，可另存为个性配置。':'还没有可用节点。可以继续使用纯直连，或检查来源报错。'}
  return {label:'设备已登记',action:'',why:''}
 }
 let head=$derived(primary())
 function openSource(){mode=workspace.intent.mode;sourceId='';wizard=true;error=''}
 async function revision(){return (await api<State>('state')).revision}
 async function onboard(){
  const wantSource=Boolean(url.trim())
  if(wantSource&&(!name.trim()||!url.trim().startsWith('https://'))){error='请填写来源名称和 HTTPS 订阅地址';return}
  if(!wantSource&&mode!=='direct'){error='代理或分流需要先接入来源；只做纯直连可以留空地址';return}
  if(busy)return
  if(wantSource&&!sourceId)sourceId='s'+Array.from(crypto.getRandomValues(new Uint8Array(12)),n=>n.toString(16).padStart(2,'0')).join('')
  const id=sourceId, data=wantSource?{id,mode,name:name.trim(),url:url.trim(),scope:'pool',maintenance:managed==='yes'?'studio':'manual',interval:Number(interval)||21600}:{mode}
  busy=true;error=''
  try{
   await api('edit',{revision:await revision(),op:wantSource?'onboard_save':'intent_save',data})
   await refresh()
   if(wantSource){
    try{await api('refresh',{kind:'source',key:id})}
    catch(e){await refresh();error='来源已保存，但首次抓取失败：'+(e as Error).message+'。可以修改地址后重试，或到「节点管理」查看原因。';return}
    await refresh()
   }
   wizard=false
   notify(wantSource?'来源已接入；发布后即可按所选偏好领取':'已保存纯直连偏好；发布后即可领取')
  }catch(e){error=(e as Error).message}finally{busy=false}
 }
 async function copyDevice(d:any){
  try{
   const {url}=await api('devices/'+d.id+'/link')
   await navigator.clipboard.writeText(url);notify('已复制这台设备的地址')
  }catch(e){error=(e as Error).message}
 }
 function clientFor(d:any){
  return clients.find(c=>c.id===d.app)||clients.find(c=>c.engine===d.engine&&c.os.includes((d.profile||'').replace('platform-','')))
 }
 function importLink(d:any,url:string){
  const client=clientFor(d);if(!client||!url)return ''
  return install(client,(d.profile||'').replace('platform-',''),url)
 }
 async function ensureLinks(){
  for(const d of workspace.devices){
   if(links[d.id]||!d.readiness?.claimable)continue
   try{const {url}=await api('devices/'+d.id+'/link');links={...links,[d.id]:url}}catch{/* stay unknown */}
  }
 }
 $effect(()=>{if(workspace.devices.length)void ensureLinks()})
 async function confirmDevice(d:any){
  try{await api('devices/'+d.id+'/confirm',{content_release:d.content_release,client:d.app||d.engine});notify('已记录设备回执');await refresh()}catch(e){error=(e as Error).message}
 }
 async function toggleDevice(d:any){
  try{await api('edit',{revision:workspace.revision,op:'device_save',data:{id:d.id,name:d.name,template:d.template,engine:d.engine,app:d.app||'',network:d.network||'default',enabled:!d.enabled}});await refresh()}catch(e){error=(e as Error).message}
 }
</script>
<div class="device-mast">
 <div class="device-bar">
  <div class="identity"><h1>配置管理</h1>{#if workspace.live}<span class="version"><i></i>生效 #{workspace.live.id}</span>{/if}</div>
  {#if workspace.devices.length}
   <button class="solid add-device" onclick={()=>go('device-new')}>添加设备</button>
   <div class="feed-slot"><NodeFeeds release={workspace.live?.id} {notify}/></div>
  {/if}
 </div>
</div>
{#if error}<div class="error" role="alert">{error} <button onclick={()=>error=''}>重试</button></div>{/if}
{#if !workspace.devices.length||pending||wizard}
<section class="panel onboarding">
 <div class="onboard-heading"><div><h2>{head.label}</h2>{#if head.why}<p>{head.why}</p>{/if}</div>
 {#if head.action==='onboard'&&!wizard}<button class="solid" onclick={openSource}>接入第一个来源</button>
 {:else if head.action==='claim'}<button class="solid" onclick={()=>navigate('subscription')}>生成订阅</button>
 {:else if pending}<span class="tag">正在检查</span>{/if}</div>
 {#if wizard}
 <div class="choice-row"><label>上网偏好<select disabled={busy} aria-label="上网偏好" bind:value={mode}><option value="direct">纯直连（先不经过代理）</option><option value="proxy">默认代理（节点优先，直连兜底）</option><option value="split">按业务分流（会议、视频等单独选出口）</option></select></label>
 <label>来源名称<input disabled={busy} aria-label="来源名称" bind:value={name} placeholder="例如：自用机场"></label></div>
 <label>订阅地址（纯直连可留空）<input disabled={busy} aria-label="订阅地址（HTTPS）" bind:value={url} type="url" autocomplete="off" placeholder="https://…"></label>
 <p class="intro">{mode==='direct'?'纯直连会生成一份只含直连与明确拒绝的配置，发布后即可领取；没有来源也能从这里开始。':mode==='split'?'接入后到「分流策略」填写业务域名；未填业务时先按默认代理处理。':'取得合格节点后，默认出口会指向节点，直连保留为兜底。'}</p>
 <details bind:open={advanced}><summary>维护方式与刷新周期</summary>
  <div class="choice-row"><label>维护方式<select disabled={busy} bind:value={managed}><option value="yes">Studio 托管（推荐，定时刷新）</option><option value="no">手动刷新</option></select></label>
  <label>刷新间隔（秒）<input disabled={busy} bind:value={interval} inputmode="numeric"></label></div>
  <p class="intro">托管来源会按周期自动抓取；抓取失败时保留上一次可用快照。已经在别处维护的来源请选择手动。</p>
 </details>
 <div class="actions"><button class="solid" disabled={busy||(mode!=='direct'&&(!name.trim()||!url.trim()))} onclick={onboard}>{busy?'正在接入…':'接入并检查'}</button><button disabled={busy} onclick={()=>wizard=false}>取消</button></div>
 {/if}
 {#if !hasSource&&!hasNodes&&!wizard}
 <div class="actions"><button onclick={()=>navigate('subscription')}>获取订阅地址</button><button onclick={()=>navigate('nodes')}>自建节点</button></div>

 {:else if !workspace.devices.length&&!wizard}
 <button onclick={()=>go('device-new')}>添加独立设备回执</button>
 {/if}
</section>
{/if}
<SavedConfigs {notify}/>
{#if workspace.devices.length}
<div class="list device-list" role="region" aria-label="我的设备">{#each workspace.devices as d (d.id)}
 {@const ready=d.readiness||{state:'missing',claimable:false,reason:'这台设备还没有发布产物。'}}
 {@const available=d.enabled&&ready.claimable}
 <article class="device-row"><div class="device-overview"><b>{d.name}</b>
  <small>{#if d.scope!=='type'}{workspace.profiles[d.profile]?.name||d.profile?.replace('platform-','')||'未知平台'} / {appFor(d.engine)}{d.app?' · '+d.app:''} · {:else if d.app}{d.app} · {/if}{workspace.networks[d.network||'default']?.name||'默认线路'} · {d.enabled?(stages[d.stage||'draft']||'状态未知'):'已停用'}{d.scope==='type'?' · 同类共用':''}</small>
  {#if d.stale_confirmation}<small class="notice">上次确认的是发布 #{d.confirm_release}，当前内容版本 #{d.content_release} 仍未知。</small>{/if}
  {#if d.format_matches===false&&d.stage==='draft'&&d.published_format}<small role="status" class="notice">客户端格式已更换，新格式尚未发布；发布前此地址暂停下载。</small>{/if}
  {#if ready.state!=='ready'}<small role="status" class="notice">{readinessLabels[ready.state]||ready.state}：{ready.reason}</small>{/if}
 </div>
 <div class="rowbtn quick-actions">
  <button disabled={!available} onclick={()=>copyDevice(d)}>复制</button>
  {#if available&&links[d.id]&&importLink(d,links[d.id])}<a class="button" href={importLink(d,links[d.id])} rel="noreferrer">导入</a>{/if}
  <button onclick={()=>openTarget({device:d.id,profile:d.profile,engine:d.engine,network:d.network||'default'})}>生效规则</button>
  <button aria-expanded={expandedDevice===d.id} aria-controls={'device-more-'+d.id} onclick={()=>expandedDevice=expandedDevice===d.id?'':d.id}>{expandedDevice===d.id?'收起':'更多'}</button>
 </div>
 <div id={'device-more-'+d.id} class="device-more" hidden={expandedDevice!==d.id}>
  {#if d.scope==='type'}<small>同类设备共用{d.legacy_links?'，兼容 '+d.legacy_links+' 个旧地址':''}；回执仅代表提交回执的客户端。</small>{/if}
  <small>{d.stage==='confirmed'?'已确认应用':d.stage==='observed'?'已收到客户端反馈':'客户端是否已应用：未知'}{d.downloaded_at?' · 上次拉取 '+new Date(d.downloaded_at*1000).toLocaleString():''}{d.confirmed_at?' · 确认 '+new Date(d.confirmed_at*1000).toLocaleString():''}</small>
  {#if ready.state==='ready'}<small>默认出口：{ready.egress?.first?(ready.egress.group?ready.egress.group+' → ':'')+ready.egress.first:'未知'}{ready.egress?.note?'（'+ready.egress.note+'）':''}</small>{/if}
  <div class="rowbtn">
   {#if available&&links[d.id]}<a class="button" href={links[d.id]} target="_blank" rel="noreferrer">地址</a>{/if}
   <button onclick={()=>go('device-edit',d.id)}>设置</button>
   <button onclick={()=>go('device-preference',d.id)}>线路例外</button>
   <button onclick={()=>go('device-feedback',d.id)}>回执与反馈</button>
   <button onclick={()=>confirmDevice(d)}>已应用</button>
   <button onclick={()=>toggleDevice(d)}>{d.enabled?'停用':'启用'}</button>
  </div>
 </div></article>
{/each}</div>
{:else if !wizard}
 <NodeFeeds release={workspace.live?.id} {notify}/>
{/if}
{#if plan&&plan.business?.length}
<div class="sectionhead"><h2>业务去向</h2><div class="actions"><button onclick={()=>navigate('policy')}>调整分流策略</button></div></div>
<div class="list">{#each plan.business as b}<article><div><b>{b.name}</b><small>{b.must?'必须走代理组，不回退直连':'允许直连兜底'} · {b.group}</small>
 {#each b.samples.slice(0,3) as s}<small>{s.request} → {s.result.destination||(s.result.status==='undecidable'?'不确定：'+(s.result.reason||''):'未命中')}</small>{/each}
 {#if b.unsupported}<small class="error">{b.unsupported}</small>{/if}</div></article>{/each}</div>
{/if}

<style>
 .device-mast{container-type:inline-size;margin-bottom:10px}
 .device-bar{display:grid;grid-template:"identity feed add" auto / minmax(max-content,1fr) minmax(26rem,28.5rem) auto;align-items:start;gap:10px}
 .identity{grid-area:identity;display:flex;align-items:center;gap:10px;min-height:40px}
 h1{font-size:clamp(22px,1.9vw,28px);line-height:1.25;letter-spacing:-.035em}
 .version{font-size:12px;padding:2px 8px}
 .add-device{grid-area:add;min-height:40px;white-space:nowrap}
 .feed-slot{grid-area:feed;min-width:0}
 .onboarding{padding:14px 16px;margin:0 0 12px}
 .onboard-heading{display:flex;align-items:center;justify-content:space-between;gap:8px 16px;flex-wrap:wrap}
 .onboard-heading h2{font-size:16px}.onboard-heading p{font-size:14px}
 .onboarding>.actions,.onboarding>button{margin:8px 0 0}
 .device-list{container-type:inline-size}
 .device-list .device-row{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:6px 12px}
 .device-overview{min-width:0}.device-overview .notice{color:var(--danger)}
 .device-more{grid-column:1/-1;border-top:1px solid var(--edge);padding-top:6px}
 .device-more .rowbtn{margin-top:6px}
 .device-list .rowbtn :is(button,.button){min-height:34px;padding:5px 10px;font-size:13px}
 @container(max-width:34rem){.device-list .device-row{grid-template-columns:1fr}.quick-actions{justify-self:start}}
 @media(max-width:780px){.device-list .rowbtn :is(button,.button){min-height:44px}}
 @container (max-width:49rem){
  .device-bar{grid-template:"identity add" auto "feed feed" auto / 1fr auto;gap:8px}
  .device-bar:not(:has(.feed-slot)){grid-template:"identity" auto / 1fr}
 }
 @media(max-width:780px){.identity,.add-device{min-height:44px}}
</style>
