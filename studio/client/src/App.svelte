<script lang="ts">
 import {onMount} from 'svelte'
 import {api,entries,type State,type Detail,type Form} from './net'
 import {act} from './actions'
 import PoolList from './PoolList.svelte'
 import RuleCare from './RuleCare.svelte'
 import Icon from './Icon.svelte'
 import Devices from './Devices.svelte'
 import Policy from './Policy.svelte'
 import Maintain from './Maintain.svelte'
 import Replay from './Replay.svelte'
 import Subscription from './Subscription.svelte'
 import Converter from './Converter.svelte'
 import RouteArt from './RouteArt.svelte'
 import RuleRepository from './RuleRepository.svelte'
 import ClientRules from './ClientRules.svelte'
 import SortList from './SortList.svelte'
 import {engineNames,formats} from './formats'
 import Sheet from './Sheet.svelte'
 import PageList from './PageList.svelte'
 import SectionNav from './SectionNav.svelte'
 import NativeNodes from './NativeNodes.svelte'
 import {hashFor,parseHash,targetFrom,loadTarget,saveTarget,type Target,type PageName} from './target'
 const nodeTabs=['机场订阅','手动节点','共享节点池']
 const templateTabs=['模板列表','模板节点','客户端适配']
 const addActions:Record<string,string>={'规则条目':'rules-add','节点':'add-node','订阅来源':'source','远程规则':'resource-new'}
 const ruleTabs=['客户端规则','远程规则','规则条目','仓库规则集','规则体检']
 let s=$state<State|null>(null), d=$state<Detail|null>(null),page=$state<PageName>('devices'),asset=$state(ruleTabs[0]),pid=$state(''),tid=$state(''),query=$state(''),msg=$state(''),err=$state(''),busy=$state(false),ready=$state(false),form=$state<Form|null>(null),replayOpen=$state(false)
 let target=$state<Target>(loadTarget()),selGroup=$state(''),serial=0;let timer:ReturnType<typeof setTimeout>
 const pages:[PageName,string][]=[['devices','配置管理'],['nodes','节点管理'],['policy','分流策略'],['rules','规则管理'],['templates','平台模板'],['maintain','系统维护']]
 let policyView=$state('上网偏好')
 const configViews:Record<string,PageName>={'生成订阅':'subscription','我的配置':'devices','订阅转换':'converter'}
 let navPage=$derived(page==='platform'?'templates':['subscription','converter'].includes(page)?'devices':page)
 let routerPreset=$state(false),expandedNav=$state(false),scopeOpen=$state(false),detailPending=$state(false),detailScope=''
 const visiblePages=$derived(pages.filter(([k])=>s?.role==='admin'||!['devices','subscription','converter'].includes(k)))
 const primaryTabs=$derived(visiblePages.slice(0,3).map(([k])=>k))
 let theme=$state(document.documentElement.dataset.theme||'dark')
 function switchTheme(){theme=theme==='dark'?'light':'dark';document.documentElement.dataset.theme=theme;try{localStorage.setItem('studio.theme',theme)}catch{}}
 let healthFilter=$state(''), ruleDest=$state('')
 const healthLabel:Record<string,string>={ok:'已通过',failed:'连接失败',unreachable:'地址不可达',unsupported:'无法检测',private:'内网专用',pending:'待检测',stale:'检测已过期'}
 function destination(line:string){const cols=line.split(',');while(cols.length>1&&['no-resolve','no-track','pre-matching','src'].includes(cols.at(-1)!.trim().toLowerCase()))cols.pop();return cols.at(-1)?.trim()}
 const osOrder=['windows','macos','tvos','ios','android']
 const orderProfiles=(x:State)=>entries(x.profiles).sort((a,b)=>(osOrder.includes(a[1].platform)?osOrder.indexOf(a[1].platform):99)-(osOrder.includes(b[1].platform)?osOrder.indexOf(b[1].platform):99))
 let profile=$derived(s?.profiles[target.profile]),network=$derived(s?.networks[target.network]),dirty=$derived(s?.revision!==s?.live.revision)
 const notify=(v:string)=>{msg=v;clearTimeout(timer);timer=setTimeout(()=>msg='',4800)}
 function adapter(){const p=s?.profiles[target.profile];if(!p)return '';return p.adapters[target.engine]||p.adapters.stash||p.adapters.mihomo||Object.values(p.adapters)[0]||''}
 function navigate(next:PageName,partial:Partial<Target>={}){
  routerPreset=false
  const from=page
  const merged:Target={...target,...partial}
  if((partial.profile||partial.engine||partial.network)&&!('device' in partial))merged.device=undefined
  const p=s?.profiles[merged.profile]
  if(p&&!formats(p).includes(merged.engine))merged.engine=p.adapters.stash?'stash':p.adapters.mihomo?'mihomo':Object.keys(p.adapters)[0]||merged.engine
  if(s&&!s.networks[merged.network])merged.network='default'
  if(s&&(next==='templates'||next==='platform')&&!s.profiles[merged.profile]){
   const first=orderProfiles(s)[0]
   if(first){merged.profile=first[0];merged.engine=first[1].adapters.stash?'stash':Object.keys(first[1].adapters)[0]||merged.engine}
  }
  target=merged;saveTarget(merged)
  expandedNav=false;page=next;query='';healthFilter='';ruleDest='';err=''
  syncSection(next,from)
  if(location.hash!==hashFor(next,merged))history.pushState(null,'',hashFor(next,merged))
  window.scrollTo(0,0);void detail()
 }
 function syncSection(next:PageName,from:PageName){
  if(next!==from){scopeOpen=false;policyView='上网偏好'}
  if(next==='templates'&&(from!==next||!templateTabs.includes(asset)))asset=templateTabs[0]
  if(next==='rules'&&(from!==next||!ruleTabs.includes(asset)))asset=ruleTabs[0]
  if(next==='nodes'&&(from!==next||!nodeTabs.includes(asset)))asset=nodeTabs[0]
  if(next!=='rules')replayOpen=false
 }
 function chooseSection(x:string){scopeOpen=false;asset=x;query='';ruleDest='';healthFilter=''}
 function changeProfile(id:string){const pf=s?.profiles[id];if(pf)navigate(page,{profile:id,engine:pf.adapters[target.engine]?target.engine:pf.adapters.stash?'stash':Object.keys(pf.adapters)[0]||'mihomo'})}
 function readhash(){expandedNav=false;const {page:name,params}=parseHash(location.hash);routerPreset=name==='subscription'&&params.get('use')==='router-nodes';if(s&&s.role!=='admin'&&['devices','subscription','converter'].includes(name)){navigate('maintain');return}if(page==='policy'&&name==='policy'&&(params.get('engine')!==target.engine||params.get('profile')!==target.profile))policyView='上网偏好';if(page!==name){query='';healthFilter='';ruleDest='';err=''}syncSection(name,page);target=targetFrom(params,target);saveTarget(target);page=name;void detail()}
 async function reload(){
  const initial=!s;const x=await api<State>('state');s=x
  if(initial&&!location.hash&&x.role==='admin'&&x.pool_count){page='subscription';history.replaceState(null,'',hashFor(page,target))}
  if(!x.profiles[target.profile]&&!(x.publishedProfiles||[]).includes(target.profile)){const first=orderProfiles(x)[0];if(first)target={...target,profile:first[0],engine:first[1].adapters.stash?'stash':Object.keys(first[1].adapters)[0]}}
  if(!x.networks[target.network])target={...target,network:'default'}
  saveTarget(target)
  const named=new URLSearchParams(location.hash.split('?')[1]||'').get('profile')
  const known=(id:string)=>Boolean(x.profiles[id])||(x.publishedProfiles||[]).includes(id)
  if(named&&!known(named)){err='此页面引用的目标不存在或已被删除，已回到配置管理。';target={...target,profile:orderProfiles(x)[0]?.[0]||target.profile};page='devices';history.replaceState(null,'',hashFor('devices',{...target,device:undefined}))}
  if(x.role!=='admin'&&['devices','subscription','converter'].includes(page))page='maintain'
  await detail()
 }
 async function detail(){
  if(!s||!target.profile)return
  pid=target.profile;tid=adapter()
  const i=++serial
  const scope=JSON.stringify([tid,target.network])
  if(scope!==detailScope){detailScope=scope;d=null}
  detailPending=!!tid
  if(!tid)return
  try{const result=await api<Detail>('templates/'+tid+'?network='+encodeURIComponent(target.network));if(i===serial){d=result;if(!result.groups.some(g=>g.name===selGroup))selGroup=result.groups[0]?.name||''}}
  catch(e){if(i===serial){d=null;err=(e as Error).message}}finally{if(i===serial)detailPending=false}
 }
 async function choose(id:string){const p=s?.profiles[id];if(!p)return;navigate('platform',{profile:id,engine:p.adapters.stash?'stash':Object.keys(p.adapters)[0]})}
 function allowed(action:string){if(!s)return false;if(s.role==='admin')return true
  if(['rule-refs','node-refs','rules-export','rules-conflicts','preview'].includes(action))return true
  if(action==='candidate')return ['editor','publisher'].includes(s.role)
  if(action==='publish'||action==='rollback')return s.role==='publisher'
  return s.role==='editor'&&!['sub-rotate','auto','yaml','ai'].includes(action)}
 const noDetail=['publish','rollback','auto','candidate','yaml','preview','sub-rotate','device-new','device-edit','device-preference','device-feedback','source','source-refresh','source-detach','source-remove','add-node']
 async function go(action:string,id=''){if(!s||busy)return;if(!d&&!noDetail.includes(action))return;if(!allowed(action)){err='当前角色无权执行此操作';return}err='';busy=true;try{await act(action,id,{s,d:d as Detail,profile:target.profile,target:tid,network:target.network,engine:target.engine,open:f=>form=f,refresh:reload,notify})}catch(e){err=(e as Error).message}finally{busy=false}}
 async function inspectNode(t:string,action:string,id:string){
  if(!s||!allowed(action)||busy)return
  busy=true;err=''
  try{const dl=await api<Detail>('templates/'+t);const pf=Object.entries(s.profiles).find(([,v])=>Object.values(v.adapters).includes(t))?.[0]||target.profile
   await act(action,id,{s,d:dl,profile:pf,target:t,network:'default',engine:dl.engine,open:f=>form=f,refresh:reload,notify})
  }catch(e){err=(e as Error).message}finally{busy=false}
 }
 async function signin(e:SubmitEvent){e.preventDefault();err='';busy=true;try{await api('login',Object.fromEntries(new FormData(e.currentTarget as HTMLFormElement)));await reload()}catch(x){err=(x as Error).message}finally{busy=false}}
 onMount(()=>{readhash();window.addEventListener('hashchange',readhash);window.addEventListener('popstate',readhash);reload().catch(e=>{if(e.message!=='请登录')err=e.message}).finally(()=>ready=true);return()=>{window.removeEventListener('hashchange',readhash);window.removeEventListener('popstate',readhash)}})
 $effect(()=>{
  if(!s?.sources.some(x=>x.pending))return
  let reading=false,active=true
  const poll=setInterval(async()=>{if(reading||!active||busy||form)return;reading=true
   try{const next=await api<State>('state');if(active){s=next;if(!next.sources.some(x=>x.pending))await detail()}}catch{/* A later poll retries. */}finally{reading=false}},5000)
  return()=>{active=false;clearInterval(poll)}
 })
 $effect(()=>{
  if(!['nodes','devices','policy','subscription'].includes(page))return
  const timer=setInterval(()=>{if(!document.hidden&&!form&&!busy)s&&api<State>('state').then(x=>{s=x}).catch(()=>{})},12000)
  return()=>clearInterval(timer)
 })
 async function logout(){await api('logout',{});s=null;d=null;form=null}
</script>
<svelte:window onkeydown={e=>{if(e.key==='Escape'&&expandedNav){expandedNav=false;document.querySelector<HTMLButtonElement>('.nav-more')?.focus()}}} onpointerdown={e=>{if(expandedNav&&e.target instanceof Element&&!e.target.closest('.sidebar'))expandedNav=false}}/>
<svelte:head><title>MagicPanel Studio · 分流工作室</title></svelte:head>
{#snippet contextPicker(showNetwork=true)}
 <div class="filters"><label>平台模板<select aria-label="平台模板" value={target.profile} onchange={e=>changeProfile(e.currentTarget.value)}>{#each orderProfiles(s!) as [id,x]}<option value={id}>{x.name}</option>{/each}</select></label>
 {#if profile}<label>基础格式<select aria-label="基础格式" value={tid} onchange={e=>{const eng=Object.keys(profile!.adapters).find(k=>profile!.adapters[k]===e.currentTarget.value)||target.engine;navigate(page,{engine:eng})}}>{#each entries(profile.adapters) as [eng,id]}<option value={id}>{engineNames[eng]||eng}</option>{/each}</select></label>{/if}
 {#if showNetwork}<label>线路方案<select aria-label="线路方案" value={target.network} onchange={e=>navigate(page,{network:e.currentTarget.value})}>{#each entries(s!.networks) as [id,n]}<option value={id}>{n.name}</option>{/each}</select></label>{/if}</div>
{/snippet}
{#snippet listScope(showNetwork=true)}
 <details class="scope-picker" bind:open={scopeOpen}><summary><b>筛选范围</b><span>{profile?.name||target.profile} · {engineNames[target.engine]||target.engine}{showNetwork?' · '+(network?.name||target.network):''}</span></summary>{@render contextPicker(showNetwork)}</details>
{/snippet}
{#snippet themeButton()}<button class="theme-button" aria-label={theme==='dark'?'切换浅色模式':'切换暗色模式'} title={theme==='dark'?'切换浅色模式':'切换暗色模式'} onclick={switchTheme}><Icon name={theme==='dark'?'sun':'moon'} size={18}/></button>{/snippet}
{#snippet brand()}<span class="brandmark"><svg viewBox="0 0 30 30" aria-hidden="true"><path d="m4 20 7-12 4 7 4-7 7 12M10 20l5-8 5 8" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linejoin="round" stroke-linecap="round"/></svg></span><b>MagicPanel</b><span class="brand-sub">Studio</span>{/snippet}
{#snippet ruleList(activeTab:string)}
 {#if activeTab==='客户端规则'}<ClientRules workspace={s!} {target} onTarget={t=>navigate('rules',t)} refresh={reload} {notify} {go}/>
 {:else if activeTab==='客户端适配'}<NativeNodes workspace={s!} refresh={reload} {notify}/>
 {:else if activeTab==='仓库规则集'}{@render listScope()}{#if tid}<RuleRepository workspace={s!} target={tid} refresh={reload} {notify}/>{:else}<p class="intro">此平台没有可编辑的基础模板；仓库规则请到对应平台的模板中管理。</p>{/if}
 {:else if !d&&activeTab!=='订阅来源'}{@render listScope()}<p class="intro">{detailPending?'正在读取模板…':tid?'模板未能加载，请重新加载。':'此平台没有可编辑的基础模板。请选择其他平台模板。'}</p>
 {:else}{#if activeTab!=='订阅来源'}{@render listScope(activeTab!=='远程规则')}{/if}
 {#if activeTab==='远程规则'}<p class="intro">这里列出网址、仓库和本地快照提供的规则集。匹配顺序按基础模板单独保存。</p>{/if}
 <div class="inventory-search"><input aria-label="搜索" placeholder={'搜索'+activeTab} bind:value={query}>
 {#if activeTab==='规则条目'}<label class="list-filter">按流量去向筛选<select bind:value={ruleDest}><option value="">全部策略</option>{#each [...new Set(d!.order.map(k=>destination(d!.resolved_rules?.[k]||s!.rules[k])))].filter(Boolean) as dest}<option value={dest}>{dest}</option>{/each}</select></label>{/if}
 {#if activeTab==='节点'}<label class="list-filter">按检测结果筛选<select bind:value={healthFilter}><option value="">全部节点</option>{#each Object.entries(healthLabel) as [value,label]}<option {value}>{label}</option>{/each}</select></label>{/if}
 <button class="solid" disabled={!allowed(addActions[activeTab])} onclick={()=>go(addActions[activeTab])}>＋ 添加{activeTab==='订阅来源'?'机场订阅':activeTab}</button></div>
 <div class="rule-toolbar" role="group" aria-label="列表操作">
 {#if ['admin','editor'].includes(s!.role)}{#key activeTab+tid+target.network}<SortList kind={({规则条目:'rules',节点:'nodes',订阅来源:'sources',远程规则:'resources'} as Record<string,string>)[activeTab]} label={activeTab==='远程规则'?'调整列表顺序':'手动排序'} template={['规则条目','节点'].includes(activeTab)?tid:''} refresh={reload} {notify} hint={activeTab==='规则条目'?'调整当前基础模板的匹配顺序。运营商线路的置顶和省略规则仍然优先；兜底固定在末尾。':activeTab==='节点'?'调整当前基础模板中的节点顺序。策略组的首选出口保持不变。':'调整列表的显示顺序。匹配优先级和刷新设置保持不变。'}/>{#if activeTab==='远程规则'}<SortList kind="rule-refs" template={tid} label="调整引用顺序" hint="只移动此基础模板的 RULE-SET 引用。其他规则保持原位，线路的置顶和省略设置仍然有效。发布后客户端按新顺序匹配。" refresh={reload} {notify}/>{/if}{/key}{/if}
 {#if activeTab==='节点'}<button disabled={!allowed('node-form')} onclick={()=>go('node-form')}>手动录入</button><button disabled={!allowed('node-check')} onclick={()=>go('node-check')}>重新检测本模板</button>{/if}
 {#if activeTab==='规则条目'}<button disabled={!allowed('rules-batch')} onclick={()=>go('rules-batch')}>批量导入</button><button disabled={!allowed('rules-export')} onclick={()=>go('rules-export')}>导出当前规则</button><button disabled={!allowed('rules-conflicts')} onclick={()=>go('rules-conflicts')}>检查规则冲突</button>{/if}</div>
 {#key JSON.stringify([activeTab,tid,target.network,query,ruleDest,healthFilter])}
 {#if activeTab==='规则条目'}<PageList items={d!.order.map((k,i)=>({k,i,v:d!.resolved_rules?.[k]||s!.rules[k]})).filter(x=>x.v?.toLowerCase().includes(query.toLowerCase())&&(!ruleDest||destination(x.v)===ruleDest))} label={activeTab} unit="条规则" empty="没有符合条件的规则。">{#snippet children(x)}<article><span class="num">{x.i+1}</span><div><b class="code">{x.v}</b>{#if s!.rule_state?.[x.k]?.disabled}<small>已停用</small>{/if}</div><div class="rowbtn"><button disabled={!allowed('rule-refs')} onclick={()=>go('rule-refs',x.k)}>引用</button><button disabled={!allowed('rule-edit')} onclick={()=>go('rule-edit',x.k)}>编辑</button>{#if !/^(MATCH|FINAL),/.test(x.v)}<button disabled={!allowed('rule-toggle')} onclick={()=>go('rule-toggle',x.k)}>{s!.rule_state?.[x.k]?.disabled?'启用':'停用'}</button>{/if}<button disabled={!allowed('rule-del')} onclick={()=>go('rule-del',x.k)}>删除</button></div></article>{/snippet}</PageList>
 {:else if activeTab==='节点'}<PageList items={d!.nodes.filter(x=>(x.alias||x.name).includes(query)&&(!healthFilter||x.health===healthFilter))} label={activeTab} unit="个节点" empty="此模板没有匹配的节点。可导入节点链接或节点 YAML。">{#snippet children(x)}<article><div><b>{x.alias||x.name}</b><small>{x.type} · {x.source||'手动维护'}{x.disabled?' · 已停用':''}</small><small>{x.queued?'等待复检 · ':''}{healthLabel[x.health||'pending']}{x.health==='ok'?' · '+x.ms+' ms':''}{x.checked?' · '+new Date(x.checked*1000).toLocaleString():''}</small></div><div class="rowbtn">{#if !x.disabled&&x.health!=='private'}<button disabled={!allowed('node-check')||x.queued} onclick={()=>go('node-check',x.id)}>检测</button>{/if}<button disabled={!allowed('node-refs')} onclick={()=>go('node-refs',x.id)}>引用</button>{#if !x.source}<button disabled={!allowed('node-edit')} onclick={()=>go('node-edit',x.id)}>编辑</button><button disabled={!allowed('node-delete')} onclick={()=>go('node-delete',x.id)}>删除</button>{:else}<button disabled={!allowed('node-alias')} onclick={()=>go('node-alias',x.id)}>别名</button>{/if}<button disabled={!allowed('node-toggle')} onclick={()=>go('node-toggle',x.id)}>{x.disabled?'启用':'停用'}</button></div></article>{/snippet}</PageList>
 {:else if activeTab==='订阅来源'}<PageList items={s!.sources.filter(x=>x.name.includes(query))} label={activeTab} unit="个来源" empty="尚无匹配的来源。添加订阅后可手动或定时刷新。">{#snippet children(x)}<article><div><b>{x.name}</b><small>{x.maintenance==='studio'?'Studio 托管':x.maintenance==='external'?'外部维护':x.managed?'自动刷新':'手动刷新'} · {x.snapshot_count||0} 个节点{x.checked?' · 上次检查 '+new Date(x.checked*1000).toLocaleString():''}</small>{#if x.incompatible&&Object.values(x.incompatible).some(Number)}<small>按引擎排除：{Object.entries(x.incompatible).filter(([,n])=>Number(n)>0).map(([k,n])=>k+' '+n+' 个').join('、')}</small>{/if}{#if x.pending}<small>等待刷新</small>{/if}{#if x.issue}<small class="error">{x.issue}</small>{/if}</div><div class="rowbtn"><button disabled={!allowed('source')} onclick={()=>go('source',x.id)}>设置</button><button disabled={busy||!allowed('source-refresh')} onclick={()=>go('source-refresh',x.id)}>立即刷新</button><button disabled={!allowed('source-detach')} onclick={()=>go('source-detach',x.id)}>解除绑定</button><button disabled={busy||!allowed('source-remove')} onclick={()=>go('source-remove',x.id)}>删除来源</button></div></article>{/snippet}</PageList>
 {:else}<PageList items={s!.resources.filter(x=>x.name.includes(query))} label={activeTab} unit="个规则集" empty="没有符合条件的远程规则。">{#snippet children(x)}<article><div><b>{x.name}</b><small>{x.format} · {x.behavior} · {x.maintenance==='studio'?'每日刷新':x.remote?'手动刷新':'本地快照'}</small>{#if x.issue}<small class="error">{x.issue}</small>{/if}</div><div class="rowbtn">{#if x.kind==='repo'}<button onclick={()=>asset='仓库规则集'}>管理仓库</button>{:else}{#if x.format==='yaml'}<button disabled={!allowed('resource-edit')} onclick={()=>go('resource-edit',x.name)}>编辑</button>{/if}<button disabled={!allowed('resource-new')} onclick={()=>go('resource-new',x.name)}>设置</button>{#if x.remote}<button disabled={!allowed('resource-refresh')} onclick={()=>go('resource-refresh',x.name)}>刷新</button>{/if}{/if}<button disabled={!allowed('resource-delete')} onclick={()=>go('resource-delete',x.name)}>删除</button></div></article>{/snippet}</PageList>
 {/if}{/key}{/if}
{/snippet}
{#if !s}
 <header><a href="#devices" class="logo">{@render brand()}</a>{@render themeButton()}</header>
 <main class="entry"><section class="loginart"><span class="tile"><Icon name="networks"/></span><h1>配置与订阅</h1><p>管理分流规则，为设备生成订阅。</p><RouteArt/></section><div class="signin"><h2>登录</h2><form onsubmit={signin}><label>用户名<input name="username" autocomplete="username" required></label><label>密码<input name="password" type="password" autocomplete="current-password" required></label><button class="solid" disabled={busy||!ready}>{busy?'正在登录…':'登录'}</button></form>{#if err}<p class="error" role="alert">{err}</p>{/if}</div></main>
{:else}
 <a class="skip-main" href="#main" onclick={e=>{e.preventDefault();document.querySelector<HTMLElement>('#main')?.focus()}}>跳到主要内容</a>
 <header><a href="#devices" class="logo" onclick={e=>{e.preventDefault();navigate('devices')}}>{@render brand()}</a><div class="user">{@render themeButton()}<span class="account">{s.user}</span><button class="logout" onclick={logout}>退出</button></div></header>
 <div class="layout"><aside class="sidebar"><nav aria-label="主导航" class:expanded={expandedNav}>{#each visiblePages as [key,name]}<button class:nav-extra={!primaryTabs.includes(key)} class:active={navPage===key} aria-current={navPage===key?'page':undefined} onclick={()=>navigate(key==='devices'&&s!.pool_count?'subscription':key)}><Icon name={key}/><span>{name}</span></button>{/each}<button class="nav-more" class:active={expandedNav||!primaryTabs.includes(navPage)} aria-expanded={expandedNav} onclick={()=>expandedNav=!expandedNav}><Icon name="sliders"/><span>{expandedNav?'收起菜单':'更多功能'}</span></button></nav><div class="sidehelp"><span class="dot"></span> 生效版本 #{s.live.id}</div></aside>
 <main class="workspace" id="main" tabindex="-1">{#if page==='platform'}<button class="back-link" onclick={()=>navigate('templates')}>‹ 平台模板</button>{/if}
 {#if err}<div class="error" role="alert">{err} <button onclick={()=>{err='';reload().catch(e=>err=e.message)}}>重新加载</button></div>{/if}
 {#key page+target.profile+target.engine+target.network+target.device+routerPreset}<div class="page-body" data-page={page}>
 {#if navPage==='devices'}<SectionNav label="配置用途" items={Object.keys(configViews)} value={Object.keys(configViews).find(k=>configViews[k]===page)||''} choose={k=>navigate(configViews[k])}/>{/if}
 {#if page==='devices'}
 <Devices workspace={s} {go} {notify} refresh={reload} navigate={(p,t)=>navigate(p as PageName,t)} openTarget={t=>navigate('rules',t)}/>
 {:else if page==='policy'}
 <Policy detail={d} {go} bind:view={policyView} workspace={s} {target} {notify} refresh={reload} navigate={(p,t)=>navigate(p as PageName,t)}/>
 {:else if page==='maintain'}
 <Maintain workspace={s} {go} {notify} refresh={reload} {busy}/>
 {:else if page==='subscription'}
 <Subscription {routerPreset} initial={target.profile} release={s.live.id} {notify} rotate={()=>go('sub-rotate')} onTarget={t=>navigate('rules',t)} engineHint={target.engine}/>
 {:else if page==='converter'}
 <Converter {notify}/>
 {:else if page==='templates'}
 <div class="title"><div><h1>平台模板</h1></div><div class="actions"><button class="solid" disabled={!allowed('profile-copy')} onclick={()=>go('profile-copy')}>新建模板</button><button disabled={!allowed('profile-import')} onclick={()=>go('profile-import')}>导入 YAML</button></div></div>
 <SectionNav label="模板视图" items={templateTabs} value={asset} choose={chooseSection}/>
 {#if asset==='模板节点'||asset==='客户端适配'}{@render ruleList(asset==='模板节点'?'节点':asset)}{:else}
 <div class="platforms">{#each orderProfiles(s) as [id,p]}<button class="platformcard" onclick={()=>choose(id)}><span class={'osicon '+p.platform}><Icon name={p.platform} size={25}/></span><strong>{p.name}</strong><small>{formats(p).map(k=>engineNames[k]).join(' / ')}</small><span class="cardfoot">管理模板 <Icon name="arrow" size={16}/></span></button>{/each}</div>
 <details class="template-shortcuts"><summary>跨页快捷操作</summary><div class="quick"><button onclick={()=>navigate('policy')}><Icon name="networks"/><b>调整分流策略</b><small>业务去向与线路例外</small></button><button disabled={!allowed('add-node')} onclick={()=>go('add-node')}><Icon name="library"/><b>粘贴节点</b><small>识别协议后加入策略组</small></button><button onclick={()=>navigate('devices')}><Icon name="devices"/><b>设备与地址</b><small>选择设备、客户端和线路</small></button></div></details>
 {/if}
 {:else if page==='platform'&&d&&profile}
 <div class="title"><div><h1>{profile.name}</h1></div><button onclick={()=>navigate('devices')}>设备地址</button></div>{@render contextPicker()}
 <div class="sectionhead"><h2>策略组 <small>{d.groups.length}</small></h2><div class="actions"><button disabled={!allowed('group-new')} onclick={()=>go('group-new')}>新建策略组</button><button disabled={!allowed('preview')} onclick={()=>go('preview')}>预览差异</button><button onclick={()=>navigate('rules')}>查看客户端规则</button></div>
 </div><div class="list">{#each d.groups as g}<article><div><b>{g.name}</b><small>{g.type} · {(g.proxies||[]).slice(0,4).join(' → ')}</small></div><button onclick={()=>go('group-edit',g.name)} disabled={!allowed('group-edit')||target.network!=='default'}>编辑成员</button></article>{/each}</div>
 <details><summary>更多模板操作</summary><div class="actions"><button disabled={!allowed('rules-add')} onclick={()=>go('rules-add')}>添加规则</button><button disabled={!allowed('add-node')} onclick={()=>go('add-node')}>导入节点</button><button disabled={!allowed('yaml')} onclick={()=>go('yaml')}>查看生成的 YAML</button><button onclick={()=>go('advanced')} disabled={!allowed('advanced')||target.network!=='default'}>修改引擎设置</button></div></details>
 {:else if page==='platform'}
 <div class="title"><h1>{profile?.name||'平台模板'}</h1></div>{@render contextPicker()}<p class="intro">{detailPending?'正在读取基础模板…':tid?'模板未能加载，请重新加载。':'此平台没有可编辑的基础模板，请选择其他平台。'}</p>
 {:else if page==='rules'}
 <div class="title"><div><h1>规则管理</h1></div><div class="actions"><button class:chosen={replayOpen} aria-pressed={replayOpen} onclick={()=>replayOpen=!replayOpen}>{replayOpen?'收起回放':'回放与解释'}</button><button disabled={!allowed('ai')} onclick={()=>go('ai')}><Icon name="spark" size={16}/> 配置助手</button></div></div>
 {#if replayOpen}<Replay workspace={s} {target} onTarget={t=>navigate('rules',t)} {notify}/>{:else}
 <SectionNav label="规则视图" items={ruleTabs} value={asset} choose={chooseSection}/>
 {#if asset==='规则体检'}{@render listScope()}{#if tid}<RuleCare template={tid} network={target.network} revision={s.revision} canEdit={['admin','editor'].includes(s.role)} refresh={reload} {notify}/>{/if}{:else}{@render ruleList(asset)}{/if}{/if}
 {:else if page==='nodes'}
 <div class="title"><div><h1>节点管理</h1></div><button disabled={!allowed('ai')} onclick={()=>go('ai')}><Icon name="spark" size={16}/> 配置助手</button></div>
 <SectionNav label="节点视图" items={nodeTabs} value={asset} choose={chooseSection}/>
 {#if asset==='共享节点池'||asset==='手动节点'}{#key asset}<PoolList workspace={s} manual={asset==='手动节点'} {go} inspect={inspectNode}/>{/key}{:else}{@render ruleList('订阅来源')}{/if}
 {/if}
 </div>{/key}</main></div>
{/if}
{#if form}{#key form}{@const active=form}<Sheet form={active} close={()=>{if(form===active)form=null}}/>{/key}{/if}
{#if msg}<div class="toast" role="status">{msg}</div>{/if}
