<script lang="ts">
 import {onMount} from 'svelte'
 import {api,entries,lines,type State,type Business,type Intent} from './net'
 import type {Target} from './target'
 import SectionNav from './SectionNav.svelte'
 import GroupList from './GroupList.svelte'
 import type {Detail} from './net'
 import {engineNames} from './formats'
 let {workspace,target,notify,refresh,navigate,go,detail,view=$bindable('上网偏好')}:{go:(action:string,id?:string)=>void,detail:Detail|null,view?:string,workspace:State,target:Target,notify:(v:string)=>void,refresh:()=>Promise<void>,navigate:(page:string,t?:Partial<Target>)=>void}=$props()
 type Row={id?:string,group?:string,name:string,domains:string,process:string,must:boolean}
 let rows=$state<Row[]>([]),mode=$state<Intent['mode']>('proxy'),plan=$state<any>(null),error=$state(''),busy=$state(false)
 let tuning=$state<any>(null),tuneErr=$state(''),planErr=$state(''),networkChoice=$state(''),groupChoice=$state(''),preferText=$state(''),netType=$state(''),lastApply=$state<any>(null)
 const refs=$derived(entries(workspace.profiles).flatMap(([profile,p])=>entries(p.adapters).map(([engine,id])=>({profile,engine,id,label:p.name+' / '+(engineNames[engine]||engine)}))))
 const tid=$derived(workspace.profiles[target.profile]?.adapters[target.engine]||'')
 const groups=$derived(workspace.templates.find(t=>t.id===tid)?.groups||[])
 const groupSel=$derived(groups.includes(groupChoice)?groupChoice:groups[0]||'')
 const netSel=$derived(networkChoice||target.network)
 function pick(id:string){const ref=refs.find(r=>r.id===id);if(ref)navigate('policy',{profile:ref.profile,engine:ref.engine})}
 // Polls replace the workspace object even when the saved preference is identical.
 let savedPreference=$derived(JSON.stringify(workspace.intent))
 $effect(()=>{const saved:Intent=JSON.parse(savedPreference);mode=saved.mode
  rows=(saved.business||[]).map(b=>({id:b.id,group:b.group===b.name?undefined:b.group,name:b.name,domains:(b.domains||[]).join('\n'),process:(b.process||[]).join('\n'),must:!!b.must}))})
 onMount(()=>{void loadPlan();void loadTuning()})
 async function loadPlan(){planErr='';if(!tid){plan=null;return}try{plan=await api('plan?'+new URLSearchParams({template:tid,network:target.network}))}catch(e){plan=null;planErr=(e as Error).message}}
 async function loadTuning(){tuneErr='';try{tuning=await api('tuning')}catch(e){tuneErr=(e as Error).message}}
 function addRow(){rows=[...rows,{name:'',domains:'',process:'',must:true}]}
 function removeRow(i:number){rows=rows.filter((_,k)=>k!==i)}
 async function saveIntent(){
  busy=true;error=''
  try{
   const business:Business[]=rows.filter(r=>r.name.trim()).map(r=>({id:r.id,group:r.group,name:r.name.trim(),domains:lines(r.domains),process:lines(r.process),must:r.must}))
   await api('edit',{revision:workspace.revision,op:'intent_save',data:{mode,business}})
   await refresh();await loadPlan();notify('上网偏好已写入草稿')
  }catch(e){error=(e as Error).message}finally{busy=false}
 }
 // State is polled; only change the inputs when the selected override itself changes.
 const savedGroup=$derived(JSON.stringify([netSel,groupSel,workspace.networks[netSel]?.groups?.[groupSel]||null]))
 $effect(()=>{
  const g=JSON.parse(savedGroup)[2]
  preferText=(g?.prefer||[]).join('\n');netType=g?.type||''
 })
 async function saveNetworkGroup(){
  if(!groupSel)return
  busy=true;error=''
  try{
   await api('edit',{revision:workspace.revision,op:'network_save',data:{id:netSel,name:workspace.networks[netSel].name,group:groupSel,type:netType,prefer:lines(preferText)}})
   await refresh();await loadPlan();notify('线路例外已保存')
  }catch(e){error=(e as Error).message}finally{busy=false}
 }
 async function applySuggestion(s:any){
  busy=true;error=''
  try{
   const r=await api('tuning/apply',{revision:workspace.revision,template:s.template,rule:s.rule_id,to:s.to})
   lastApply={...r,template:s.template,rule:s.rule}
   await refresh();await loadTuning();notify('已写入草稿：'+r.preview.moved.length+' 条规则移动，样例首命中未变化')
  }catch(e){error=(e as Error).message}finally{busy=false}
 }
 async function revertSuggestion(){
  if(!lastApply)return
  busy=true;error=''
  try{
   await api('edit',{revision:workspace.revision,op:'rule_order',data:{template:lastApply.template,order:lastApply.previous}})
   lastApply=null;await refresh();await loadTuning();notify('已撤回调序')
  }catch(e){error=(e as Error).message}finally{busy=false}
 }
 function sampleText(result:any){
  if(!result)return '—'
  if(result.status==='undecidable')return '不确定：'+(result.reason||'缺少条件')
  if(result.status!=='match')return '未命中'
  return (result.destination||target_of(result.rule)||'')+(result.egress?.length?' → '+result.egress.slice(0,2).join(' / '):'')
 }
 function target_of(line:string){const parts=(line||'').split(',');return parts[parts.length-1]}
</script>
<div class="title"><div><h1>分流策略</h1></div><span class="version">{workspace.intent?.mode_name||'默认代理'}</span></div>
<SectionNav label="分流任务" items={['上网偏好','节点分组','策略分组','线路例外','调序建议']} value={view} choose={x=>view=x}/>
{#if error}<div class="error" role="alert">{error}</div>{/if}
{#if view==='上网偏好'}
<section class="panel">
 <div class="filters"><label>偏好<select aria-label="偏好" bind:value={mode}><option value="direct">纯直连</option><option value="proxy">默认代理</option><option value="split">按业务分流</option></select></label>
 <label>参照目标<select aria-label="参照目标" value={tid} onchange={e=>pick(e.currentTarget.value)}>{#if !tid}<option value="">选择可预览的基础模板</option>{/if}{#each refs as ref}<option value={ref.id}>{ref.label}</option>{/each}</select></label></div>
 {#if !tid}<p class="intro">当前客户端没有独立的草稿模板。可选择基础模板预览草稿，或到「规则管理」查看这个客户端已发布的规则。</p>{/if}
 {#if planErr}<div class="error" role="alert">分流预览未能加载：{planErr} <button onclick={loadPlan}>重试预览</button></div>{/if}
 {#if mode==='split'}
 <div class="list">{#each rows as row,i}<article><div>
  <label>业务名称<input bind:value={row.name} placeholder="例如：会议"></label>
  <label>域名（每行一个）<textarea rows="3" bind:value={row.domains} placeholder="meet.example"></textarea></label>
  <label>桌面进程（可留空，仅桌面客户端生效）<textarea rows="2" bind:value={row.process} placeholder="Zoom.exe"></textarea></label>
  <label class="sort-check"><input type="checkbox" bind:checked={row.must}> 这个业务必须走代理组，不可回退直连</label>
 </div><div class="rowbtn"><button onclick={()=>removeRow(i)}>移除</button></div></article>{/each}</div>
 <div class="actions"><button onclick={addRow}>添加业务</button><button class="solid" disabled={busy} onclick={saveIntent}>保存偏好与业务</button></div>
 <p class="intro">业务域名来自你的输入，不会静默引入远程规则集。进程条件只在能运行桌面进程的模板上生成；iOS 等平台会显示为不支持。</p>
 {:else}
 <div class="actions"><button class="solid" disabled={busy} onclick={saveIntent}>保存偏好</button></div>
 <p class="intro">{mode==='direct'?'默认出口设为直连。发布后，「订阅地址」会检查这份配置是否仍有代理例外。':'节点优先参与默认出口，直连作为兜底。没有合格节点时不会显示“代理已就绪”。'}</p>
 {/if}
</section>
{#if plan}
<section class="panel"><div class="sectionhead"><div><h3>这份配置会怎么走</h3><p>{plan.mode_name} · {plan.template} · {workspace.networks[plan.network]?.name||plan.network}</p></div><button onclick={loadPlan}>重新计算</button></div>
 <div class="list"><article><div><b>兜底出口</b><small>{plan.default?.group||'—'} · {plan.default?.type||'内置'} · {plan.default?.first||'—'}</small><small>{plan.default?.note||''}</small></div><span class="tag">{plan.readiness?.state==='direct'?'纯直连':plan.readiness?.claimable?'可导入':'待处理'}</span></article>
 {#if plan.business?.length}{#each plan.business as b}<article><div><b>{b.name}</b><small>{b.group} · {b.members?.join(' → ')||'无候选'}{b.must?' · 必须代理':' · 允许直连'}</small>
  {#each b.samples.slice(0,4) as s}<small>{s.request} → {sampleText(s.result)}</small>{/each}
  {#if b.unsupported}<small class="error">{b.unsupported}</small>{/if}</div></article>{/each}{/if}
 </div>
 <details class="sample-details"><summary>查看匹配样例与规则来源</summary><div class="health-grid">
  {#each [['明确直连','direct'],['必须代理','proxy'],['明确拒绝','reject']] as [label,key]}
  <section class="panel"><small>{label}</small>{#if plan.examples?.[key]?.length}{#each plan.examples[key].slice(0,2) as x}<p class="code">{x.request}</p><p>{sampleText(x.result)}</p>{/each}{:else}<p>当前配置里没有这类规则。可以在「规则管理」添加，或调整上网偏好。</p>{/if}</section>
  {/each}
 </div>
 <p class="intro">{plan.samples_source}{plan.remote_rules?.length?' 引用的规则集：'+plan.remote_rules.join('、'):' 没有引用远程规则集。'}</p></details>
</section>
{/if}
{:else if view==='节点分组'||view==='策略分组'}
<label>基础模板<select aria-label="分组基础模板" value={tid} onchange={e=>pick(e.currentTarget.value)}>{#each refs as r}<option value={r.id}>{r.label}</option>{/each}</select></label>
{#if target.network!=='default'}<button onclick={()=>navigate('policy',{network:'default'})}>切换默认线路以编辑基础模板</button>{/if}
{#if detail&&tid}<GroupList {detail} nodes={view==='节点分组'} {go} edit={target.network==='default'&&['admin','editor'].includes(workspace.role)}/>{:else}<p>请先选择基础模板。</p>{/if}
{:else if view==='线路例外'}
<section class="panel"><div class="sectionhead"><div><h3>线路例外</h3><p>参照 {workspace.profiles[target.profile]?.name||target.profile} / {engineNames[target.engine]||target.engine}，只影响所选线路。</p></div></div>
 {#if !tid}<p class="intro">此客户端没有独立的草稿模板。请在「上网偏好」切换参照目标。</p>{/if}
 <div class="filters"><label>线路<select aria-label="线路" value={netSel} onchange={e=>networkChoice=e.currentTarget.value}>{#each entries(workspace.networks) as [k,n]}<option value={k}>{n.name}</option>{/each}</select></label>
 <label>业务策略组<select aria-label="业务策略组" value={groupSel} disabled={!groups.length} onchange={e=>groupChoice=e.currentTarget.value}>{#each groups as g}<option value={g}>{g}</option>{:else}<option value="">没有可选策略组</option>{/each}</select></label>
 <label>选择方式<select aria-label="选择方式" bind:value={netType}><option value="">继承模板</option><option value="select">手动选择</option><option value="fallback">按序故障切换</option><option value="url-test">延迟优选</option></select></label></div>
 <label>优先成员（每行一个，按顺序）<textarea rows="3" bind:value={preferText} placeholder="节点或 DIRECT"></textarea></label>
 <div class="actions"><button class="solid" disabled={busy||!groupSel} onclick={saveNetworkGroup}>保存线路例外</button><button onclick={()=>navigate('nodes')}>管理节点</button></div>
</section>
{:else}
<section class="panel"><div class="sectionhead"><div><h3>基于证据的调优</h3><p>只移动已被证明不会影响首命中的规则；热度不会让宽规则越过窄例外。</p></div><button onclick={loadTuning}>刷新建议</button></div>
 {#if tuneErr}<p class="error" role="alert">{tuneErr}</p>{/if}
 {#if tuning}
 <p class="intro">观测窗口 {tuning.window_days} 天 · 合计 {tuning.samples} 次命中 · 阈值 {tuning.min_hits} 次 / {tuning.min_windows} 个时间窗。{tuning.note}</p>
 {#if tuning.suggestions?.length}
 <div class="list">{#each tuning.suggestions as s}<article><div><b>{s.rule}</b><small>{s.template_name} · 第 {s.from} 位 → 第 {s.to} 位 · 跳过的 {s.passed.length} 条与它不可能匹配同一请求</small><small>证据：{s.evidence.hits} 次命中 / {s.evidence.windows} 个时间窗 · 设备 {s.evidence.devices.join('、')}</small><small>{s.why}</small></div><div class="rowbtn"><button class="solid" disabled={busy} onclick={()=>applySuggestion(s)}>写入草稿</button></div></article>{/each}</div>
 {:else}<p class="intro">{tuning.insufficient?'证据不足，不生成建议。也可以先在一台设备上开启反馈采集。':'暂时没有可证明安全的调序建议。'}</p>{/if}
 {#if tuning.diagnostics?.length}<div class="list">{#each tuning.diagnostics as d}<article><div><b>{d.rule}</b><small>前面的「{d.blocked_by.rule}」可能匹配同一请求（{d.blocked_by.hits} 次命中），前移会改变去向。</small><small>{d.why}</small></div></article>{/each}</div>{/if}
 {/if}
 {#if lastApply}<div class="panel"><div class="sectionhead"><div><h3>刚才的调整可撤回</h3><p>{lastApply.rule} · 样例首命中变化 {lastApply.preview.samples.filter((x:any)=>x.changed).length} 条</p></div><button disabled={busy} onclick={revertSuggestion}>撤回</button></div></div>{/if}
 <div class="actions"><button onclick={()=>navigate('rules')}>手工调整规则顺序</button><button onclick={()=>navigate('devices')}>设备与回执</button></div>
</section>
{/if}
