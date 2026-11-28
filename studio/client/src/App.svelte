<script lang="ts">
 import {onMount} from 'svelte'
 import {api,entries,type State,type Detail,type Form} from './net'
 import {act} from './actions'
 import Icon from './Icon.svelte'
 import Subscription from './Subscription.svelte'
 import Converter from './Converter.svelte'
 import RouteArt from './RouteArt.svelte'
 import RuleRepository from './RuleRepository.svelte'
 import ClientRules from './ClientRules.svelte'
 import SortList from './SortList.svelte'
 import {engineNames,formats} from './formats'
 import Sheet from './Sheet.svelte'
 import Operations from './Operations.svelte'
 import NativeNodes from './NativeNodes.svelte'
 const ruleTabs=['客户端规则','远程规则','规则条目','仓库规则集']
 let s=$state<State|null>(null), d=$state<Detail|null>(null),page=$state('home'),asset=$state(ruleTabs[0]),pid=$state(''),tid=$state(''),net=$state('default'),query=$state(''),msg=$state(''),err=$state(''),busy=$state(false),ready=$state(false),form=$state<Form|null>(null)
 let selGroup=$state(''), serial=0;let timer:ReturnType<typeof setTimeout>
 const pages=[['home','订阅'],['converter','订阅转换'],['templates','平台模板'],['policies','分类策略'],['networks','线路方案'],['rules','规则管理'],['nodes','节点来源'],['release','发布记录'],['system','运行状态']]
 let expandedNav=$state(false)
 const primaryTabs=['home','rules','nodes','release']
 let theme=$state(document.documentElement.dataset.theme||'dark'),subInitial=$state('')
 function switchTheme(){theme=theme==='dark'?'light':'dark';document.documentElement.dataset.theme=theme;try{localStorage.setItem('studio.theme',theme)}catch{}}
 let healthFilter=$state(''), ruleDest=$state('')
 const healthLabel:Record<string,string>={ok:'已通过',failed:'连接失败',unreachable:'地址不可达',unsupported:'无法检测',private:'内网专用',pending:'待检测',stale:'检测已过期'}
 function destination(line:string){const cols=line.split(',');while(cols.length>1&&['no-resolve','no-track','pre-matching','src'].includes(cols.at(-1)!.trim().toLowerCase()))cols.pop();return cols.at(-1)?.trim()}
 const osOrder=['windows','macos','tvos','ios','android']
 const orderProfiles=(x:State)=>entries(x.profiles).sort((a,b)=>(osOrder.includes(a[1].platform)?osOrder.indexOf(a[1].platform):99)-(osOrder.includes(b[1].platform)?osOrder.indexOf(b[1].platform):99))
 let profile=$derived(s?.profiles[pid]),network=$derived(s?.networks[net]),dirty=$derived(s?.revision!==s?.live.revision)
 const notify=(v:string)=>{msg=v;clearTimeout(timer);timer=setTimeout(()=>msg='',4800)}
 function route(v:string){expandedNav=false;if(v==='policies'&&net!=='default'){net='default';void detail()}if(s?.role&&s.role!=='admin'&&['devices','home','converter'].includes(v))v='system';if(v==='rules'&&(page!=='rules'||!ruleTabs.includes(asset)))asset=ruleTabs[0];if(v==='nodes'&&!['节点','订阅来源','客户端适配'].includes(asset))asset='节点';if(v==='devices'){subInitial=pid;v='home'}else subInitial='';page=v;query='';healthFilter='';ruleDest='';err='';location.hash=v;window.scrollTo(0,0)}
 function readhash(){expandedNav=false;const h=location.hash.slice(1)||(location.pathname==='/tools/converter'?'converter':'home');if(h==='library'){page='rules';asset=ruleTabs[0];return}if(h==='nodes'&&!['节点','订阅来源','客户端适配'].includes(asset))asset='节点';if(h==='rules'&&(page!=='rules'||!ruleTabs.includes(asset)))asset=ruleTabs[0];page=h==='devices'?'home':pages.some(([k])=>k===h)||h==='platform'?h:'home'}
 async function reload(){const x=await api<State>('state');s=x;if(x.role!=='admin'&&['home','converter'].includes(page))route('system');if(!x.profiles[pid])pid=orderProfiles(x)[0]?.[0]||'';if(!x.networks[net])net='default';await detail()}
 async function detail(){if(!s||!pid)return;const a=s.profiles[pid].adapters;tid=Object.values(a).includes(tid)?tid:Object.values(a)[0];const i=++serial;try{let result=await api<Detail>('templates/'+tid+'?network='+encodeURIComponent(net));if(i===serial){d=result;if(!result.groups.some(g=>g.name===selGroup))selGroup=result.groups[0]?.name||''}}catch(e){if(i===serial){d=null;err=(e as Error).message}}}
 async function choose(id:string){pid=id;tid='';await detail();route('platform')}
 function allowed(action:string){if(!s)return false;if(s.role==='admin')return true
  if(['rule-refs','node-refs','rules-export','rules-conflicts','preview'].includes(action))return true
  if(action==='candidate')return ['editor','publisher'].includes(s.role)
  if(action==='publish'||action==='rollback')return s.role==='publisher'
  return s.role==='editor'&&!['sub-rotate','auto','yaml','ai'].includes(action)}
 async function go(action:string,id=''){if(!s||!d||busy)return;if(!allowed(action)){err='当前角色无权执行此操作';return}err='';busy=true;try{await act(action,id,{s,d,profile:pid,target:tid,network:net,open:f=>form=f,refresh:reload,notify})}catch(e){err=(e as Error).message}finally{busy=false}}
 async function signin(e:SubmitEvent){e.preventDefault();err='';busy=true;try{await api('login',Object.fromEntries(new FormData(e.currentTarget as HTMLFormElement)));await reload()}catch(x){err=(x as Error).message}finally{busy=false}}
 onMount(()=>{readhash();window.addEventListener('hashchange',readhash);reload().catch(e=>{if(e.message!=='请登录')err=e.message}).finally(()=>ready=true);return()=>window.removeEventListener('hashchange',readhash)})
 $effect(()=>{
  if(page!=='nodes'||asset!=='订阅来源'||!s?.sources.some(x=>x.pending))return
  let reading=false,active=true
  const poll=setInterval(async()=>{if(reading||!active||busy||form)return;reading=true
   try{const next=await api<State>('state');if(active){s=next;if(!next.sources.some(x=>x.pending))await detail()}}catch{/* A later poll retries. */}finally{reading=false}},5000)
  return()=>{active=false;clearInterval(poll)}
 })
 $effect(()=>{
  if(page!=='nodes'||asset!=='节点')return
  const timer=setInterval(()=>{if(!document.hidden&&!form&&!busy)void detail()},12000)
  return()=>clearInterval(timer)
 })
 async function logout(){await api('logout',{});s=null;d=null;form=null}
</script>
<svelte:window onkeydown={e=>{if(e.key==='Escape')expandedNav=false}}/>
<svelte:head><title>MagicPanel Studio · 分流工作室</title></svelte:head>
{#snippet contextPicker(showNetwork=true)}
 <div class="filters"><label>平台模板<select aria-label="平台模板" bind:value={pid} onchange={()=>{tid='';detail()}}>{#each orderProfiles(s!) as [id,x]}<option value={id}>{x.name}</option>{/each}</select></label>
 {#if profile}<label>基础格式<select aria-label="基础格式" bind:value={tid} onchange={detail}>{#each entries(profile.adapters) as [eng,id]}<option value={id}>{engineNames[eng]||eng}</option>{/each}</select></label>{/if}
 {#if showNetwork}<label>线路方案<select aria-label="线路方案" bind:value={net} onchange={detail}>{#each entries(s!.networks) as [id,n]}<option value={id}>{n.name}</option>{/each}</select></label>{/if}</div>
{/snippet}
{#snippet themeButton()}<button class="theme-button" aria-label={theme==='dark'?'切换浅色模式':'切换暗色模式'} title={theme==='dark'?'切换浅色模式':'切换暗色模式'} onclick={switchTheme}><Icon name={theme==='dark'?'sun':'moon'} size={18}/></button>{/snippet}
{#snippet brand()}<span class="brandmark"><svg viewBox="0 0 30 30" aria-hidden="true"><path d="m4 20 7-12 4 7 4-7 7 12M10 20l5-8 5 8" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linejoin="round" stroke-linecap="round"/></svg></span><b>MagicPanel</b><span class="brand-sub">Studio</span>{/snippet}
{#if !s}
 <header><a href="#home" class="logo">{@render brand()}</a>{@render themeButton()}</header>
 <main class="entry"><section class="loginart"><span class="tile"><Icon name="networks"/></span><h1>配置与订阅</h1><p>管理分流规则，为设备生成订阅。</p><RouteArt/></section><div class="signin"><h2>登录</h2><form onsubmit={signin}><label>用户名<input name="username" autocomplete="username" required></label><label>密码<input name="password" type="password" autocomplete="current-password" required></label><button class="solid" disabled={busy||!ready}>{busy?'正在登录…':'登录'}</button></form>{#if err}<p class="error" role="alert">{err}</p>{/if}</div></main>
{:else}
 <header><a href="#home" class="logo">{@render brand()}</a><div class="user">{@render themeButton()}<span class="account">{s.user}</span><button class="logout" onclick={logout}>退出</button></div></header>
 <div class="layout"><aside class="sidebar"><small class="side-caption">工作区</small><nav aria-label="主导航" class:expanded={expandedNav}>{#each pages.filter(([k])=>s?.role==='admin'||!['home','converter'].includes(k)) as [key,name]}<button class:nav-extra={!primaryTabs.includes(key)} class:active={page===key||(key==='templates'&&page==='platform')} aria-current={page===key?'page':undefined} onclick={()=>route(key)}><Icon name={key}/><span>{name}</span></button>{/each}<button class="nav-more" class:active={expandedNav||!primaryTabs.includes(page)} aria-expanded={expandedNav} onclick={()=>expandedNav=!expandedNav}><Icon name="sliders"/><span>{expandedNav?'收起':'更多'}</span></button></nav><div class="sidehelp"><span class="dot"></span> 生效版本 #{s.live.id}</div></aside>
 <main class="workspace" id="main">{#if page==='platform'}<button class="back-link" onclick={()=>route('templates')}>‹ 平台模板</button>{/if}
 {#if err}<div class="error" role="alert">{err} <button onclick={()=>{err='';reload().catch(e=>err=e.message)}}>重新加载</button></div>{/if}
 {#key page}<div class="page-body">
 {#if page==='home'}
 <Subscription initial={subInitial} release={s.live.id} {notify} rotate={()=>go('sub-rotate')}/>
 {:else if page==='converter'}
 <Converter {notify}/>
 {:else if page==='templates'}
 <div class="title"><div><h1>平台模板</h1><p>选择平台，调整规则、策略组或引擎设置。</p></div><div class="actions"><button class="solid" disabled={!allowed('profile-copy')} onclick={()=>go('profile-copy')}>新建模板</button><button disabled={!allowed('profile-import')} onclick={()=>go('profile-import')}>导入 YAML</button></div></div>
 <div class="platforms">{#each orderProfiles(s) as [id,p]}<button class="platformcard" onclick={()=>choose(id)}><span class={'osicon '+p.platform}><Icon name={p.platform} size={25}/></span><strong>{p.name}</strong><small>{formats(p).map(k=>engineNames[k]).join(' / ')}</small><span class="cardfoot">管理模板 <Icon name="arrow" size={16}/></span></button>{/each}</div>
 <div class="sectionhead"><h2>常用操作</h2></div>
 <div class="quick"><button onclick={()=>route('networks')}><Icon name="networks"/><b>调整运营商线路</b><small>调整各线路的节点优先级</small></button><button disabled={!allowed('add-node')} onclick={()=>go('add-node')}><Icon name="library"/><b>粘贴节点</b><small>识别协议后加入策略组</small></button><button onclick={()=>route('devices')}><Icon name="devices"/><b>获取订阅地址</b><small>选择平台、客户端和线路</small></button></div>
 {:else if page==='platform'&&d&&profile}
 <div class="title"><div><h1>{profile.name}</h1><p>调整此平台的基础配置。线路偏好在「线路方案」中管理。</p></div><button onclick={()=>route('devices')}>获取订阅</button></div>{@render contextPicker()}
 <div class="actions"><button disabled={!allowed('rules-add')} onclick={()=>go('rules-add')}>添加规则</button><button disabled={!allowed('group-new')} onclick={()=>go('group-new')}>新建策略组</button><button disabled={!allowed('add-node')} onclick={()=>go('add-node')}>导入节点</button><button disabled={!allowed('preview')} onclick={()=>go('preview')}>预览差异</button><button onclick={()=>{asset='客户端规则';route('rules')}}>查看客户端规则</button></div>
 <div class="sectionhead"><h2>策略组 <small>{d.groups.length}</small></h2></div><div class="list">{#each d.groups as g}<article><div><b>{g.name}</b><small>{g.type} · {(g.proxies||[]).slice(0,4).join(' → ')}</small></div><button onclick={()=>go('group-edit',g.name)} disabled={!allowed('group-edit')||net!=='default'}>编辑成员</button></article>{/each}</div>
 <details><summary>高级配置</summary><div class="actions"><button disabled={!allowed('yaml')} onclick={()=>go('yaml')}>查看生成的 YAML</button><button onclick={()=>go('advanced')} disabled={!allowed('advanced')||net!=='default'}>修改引擎设置</button></div></details>
 {:else if page==='policies'&&d}
 <div class="title"><div><h1>分类策略</h1><p>按业务管理策略组。组内顺序决定故障切换的优先级，运营商差异在「线路方案」设置。</p></div><button class="solid" disabled={!allowed('group-new')} onclick={()=>go('group-new')}>新建策略组</button></div>{@render contextPicker(false)}
 <div class="searchline"><input aria-label="搜索策略组" placeholder="搜索策略组" bind:value={query}></div>
 <div class="list">{#each d.groups.filter(g=>g.name.includes(query)) as g}<article><div><b>{g.name}</b><small>{g.type} · {(g.proxies||[]).slice(0,4).join(' → ')}</small></div><div class="rowbtn"><button onclick={()=>{route('rules');asset='规则条目';ruleDest=g.name}}>查看规则</button><button disabled={!allowed('group-edit')} onclick={()=>go('group-edit',g.name)}>编辑成员</button><button disabled={!allowed('group-delete')} onclick={()=>go('group-delete',g.name)}>删除</button></div></article>{:else}<p class="empty">没有匹配的策略组。</p>{/each}</div>
 {:else if page==='networks'&&d&&network}
 <div class="title"><div><h1>线路方案</h1><p>选择运营商，调整这条线路使用的规则和节点。</p></div><button disabled={!allowed('network-new')} onclick={()=>go('network-new')}>＋ 新建方案</button></div>
 <div class="plans">{#each entries(s.networks) as [id,n]}<button class:chosen={net===id} onclick={()=>{net=id;detail()}}><Icon name="networks"/><b>{n.name}</b><small>{Object.keys(n.groups).length} 个策略组已调整</small></button>{/each}</div>
 <div class="sectionhead"><h2>{network.name}</h2><div class="actions"><button disabled={!allowed('network-rules')} onclick={()=>go('network-rules')}>提前或排除规则</button><button disabled={!allowed('network-dest')} onclick={()=>go('network-dest')}>修改规则去向</button></div></div>
 <div class="panel"><h3>候选节点优先级</h3><p>选定策略组后，排在前面的节点会优先参与故障切换。</p>
 <label>参考平台<select aria-label="参考平台" bind:value={pid} onchange={()=>{tid='';detail()}}>{#each orderProfiles(s) as [id,p]}<option value={id}>{p.name}</option>{/each}</select></label>
 <label>业务策略组<select aria-label="业务策略组" bind:value={selGroup}>{#each d.groups as g}<option value={g.name}>{g.name}</option>{/each}</select></label>
 <p class="route-preview">{(d.groups.find(x=>x.name===selGroup)?.proxies||[]).slice(0,8).join(' → ')||'候选节点由订阅来源提供'}</p><button class="solid" disabled={!allowed('network-group')} onclick={()=>go('network-group',selGroup)}>调整优先顺序</button></div>
 {:else if (page==='rules'||page==='nodes')&&d}
 <div class="title"><div><h1>{page==='rules'?'规则管理':'节点来源'}</h1><p>{page==='rules'?'查看客户端生效的规则，调整匹配顺序，或维护规则集。':'管理节点、检查客户端适配，或更新订阅来源。'}</p></div><button disabled={!allowed('ai')} onclick={()=>go('ai')}><Icon name="spark" size={16}/> 配置助手</button></div>
 <div class="tabs">{#each (page==='rules'?ruleTabs:['节点','订阅来源','客户端适配']) as x}<button class:chosen={asset===x} aria-pressed={asset===x} onclick={()=>{asset=x;query=''}}>{x}</button>{/each}</div>
 {#if asset==='客户端规则'}<ClientRules workspace={s} start={pid} refresh={reload} {notify}/>
 {:else if asset==='客户端适配'}<NativeNodes workspace={s} refresh={reload} {notify}/>
 {:else if asset==='仓库规则集'}{@render contextPicker()}<RuleRepository workspace={s} target={tid} refresh={reload} {notify}/>
 {:else}{#if asset!=='订阅来源'}{@render contextPicker(asset!=='远程规则')}{/if}
 {#if asset==='远程规则'}<p class="intro">这里列出网址、仓库和本地快照提供的规则集。匹配顺序按基础模板单独保存。</p>{/if}
 <div class="searchline"><input aria-label="搜索" placeholder={'搜索'+asset} bind:value={query}><button class="solid" onclick={()=>go(({'规则条目':'rules-add','节点':'add-node','订阅来源':'source','远程规则':'resource-new'} as Record<string,string>)[asset])}>＋ 添加{asset}</button></div>
 <div class="rule-toolbar" role="group" aria-label="列表操作">
 {#if ['admin','editor'].includes(s.role)}{#key asset+tid+net}<SortList kind={({规则条目:'rules',节点:'nodes',订阅来源:'sources',远程规则:'resources'} as Record<string,string>)[asset]} label={asset==='远程规则'?'调整列表顺序':'手动排序'} template={['规则条目','节点'].includes(asset)?tid:''} refresh={reload} {notify} hint={asset==='规则条目'?'调整当前基础模板的匹配顺序。运营商线路的置顶和省略规则仍然优先；兜底固定在末尾。':asset==='节点'?'调整当前基础模板中的节点顺序。策略组的首选出口保持不变。':'调整列表的显示顺序。匹配优先级和刷新设置保持不变。'}/>{#if asset==='远程规则'}<SortList kind="rule-refs" template={tid} label="调整引用顺序" hint="只移动此基础模板的 RULE-SET 引用。其他规则保持原位，线路的置顶和省略设置仍然有效。发布后客户端按新顺序匹配。" refresh={reload} {notify}/>{/if}{/key}{/if}
 {#if asset==='节点'}<button disabled={!allowed('node-form')} onclick={()=>go('node-form')}>手动录入</button><button disabled={!allowed('node-check')} onclick={()=>go('node-check')}>重新检测本模板</button>{/if}
 {#if asset==='规则条目'}<button disabled={!allowed('rules-batch')} onclick={()=>go('rules-batch')}>批量导入</button><button disabled={!allowed('rules-export')} onclick={()=>go('rules-export')}>导出当前规则</button><button disabled={!allowed('rules-conflicts')} onclick={()=>go('rules-conflicts')}>检查规则冲突</button>{/if}</div>
 {#if asset==='规则条目'}<label class="list-filter">按流量去向筛选<select bind:value={ruleDest}><option value="">全部策略</option>{#each [...new Set(d.order.map(k=>destination(d!.resolved_rules?.[k]||s!.rules[k])))].filter(Boolean) as dest}<option value={dest}>{dest}</option>{/each}</select></label>{/if}
 {#if asset==='节点'}<label class="list-filter">按检测结果筛选<select bind:value={healthFilter}><option value="">全部节点</option>{#each Object.entries(healthLabel) as [value,label]}<option {value}>{label}</option>{/each}</select></label><p class="intro">从部署服务器经节点访问 HTTPS。失败的公网节点留在草稿，恢复后可重新发布。</p>{/if}
 <div class="list">{#if asset==='规则条目'}{#each d.order.map((k,i)=>({k,i,v:d!.resolved_rules?.[k]||s!.rules[k]})).filter(x=>x.v?.toLowerCase().includes(query.toLowerCase())&&(!ruleDest||destination(x.v)===ruleDest)) as x}<article><span class="num">{x.i+1}</span><div><b class="code">{x.v}</b>{#if s.rule_state?.[x.k]?.disabled}<small>已停用</small>{/if}</div><div class="rowbtn"><button disabled={!allowed('rule-refs')} onclick={()=>go('rule-refs',x.k)}>引用</button><button disabled={!allowed('rule-edit')} onclick={()=>go('rule-edit',x.k)}>编辑</button>{#if !/^(MATCH|FINAL),/.test(x.v)}<button disabled={!allowed('rule-toggle')} onclick={()=>go('rule-toggle',x.k)}>{s.rule_state?.[x.k]?.disabled?'启用':'停用'}</button>{/if}<button disabled={!allowed('rule-del')} onclick={()=>go('rule-del',x.k)}>删除</button></div></article>{:else}<p class="empty">没有符合条件的规则。</p>{/each}
 {:else if asset==='节点'}{#each d.nodes.filter(x=>(x.alias||x.name).includes(query)&&(!healthFilter||x.health===healthFilter)) as x}<article><div><b>{x.alias||x.name}</b><small>{x.type} · {x.source||'手动维护'}{x.disabled?' · 已停用':''}</small><small>{x.queued?'等待复检 · ':''}{healthLabel[x.health||'pending']}{x.health==='ok'?' · '+x.ms+' ms':''}{x.checked?' · '+new Date(x.checked*1000).toLocaleString():''}</small></div><div class="rowbtn">{#if !x.disabled&&x.health!=='private'}<button disabled={!allowed('node-check')||x.queued} onclick={()=>go('node-check',x.id)}>检测</button>{/if}<button disabled={!allowed('node-refs')} onclick={()=>go('node-refs',x.id)}>引用</button>{#if !x.source}<button disabled={!allowed('node-edit')} onclick={()=>go('node-edit',x.id)}>编辑</button><button disabled={!allowed('node-delete')} onclick={()=>go('node-delete',x.id)}>删除</button>{:else}<button disabled={!allowed('node-alias')} onclick={()=>go('node-alias',x.id)}>别名</button>{/if}<button disabled={!allowed('node-toggle')} onclick={()=>go('node-toggle',x.id)}>{x.disabled?'启用':'停用'}</button></div></article>{:else}<p class="empty">此模板没有匹配的节点。可导入节点链接或节点 YAML。</p>{/each}
 {:else if asset==='订阅来源'}{#each s.sources.filter(x=>x.name.includes(query)) as x}<article><div><b>{x.name}</b><small>{x.managed?'自动刷新':'手动刷新'} · {x.snapshot_count||0} 个节点{x.checked?' · 上次检查 '+new Date(x.checked*1000).toLocaleString():''}</small>{#if x.pending}<small>等待刷新</small>{/if}{#if x.issue}<small class="error">{x.issue}</small>{/if}</div><div class="rowbtn"><button disabled={!allowed('source')} onclick={()=>go('source',x.id)}>设置</button><button disabled={busy||!allowed('source-refresh')} onclick={()=>go('source-refresh',x.id)}>立即刷新</button><button disabled={!allowed('source-detach')} onclick={()=>go('source-detach',x.id)}>解除绑定</button><button disabled={busy||!allowed('source-remove')} onclick={()=>go('source-remove',x.id)}>删除来源</button></div></article>{:else}<p class="empty">尚无匹配的来源。添加订阅后可手动或定时刷新。</p>{/each}
 {:else}{#each s.resources.filter(x=>x.name.includes(query)) as x}<article><div><b>{x.name}</b><small>{x.format} · {x.behavior}</small></div><div class="rowbtn">{#if x.kind==='repo'}<button onclick={()=>asset='仓库规则集'}>管理仓库</button>{:else}{#if x.format==='yaml'}<button disabled={!allowed('resource-edit')} onclick={()=>go('resource-edit',x.name)}>编辑</button>{/if}<button disabled={!allowed('resource-new')} onclick={()=>go('resource-new',x.name)}>设置</button>{#if x.remote}<button disabled={!allowed('resource-refresh')} onclick={()=>go('resource-refresh',x.name)}>刷新</button>{/if}{/if}<button disabled={!allowed('resource-delete')} onclick={()=>go('resource-delete',x.name)}>删除</button></div></article>{/each}{/if}</div>{/if}
 {:else if page==='system'}<Operations workspace={s} {notify} refresh={reload}/>
 {:else if page==='release'}
 <div class="title"><div><h1>发布记录</h1><p>查看已发布的配置，或恢复到以前的订阅版本。</p></div><button class="solid" disabled={!allowed('publish')} onclick={()=>go('publish')}>校验并发布</button></div>
 <div class="panel"><h3>{dirty?'有草稿等待发布':'草稿与生效版本一致'}</h3><p>草稿 {s.revision} · 生效 #{s.live.id} · 自动发布{s.auto.enabled?'已开启':'已暂停'}</p><div class="actions"><button disabled={!allowed('auto')} onclick={()=>go('auto')}>{s.auto.enabled?'暂停':'开启'}自动发布</button><button disabled={!allowed('preview')} onclick={()=>go('preview')}>查看配置差异</button><button disabled={!allowed('candidate')} onclick={()=>go('candidate')}>试构建全部配置</button></div>{#if s.auto.error}<p class="error">{s.auto.error}</p>{/if}</div>{@render contextPicker()}
 <div class="list">{#each s.releases as r}<article><div><b>发布 #{r.id}</b><small>{new Date(r.at*1000).toLocaleString()} · {r.actor}</small></div>{#if r.id===s.live.id}<span class="tag">生效中</span>{:else if r.unified}<button disabled={!allowed('rollback')} onclick={()=>go('rollback',String(r.id))}>恢复</button>{:else}<small>仅供查阅</small>{/if}</article>{/each}</div>{/if}
 </div>{/key}</main></div>
{/if}
{#if form}{#key form}{@const active=form}<Sheet form={active} close={()=>{if(form===active)form=null}}/>{/key}{/if}
{#if msg}<div class="toast" role="status">{msg}</div>{/if}
