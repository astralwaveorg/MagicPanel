<script lang="ts">
 import LogList from "./LogList.svelte"
 import {api,type State} from './net'
 import Operations from './Operations.svelte'
 import SectionNav from './SectionNav.svelte'
 let view=$state('发布与状态'),log=$state('发布记录')
 let {workspace,go,notify,refresh,busy}:{workspace:State,go:(a:string,id?:string)=>Promise<void>,notify:(v:string)=>void,refresh:()=>Promise<void>,busy:boolean}=$props()
 const sections=$derived(['发布与状态','节点来源','历史记录',...(workspace.role==='admin'?['系统设置']:[])])
 let error=$state(''),logUpdate=$state(0)
 async function clearedReleases(){logUpdate++;await refresh()}
 const labels:Record<string,string>={studio:'Studio 托管',manual:'手动刷新',external:'外部维护'}
 function when(at:number|null|undefined){return at?new Date(at*1000).toLocaleString():'尚未成功'}
 async function rotate(){
  if(!confirm('更换统一订阅密钥？所有使用统一地址的设备都要重新导入；已登记设备的独立地址不受影响。'))return
  try{await api('subscription/rotate',{});notify('统一密钥已更换');await refresh()}catch(e){error=(e as Error).message}
 }
 async function toggleAuto(){
  try{await api('automation',{enabled:!workspace.auto.enabled});await refresh()}catch(e){error=(e as Error).message}
 }
</script>
<div class="title"><div><h1>系统维护</h1></div><span class="version"><i></i> 生效版本 #{workspace.live?.id}</span></div>
{#if error}<div class="error" role="alert">{error}</div>{/if}
<SectionNav label="维护项目" items={sections} value={view} choose={x=>view=x}/>
{#if view==='发布与状态'}
<section class="panel"><div class="sectionhead"><div><h3>发布</h3><p>草稿 {workspace.revision} · 生效 #{workspace.live?.id} · 自动发布{workspace.auto.enabled?'已开启':'已暂停'}</p></div>
 <div class="actions"><button disabled={busy} onclick={toggleAuto}>{workspace.auto.enabled?'暂停自动发布':'开启自动发布'}</button><button class="solid" disabled={busy} onclick={()=>go('publish')}>校验并发布</button></div></div>
 {#if workspace.auto.error}<p class="error">{workspace.auto.error}</p>{/if}
 <div class="actions"><button disabled={busy} onclick={()=>go('preview')}>查看配置差异</button><button disabled={busy} onclick={()=>go('candidate')}>试构建全部配置</button><button disabled={busy} onclick={()=>go('yaml')}>查看候选 YAML</button></div>
</section>
{:else if view==='节点来源'}
<section class="panel"><div class="sectionhead"><div><h3>节点来源</h3><p>托管来源按周期刷新；失败保留上一次可用快照。</p></div><button class="solid" onclick={()=>go('source')}>添加来源</button></div>
 {#if workspace.sources.length}
 <div class="list">{#each workspace.sources as s}<article><div><b>{s.name}</b>
  <small>{labels[s.maintenance]||s.maintenance} · 每 {Math.round((s.interval||21600)/3600)} 小时{s.interval&&s.interval<3600?'（'+(s.interval||0)+' 秒）':''} · {s.snapshot_count||0} 个节点</small>
  <small>{s.pending?'等待首次刷新':'上次成功 '+when(s.checked)}</small>
  {#if s.issue}<small class="error" role="status">{s.issue}</small>{/if}</div>
  <div class="rowbtn"><button disabled={busy} onclick={()=>go('source',s.id)}>设置</button><button disabled={busy} onclick={()=>go('source-refresh',s.id)}>立即刷新</button><button disabled={busy} onclick={()=>go('source-detach',s.id)}>解除绑定</button><button disabled={busy} onclick={()=>go('source-remove',s.id)}>删除</button></div></article>{/each}</div>
 {:else}<p class="intro">还没有来源。到「设备管理」首次接入，或在「节点管理」手动录入自建节点。</p>{/if}
 <p class="intro">已经在别处（例如路由器插件或外部定时任务）维护的来源请标为“外部维护”，Studio 不会接管它的刷新。</p>
</section>
{:else if view==='历史记录'}
 <div class="log-switch" role="group" aria-label="记录类型">{#each ['发布记录','操作记录'] as x}<button class:chosen={log===x} aria-pressed={log===x} onclick={()=>log=x}>{x}</button>{/each}</div>
 {#if log==='发布记录'}
<LogList kind="releases" role={workspace.role} live={workspace.live.id} revision={workspace.revision} restore={id=>go('rollback',String(id))} onclear={clearedReleases}/>
 {:else}<LogList refreshKey={logUpdate} kind="events" role={workspace.role} live={workspace.live.id} revision={workspace.revision}/>{/if}
{:else if view==='系统设置'&&workspace.role==='admin'}
<section class="panel"><div class="sectionhead"><div><h3>地址与密钥</h3><p>统一地址共用一枚密钥；给长期设备登记独立地址后，撤销一台不影响其他设备。</p></div><button disabled={busy} onclick={rotate}>更换统一密钥</button></div>
 <p class="intro">换客户端格式时，请到「设备管理 → 更多 → 设置」里为这台设备更换令牌并重新导入，旧地址不会突然收到另一种语法。</p>
</section>
{/if}
{#if view==='发布与状态'||view==='系统设置'}<Operations {view} {workspace} {notify} {refresh}/>{/if}
