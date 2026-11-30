<script lang="ts">
 import {untrack} from 'svelte'
 import {api,entries,type Profile} from './net'
 import {clients,detected,install,isTextConfig,subscriptionAddress,type Client} from './clients'
 import {engineNames} from './formats'
 import type {Target} from './target'
 import Icon from './Icon.svelte'
 import QrShare from './QrShare.svelte'
 let {notify,rotate,initial='',release,onTarget,engineHint='',routerPreset=false}:{notify:(v:string)=>void,rotate:()=>void,initial?:string,release:number,onTarget:(t:Target)=>void,engineHint?:string,routerPreset?:boolean}=$props()
 let profiles=$state<Record<string,Profile>>({}),networks=$state<Record<string,string>>({}),stats=$state<Record<string,Record<string,{error?:string,nodes?:number,excluded?:number,empty?:number,retained_from?:number,state?:string,reason?:string,claimable?:boolean,egress?:{group?:string,type?:string,first?:string,note?:string}}>>>({})
 let pid=$state(''),app=$state(''),network=$state('default'),name=$state(''),base=$state(''),error=$state(''),shown=$state(false),sorted=$state(false),nodes=$state(false),scv=$state('inherit'),tfo=$state('inherit'),loaded=$state(false),justCopied=$state(false)
 let more=$state(false),addressOpen=$state(false)
 const osOrder=['windows','macos','ios','android','tvos','linux','openwrt']
 let p=$derived(profiles[pid]),available=$derived(clients.filter(c=>p?.adapters[c.engine]&&c.os.includes(p.platform))),client=$derived(available.find(c=>c.id===app)),engine=$derived(client?.engine||''),native=$derived(isTextConfig(engine))
 let info=$derived(p&&stats[p.adapters[engine]]?.[network])
 const onlyNodes=$derived(nodes)
 let evidence=$state<{count:number,unverified:number,incompatible:number,format:string}|null>(null),listError=$state(''),attempt=$state(0)
 $effect(()=>{
  const key=new URLSearchParams({template:pid,type:engine,network});void release;void attempt
  evidence=null;listError=''
  if(!onlyNodes||!pid||!engine)return
  let current=true
  api('subscription/nodes?'+key).then(r=>{if(current)evidence=r}).catch(e=>{if(current)listError=e.message})
  return ()=>{current=false}
 })
 function usable(artifact:typeof info,list:boolean){return !!artifact&&!artifact.error&&(list?(artifact.nodes||0)>0:!!artifact.claimable)}
 let claimable=$derived(onlyNodes?!!evidence?.count:usable(info,false))
 function clientMode(id:string,keep=false){app=id;nodes=id==='openclash'||(keep&&nodes);justCopied=false;shown=false}
 function pick(id:string,wanted=''){pid=id;if(profiles[id].platform==='linux')more=true;const pf=profiles[id],list=clients.filter(c=>c.os.includes(pf.platform)&&pf.adapters[c.engine]);const defaults:Record<string,string>={macos:'stash',ios:'stash',tvos:'stash',android:'flclash',windows:'verge',linux:'verge'};clientMode((list.find(c=>c.id===wanted)||list.find(c=>c.engine===engineHint)||list.find(c=>c.id===engineHint)||list.find(c=>c.id===defaults[pf.platform])||list[0])?.id||'')}
 type Preset={url:string,id:string,label:string,pid:string,app:string,network:string,nodes:boolean,sorted:boolean,scv:string,tfo:string,name:string}
 let presets=$state<Preset[]>([]),selected=$state(''),label=$state(''),editing=$state(false),presetErr=$state(''),deleting=$state(false),saving=$state(false)
 function restore(id:string){
  const r=presets.find(v=>v.id===id);presetErr='';deleting=false;selected=id
  if(!r){label='';return}
  if(!profiles[r.pid]||!networks[r.network]){presetErr='当前发布版本不再提供此模板或线路。';return}
  pick(r.pid,r.app);network=r.network;nodes=r.nodes;sorted=r.sorted;scv=r.scv;tfo=r.tfo;name=r.name;label=r.label
 }
 async function storePreset(remove=false,newCopy=false){
  if(saving)return;saving=true;presetErr=''
  try{const r=await api('config-presets',remove?{id:selected,delete:true}:{id:newCopy?'':selected,label:label.trim(),pid,app,engine,network,nodes,sorted,scv,tfo,name})
   presets=(await api('config-presets')).items;selected=remove?'':r.id;if(remove)label='';deleting=false;editing=false;notify(remove?'已删除个性配置，其专用地址已停用':'已保存，专用地址会跟随配置更新')
  }catch(e){presetErr=(e as Error).message}finally{saving=false}
 }
 let request=0
 async function load(){
  const serial=++request
  try{
   error='';stats={}
   const r=await api('subscription')
   if(serial!==request)return
   profiles=r.deliveryProfiles||r.profiles;networks=r.networks;base=r.base;stats=r.stats||{}
   if(!loaded||!profiles[pid]){
    let prefs:any={};try{prefs=JSON.parse(localStorage.getItem('studio.delivery')||'{}')||{}}catch{}
    if(routerPreset&&!profiles['platform-openwrt']?.adapters.mihomo)throw Error('当前发布还没有 OpenWrt 节点订阅，请先在系统维护检查发布结果。')
    const start=routerPreset?'platform-openwrt':initial||prefs.pid||'platform-'+detected()
    pick(profiles[start]?start:Object.keys(profiles)[0],routerPreset?'openclash':prefs.app)
    network=!routerPreset&&networks[prefs.network]?prefs.network:'default'
   }else{
    if(!clients.some(c=>c.id===app&&c.os.includes(profiles[pid].platform)&&profiles[pid].adapters[c.engine]))pick(pid)
    if(!networks[network])network='default'
   }
   const first=!loaded;loaded=true;presets=(await api('config-presets')).items
   if(first){const id=new URLSearchParams(location.hash.split('?')[1]||'').get('preset');if(id&&presets.some(r=>r.id===id))restore(id)}
  }catch(e){if(serial===request)error=(e as Error).message}
 }
 $effect(()=>{if(release)untrack(()=>void load())})
 $effect(()=>{if(loaded){try{localStorage.setItem('studio.delivery',JSON.stringify({pid,app,network}))}catch{}}})
 let options=$derived({base,platform:p?.platform,template:pid,network,name,nodes:onlyNodes,sorted:!native&&sorted,scv:native?'inherit':scv,tfo:engine==='mihomo'?tfo:'inherit'})
 let chosen=$derived(presets.find(v=>v.id===selected))
 let changed=$derived(!!chosen&&(chosen.pid!==pid||chosen.app!==app||chosen.network!==network||chosen.name!==name||chosen.nodes!==onlyNodes||chosen.sorted!==sorted||chosen.scv!==scv||chosen.tfo!==tfo))
 function addressFor(c:Client){
  const artifact=p&&stats[p.adapters[c.engine]]?.[network]
  if(!(onlyNodes?!!evidence?.count:usable(artifact,false)))return ''
  if(chosen)return !changed&&c.engine===engine?chosen.url:''
  return subscriptionAddress(c.engine,options)
 }
 let url=$derived(client?addressFor(client):'')
 let valid=$derived(!name.trim()||(/^[\p{L}\p{N}_ .()（）-]{1,80}$/u.test(name.trim())&&!['.','..'].includes(name.trim())))
 let shortcuts=$derived(!p||!valid||options.nodes?[]:available.map(c=>({client:c,href:install(c,p.platform,addressFor(c))})).filter(s=>s.href))
 let link=$derived(shortcuts.find(s=>s.client===client)?.href)
 let alternatives=$derived(shortcuts.filter(s=>s.client!==client))
 function chooseImport(c:Client){
  const used=options
  nodes=used.nodes;sorted=used.sorted;scv=used.scv;tfo=used.tfo;app=c.id;justCopied=false
 }
 let timer:ReturnType<typeof setTimeout>
 async function copy(){try{await navigator.clipboard.writeText(url);justCopied=true;clearTimeout(timer);timer=setTimeout(()=>justCopied=false,2000);notify('已复制订阅地址')}catch{shown=true;notify('请展开「地址与密钥」手动复制')}}
 function openRules(){if(!p)return;onTarget({profile:pid,engine,network})}
</script>
<div class="title"><div><h1>默认与自定义配置</h1></div><span class="version"><i></i> 生效 #{release}</span></div>
{#if error}<div class="error" role="alert">{error} <button onclick={load}>重试</button></div>{:else if !loaded}<div class="panel placeholder">正在读取订阅…</div>{:else}
{#if !onlyNodes&&info?.state==='direct'}<p class="intro">你的偏好是纯直连：这份配置只包含直连和明确的拒绝规则，可以立即领取。</p>{/if}
<div class="delivery-grid"><section class="setup-card">

 {#if presets.length}<label>已保存的配置<select aria-label="已保存的配置" value={selected} onchange={e=>restore(e.currentTarget.value)}><option value="">选择或新建</option>{#each presets as r}<option value={r.id}>{r.label}</option>{/each}</select></label>{/if}
 <label class="compact-platform">设备平台<select aria-label="设备平台" value={pid} onchange={e=>pick(e.currentTarget.value)}>{#each entries(profiles).sort(([,a],[,b])=>osOrder.indexOf(a.platform)-osOrder.indexOf(b.platform)) as [id,pf]}<option value={id}>{pf.name}</option>{/each}</select></label>
 <fieldset class="platform-picker"><legend>设备平台</legend><div>{#each Object.keys(profiles).filter(k=>k==='platform-'+profiles[k].platform&&(more||profiles[k].platform!=='linux')).sort((a,b)=>osOrder.indexOf(profiles[a].platform)-osOrder.indexOf(profiles[b].platform)) as id}<button aria-pressed={pid===id} class:chosen={pid===id} onclick={()=>pick(id)}><Icon name={profiles[id].platform} size={18}/>{profiles[id].name}</button>{/each}<button aria-expanded={more} onclick={()=>more=!more}>{more?'收起':'其他平台'}</button></div></fieldset>
 {#if entries(profiles).some(([id,pf])=>id!=='platform-'+pf.platform)}<label class="custom-platform">平台模板<select aria-label="平台模板" value={pid} onchange={e=>pick(e.currentTarget.value)}>{#each entries(profiles) as [id,pf]}<option value={id}>{pf.name}</option>{/each}</select></label>{/if}
 <div class="choice-row delivery-fields"><label>客户端<select aria-label="客户端" value={app} onchange={e=>clientMode(e.currentTarget.value,true)}>{#each available as c}<option value={c.id}>{c.name}</option>{/each}</select></label><label>线路方案<select aria-label="线路方案" bind:value={network}>{#each entries(networks) as [id,n]}<option value={id}>{n}</option>{/each}</select></label>
 <label>订阅内容<select aria-label="订阅内容" bind:value={nodes} onchange={()=>{shown=false;justCopied=false}}><option value={false}>完整配置（节点、策略组和规则）</option><option value={true}>仅节点（自有模板）</option></select></label></div>
 {#if onlyNodes}<p role="status">{listError?'无法读取检测结果：'+listError:!evidence?'正在核对节点…':evidence.count?'可订阅 '+evidence.count+' 个已通过检测的节点。':'暂无通过检测且适用于此引擎的节点。'}{engine==='shadowrocket'?'复制到 Shadowrocket 首页的「订阅」，不要作为完整配置导入。':native?'在 Surge 策略组的 policy-path 中使用此地址。':'仅提供 proxies；作为自有模板的节点来源。'}</p>
 {#if listError}<button onclick={()=>attempt++}>重试检测结果</button>{/if}
 {:else if info?.state&&info.state!=='ready'&&info.state!=='direct'}<p class="error" role="status">{info.claimable?'':'暂不可领取：'}{info.reason}</p>{:else if info?.state==='ready'}<p role="status">配置已就绪 · 预计出口：{info.egress?.first||'节点'}{info.egress?.note?'（'+info.egress.note+'）':''}。</p>{/if}
 {#if !onlyNodes&&info?.retained_from}<p role="status">此客户端沿用发布 #{info.retained_from} 的配置。新节点有无法等价转换的参数。</p>{/if}
 {#if !onlyNodes&&(info?.excluded||info?.empty)}<p class="error" role="status">本次未分发 {info.excluded||0} 个节点。{!onlyNodes&&info.empty?info.empty+' 个组暂无候选，已设为拒绝连接。':''}</p>{/if}
 {#if !onlyNodes&&info?.error}<p class="error">这份配置无法导入：{info.error}</p>{/if}
 <div class="delivery-actions"><button class="solid" disabled={!valid||!url||!claimable} onclick={copy} title={claimable?'':onlyNodes?'没有已发布的节点':'没有可用代理出口，不能作为代理导入'}><Icon name={justCopied?'check':'copy'} size={17}/>{justCopied?'已复制':'复制订阅地址'}</button>{#if link&&claimable}<a class="button secondary" href={link} rel="noreferrer"><Icon name="launch" size={16}/>导入到 {client?.name}</a>{/if}<QrShare url={claimable&&valid?url:''}/><button onclick={()=>{editing=!editing;deleting=false;if(!label)label=name||p?.name+'-'+client?.name}}>{selected?'管理已存配置':'保存为我的配置'}</button></div>
 {#if changed}<p role="status">选项已修改。更新后原地址生效；更换引擎或输出类型请另存。</p>{/if}
 {#if editing||changed}<div class="inline-tool"><label>保存名称<input maxlength="80" bind:value={label}></label><div class="actions"><button disabled={saving||!label.trim()||!valid} onclick={()=>storePreset()}>{selected?'更新配置':'保存配置'}</button>{#if selected}<button disabled={saving||!valid} onclick={()=>storePreset(false,true)}>另存一份</button><button disabled={saving} onclick={()=>deleting?storePreset(true):deleting=true}>{deleting?'确认停用专用地址':'删除此配置'}</button>{/if}</div></div>{/if}
 {#if presetErr}<p class="error" role="alert">{presetErr}</p>{/if}
 {#if !onlyNodes}<div class="actions"><button onclick={openRules} disabled={!p}>查看这份配置的生效规则</button>{#if info?.state==='no_proxy'||info?.state==='direct_only'}<button onclick={()=>location.hash='#devices'}>去接入节点或选择直连</button>{/if}</div>{/if}
 {#if onlyNodes}<p class="intro">{selected&&url.includes('/p/')?'这是已保存配置的专用地址，可单独停用。':'默认地址共享；保存为我的配置后，可复制能单独停用的专用地址。'}</p>{:else if client}<div class="helper"><Icon name="info" size={16}/><span>{p.platform==='tvos'?'在电视端添加远程配置时，粘贴此地址。':client.help}</span></div>{/if}
</section>
<aside class="delivery-preview"><div class="preview-top"><span class="eyeline">{onlyNodes?'节点清单预览':'配置预览'}</span><span class="filetype">{onlyNodes&&native?'TXT':native?'CONF':'YAML'}</span></div><div class="preview-name">{client?.name}</div><p>{p.name} · {networks[network]} · 输出：{engineNames[engine]||engine}</p>{#if onlyNodes&&evidence}<small>近 24 小时通过连接检测：可输出 {evidence.count} 个。未通过或没有新检测结果：{evidence.unverified} 个；无法独立用于此格式：{evidence.incompatible} 个。</small>{:else if !onlyNodes&&info?.nodes!==undefined}<small>包含 {info.nodes} 个节点。{info.excluded?'已排除 '+info.excluded+' 个未通过连接检测或客户端适配的节点。':''}{!onlyNodes&&info.empty?'有 '+info.empty+' 个组没有可用节点，已设为拒绝连接。':''}</small>{/if}{#if !onlyNodes&&info?.egress?.first}<small>默认出口：{info.egress.group} · {info.egress.first}</small>{/if}{#if client}<a href={client.site} target="_blank" rel="noreferrer">客户端官网 <Icon name="launch" size={13}/></a>{/if}</aside></div>
<div class="delivery-extra"><details><summary><Icon name="sliders" size={17}/>订阅选项</summary><label>配置名称<input placeholder="留空则使用平台名称" maxlength="80" bind:value={name}></label>{#if !valid}<p class="error">名称含有不支持的字符。</p>{/if}
{#if !native&&!onlyNodes}<div class="choice-row"><label>节点顺序<select aria-label="节点顺序" bind:value={sorted}><option value={false}>保留原顺序</option><option value={true}>按名称排序</option></select></label><label>TLS 证书验证<select aria-label="TLS 证书验证" bind:value={scv}><option value="inherit">沿用节点设置</option><option value="false">验证证书</option><option value="true">跳过验证（降低安全性）</option></select></label>{#if engine==='mihomo'}<label>TCP Fast Open<select aria-label="TCP Fast Open" bind:value={tfo}><option value="inherit">沿用节点设置</option><option value="true">开启</option><option value="false">关闭</option></select></label>{/if}</div>{/if}</details>
{#if alternatives.length}<details><summary><Icon name="launch" size={17}/>用其他应用打开</summary><p>同一份配置会按所选客户端转换格式；如果格式不支持，会显示原因而不是给你一个失败的按钮。</p><div class="actions" role="group" aria-label="按平台导入客户端">{#each alternatives as s (s.client.id)}<a class="button" href={s.href} onclick={()=>chooseImport(s.client)} rel="noreferrer"><Icon name="launch" size={14}/>导入到 {s.client.name}</a>{/each}</div></details>{/if}
<details bind:open={addressOpen}><summary><Icon name="key" size={17}/>地址与密钥</summary><p>持有地址的人可以获取已发布的配置与节点凭据。轮换密钥会让所有统一地址失效。</p><div class="actions"><button onclick={()=>shown=!shown}>{shown?'隐藏地址':'显示地址'}</button><button onclick={rotate}>更换订阅密钥</button></div>
{#if shown}<label>订阅地址<textarea rows="3" readonly value={url}></textarea></label>{/if}</details></div>{/if}
