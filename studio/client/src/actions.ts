import {api,choices,entries,lines,type State,type Detail,type Form,type Field,type Option} from './net'
import {formats} from './formats'
import {clients} from './clients'
type Ctx={s:State,d:Detail,profile:string,target:string,network:string,engine:string,open:(f:Form)=>void,refresh:()=>Promise<void>,notify:(s:string)=>void}
export async function act(action:string,id:string,c:Ctx){
 const {s,d,profile,target,network,open,refresh,notify}=c, p=s.profiles[profile], net=s.networks[network]
 const revision=s.revision,edit=async(op:string,data:unknown)=>{await api('edit',{op,data,revision});await refresh();notify('草稿已保存')}
 const f=(key:string,label:string,value='',kind:Field['kind']='text'):Field=>({key,label,value,kind})
 const sel=(key:string,label:string,options:Option[],value?:string):Field=>({key,label,kind:'select',options,value})
 const order=(key:string,label:string,opts:Option[],value:string[]):Field=>({key,label,kind:'ordered',options:opts,value:value.join('\n')})
 const confirm=(title:string,desc:string,run:()=>any,action='确认')=>open({title,desc,fields:[],action,run})
 const groupOpts=choices((d?.groups||[]).map(g=>g.name)), policyTargets=s.templates.filter(t=>t.policy===p?.policy).map(t=>t.id)
 const nets=entries(s.networks).map(([k,v])=>[k,v.name] as Option)
 const ruleOpts=Object.entries(s.rules) as Option[]
 const query=new URLSearchParams({template:target,network})
 const explain=(ref:Record<string,string[]>)=>Object.entries(ref).filter(([,v])=>v.length).map(([k,v])=>(({groups:'策略组',rules:'规则',networks:'线路',chains:'链式节点',templates:'平台模板',policies:'共用方案'} as Record<string,string>)[k]||k)+'：'+v.join('、')).join('；')||'没有其他对象引用它。'
 if(action==='rule-refs'||action==='node-refs'){const refs=await api('inventory/refs?'+new URLSearchParams({template:target,id,kind:action==='rule-refs'?'rule':'node'}));open({title:'引用位置',desc:explain(refs),fields:[],action:'完成',run:()=>{}})}
 if(action==='rule-toggle'){const enabled=!!s.rule_state?.[id]?.disabled;confirm(enabled?'启用规则':'停用规则',s.rules[id]+'。此操作影响所有引用该条目的模板。',()=>edit('rule_toggle',{id,enabled}))}
 if(action==='rules-batch')open({title:'批量添加规则',desc:'每行一条完整规则，以输入顺序插在兜底之前。任意一行冲突时整批不保存。',fields:[f('text','规则正文','','area'),sel('scope','作用范围',[['target',p.name+' / '+d.engine],['shared','共用方案的所有模板']])],run:v=>edit('rule_batch',{templates:v.scope==='shared'?policyTargets:[target],lines:lines(v.text)})})
 if(action==='rules-export'||action==='rules-conflicts'){const r=await api('inventory/rules?'+query);if(action==='rules-conflicts')open({title:'规则冲突',desc:r.conflicts.length?r.conflicts.map((v:any)=>v.issue+'：'+s.rules[v.id]).join('；'):'未发现匹配条件相同的重复规则或目标冲突。',fields:[],action:'完成',run:()=>{}});else {const href=URL.createObjectURL(new Blob([r.lines.join('\n')+'\n'],{type:'text/plain;charset=utf-8'}));const a=document.createElement('a');a.href=href;a.download='rules-'+d.engine+'.txt';a.click();setTimeout(()=>URL.revokeObjectURL(href),1000)}}
 const fromPool=action.startsWith('pool-node-');if(fromPool)action=action.slice(5)
 if(['node-delete','node-toggle','node-edit'].includes(action)){
  const n=d.nodes.find(x=>x.id===id);if(!n)throw Error('节点已变化，请刷新')
  const scope=fromPool&&!n.pool?sel('scope','维护范围',[['adopt','节点池中的相同节点'],['target','仅此基础模板']]):n.pool?sel('scope','应用范围',action==='node-toggle'?[['pool','共享池中的所有副本'],['target','仅此基础模板']]:[['pool','共享池中的所有副本']]):sel('scope','应用范围',[['target','当前基础模板'],['policy','共用方案中的同一手动节点']],n.manual_id?'policy':'target')
  if(action==='node-edit'){const v=await api('inventory/node',{template:target,id});open({title:'编辑节点',desc:'修改连接参数后会重新检测。跨模板编辑会转换为每个引擎的认证字段。',fields:[f('yaml','节点 YAML',v.yaml,'area'),scope],run:a=>edit('node_change',{template:target,id,action:'replace',yaml:a.yaml,scope:a.scope})})}
  else {const removing=action==='node-delete';const refs=await api('inventory/refs?'+new URLSearchParams({template:target,id,kind:'node'}));open({title:removing?'删除节点':n.disabled?'启用节点':'停用节点',desc:n.name+'。'+explain(refs)+(removing?'。删除时一并从策略组移除；仍被规则或线路直接引用时会提示处理。':''),fields:n.source?[]:[scope],action:removing?'删除':'确认',run:a=>edit('node_change',{template:target,id,action:removing?'remove':'toggle',enabled:!!n.disabled,scope:a.scope||'target',detach_groups:removing})})}
 }

 if(action==='node-alias'){const n=d.nodes.find(x=>x.id===id)!;open({title:'来源节点别名',desc:'刷新订阅时保留别名和启停状态，原始名称：'+n.name,fields:[f('name','显示名称（留空恢复原名）',n.alias||'')],run:v=>edit('node_change',{template:target,id,action:'alias',name:v.name})})}
 if(action==='source-remove'){const src=s.sources.find(x=>x.id===id);if(!src)throw Error('来源已变化，请重新打开');confirm('删除订阅来源',src.name+'：从草稿及策略组移除该来源的节点，随后刷新其他已绑定的来源。仅含这些节点的组会拒绝连接。要保留节点，请选「解除绑定」。',()=>edit('source_remove',{id}),'删除来源和节点')}
 if(action==='source-detach')confirm('解除订阅绑定','停止刷新，并把上次导入的节点保留为手动节点。策略组继续使用这些节点。',()=>edit('source_detach',{id}))
 if(action==='resource-delete')confirm('删除未引用的规则资源',id+'。有模板引用时不能删除；已发布版本保留其资源。',()=>edit('resource_remove',{name:id}))
 if(action==='candidate'){const r=await api('candidate',{revision});open({title:'全部配置通过试构建',desc:'已验证 '+r.outputs+' 个平台、客户端与线路组合。生效版本未改变。',fields:[],action:'完成',run:()=>{}})}
 if(action==='sub-rotate')confirm('更换订阅密钥','更换后，所有设备都要重新导入订阅地址。',async()=>{await api('subscription/rotate',{});location.reload()},'更换密钥')
 if(action==='network-dest')open({title:net.name+' · 修改规则去向',desc:'只修改这条线路。选择「继承」可恢复默认去向。',fields:[sel('rule','匹配规则',d.order.map(k=>[k,s.rules[k]+(net.rules.targets?.[k]?' → '+net.rules.targets[k]:'')])),sel('dest','此方案的去向',[['','继承'],...choices(['DIRECT','REJECT',...d.groups.map(g=>g.name)])])],run:v=>edit('network_save',{id:network,name:net.name,...v})})
 if(action==='profile-import')open({title:'导入平台模板',desc:'粘贴已检查的完整客户端 YAML。引用的规则资源需先在资源库中维护。',fields:[f('name','模板名称'),sel('platform','平台',[['windows','Windows'],['macos','macOS'],['tvos','Apple TV'],['ios','iOS'],['android','Android']]),sel('engine','客户端',choices(['mihomo','stash'])),f('yaml','模板 YAML','','area')],run:v=>edit('template_import',v)})
 if(action==='node-remove')confirm('移除节点',id+' 将从当前配置及其策略组中移除。',()=>edit('node_remove',{template:target,name:id}),'移除')
 if(action==='profile-copy')open({title:'创建平台模板',desc:'复制已有模板，新模板沿用相同的分流规则。',fields:[sel('from','基于模板',entries(s.profiles).map(([k,x])=>[k,x.name]),profile),f('name','新模板名称')],run:v=>edit('profile_copy',v)})
 if(action==='rules-add')open({title:'添加分流规则',desc:'选择匹配条件和去向。规则从上向下匹配，首条命中生效。',fields:[
 sel('type','匹配条件',[['DOMAIN-SUFFIX','域名及子域名'],['DOMAIN','精确域名'],['DOMAIN-KEYWORD','域名包含关键词'],['IP-CIDR','IP 网段'],['RULE-SET','规则资源名称']]),f('value','匹配值'),sel('dest','流量去向',choices(['DIRECT','REJECT',...d.groups.map(g=>g.name)])),sel('scope','应用范围',[['shared','使用这套规则的所有模板'],['profile',p.name+' 的所有客户端'],['target','仅当前引擎']]),sel('priority','插入位置',[['first','优先匹配'],['last','兜底之前']])],run:v=>edit('rule_save',{line:[v.type,v.value.trim(),v.dest].join(','),first:v.priority==='first',templates:v.scope==='shared'?policyTargets:v.scope==='profile'?Object.values(p.adapters):[target]})})
 if(action==='rule-edit')open({title:'编辑共享规则',desc:'所有引用这条规则的模板都会收到修改。',fields:[f('line','规则',s.rules[id])],run:v=>edit('rule_save',{id,line:v.line})})
 if(action==='rule-del')confirm('删除共享规则',s.rules[id],()=>edit('rule_remove',{id}),'删除')
 if(action==='group-edit'||action==='group-new'){const g=d.groups.find(x=>x.name===id);open({title:g?'编辑策略组':'新建策略组',fields:[f('name','组名',g?.name||''),sel('type','选择方式',[['select','手动选择'],['fallback','按序故障切换'],['url-test','延迟优选'],['load-balance','负载均衡'],['relay','链式代理']],g?.type),order('members','候选成员顺序',choices([...new Set(['DIRECT','REJECT',...d.groups.map(v=>v.name),...d.nodes.map(v=>v.name)])].filter(x=>x!==id)),g?.proxies||[]),sel('scope','应用范围',[['target','当前基础模板'],['policy','共用方案的所有平台']],g?'target':'policy')],run:v=>edit('group_save',{...v,template:target,original:g?.name,role:g?d.group_roles?.[g.name]:'policy',members:lines(v.members)})})}
 if(action==='network-new')open({title:'新建线路方案',desc:'新方案沿用所选线路当前的规则和节点顺序。',fields:[f('name','方案名称'),sel('copy','以哪套线路为起点',nets,network)],run:v=>edit('network_save',v)})
 if(action==='network-group'){
  const g=d.groups.find(x=>x.name===id);if(!g)throw Error('请选择策略组')
  const existing=net.groups[g.name];open({title:net.name+' · 调整线路优先级',desc:'把首选节点排在前面，其余节点保留原顺序。清空列表并选择「继承模板设置」可恢复默认。',fields:[sel('type','切换方式',[['','继承模板设置'],['fallback','按序故障切换'],['url-test','延迟优选'],['select','手动选择']],existing?.type),
  order('prefer',g.name+' · 优先成员',choices([...new Set([...(g.proxies||[]),'DIRECT',...d.groups.map(v=>v.name),...d.nodes.map(v=>v.name)])].filter(v=>v!==id)),existing?.prefer||[])],run:v=>edit('network_save',{id:network,name:net.name,group:id,type:v.type,prefer:lines(v.prefer)})})}
 if(action==='network-rules')open({title:net.name+' · 规则差异',desc:'只需选择这套线路要优先匹配或排除的规则。',fields:[order('first','提前匹配',ruleOpts.filter(([,l])=>!l.startsWith('MATCH,')),net.rules.first||[]),order('omit','此线路不使用',ruleOpts.filter(([,l])=>!l.startsWith('MATCH,')),net.rules.omit||[])],run:v=>edit('network_save',{id:network,name:net.name,first:lines(v.first),omit:lines(v.omit)})})
 const present=(a:any)=>open({title:a.op?'审阅建议':'配置诊断',desc:a.summary,fields:[],action:a.op?'应用到草稿':'完成',run:async()=>{if(a.op){await api('edit',{revision:a.revision,op:a.op,data:a.data});await refresh();notify('草稿已保存')}}})
 if(action==='group-delete')confirm('删除策略组',id+' 将从当前基础模板移除。有规则或其他对象引用时不能删除。',()=>edit('group_remove',{template:target,name:id}),'删除')
 if(action==='node-check'){const r=await api('node-check',{template:target,id});await refresh();notify(r.queued?'已排队检测 '+r.queued+' 个节点':'最近已检测或没有需要检测的节点')}
 if(action==='node-form'){
  const protocols:Option[]=[['hysteria2','Hysteria 2'],['trojan','Trojan'],['ss','Shadowsocks'],['vless','VLESS Reality'],['anytls','AnyTLS'],['socks5','SOCKS5']]
  open({title:'手动录入自建节点',fields:[sel('type','协议',protocols)],action:'下一步',run:v=>{
   const type=v.type, credential=f(type==='vless'?'uuid':'password',type==='vless'?'UUID':'密码','','password')
   const fields:Field[]=[f('name','节点名称'),f('server','服务器地址'),f('port','端口','443')]
   if(type==='socks5')fields.push(f('username','用户名（可留空）'))
   fields.push(credential)
   if(type==='ss')fields.push(f('cipher','加密方式','aes-128-gcm'))
   if(['trojan','anytls','vless','hysteria2'].includes(type))fields.push(f('sni','TLS 服务器名（SNI）'))
   if(type==='vless')fields.push(f('publicKey','Reality 公钥'),f('shortId','Short ID'),f('flow','Flow','xtls-rprx-vision'))
   open({title:'录入 '+protocols.find(x=>x[0]===type)?.[1],desc:'保存到草稿后会检测连接。公网节点通过后才会进入新订阅。',fields,action:'预览节点',run:async a=>{
    const n:Record<string,unknown>={type,name:a.name.trim(),server:a.server.trim(),port:Number(a.port)}
    if(!n.name||!n.server||!Number.isInteger(n.port)||Number(n.port)<1||Number(n.port)>65535)throw Error('请填写节点名称、服务器和有效端口')
    if(type!=='socks5'&&!(a.uuid||a.password))throw Error('请填写认证凭据')
    if(type==='socks5'&&Boolean(a.username)!==Boolean(a.password))throw Error('用户名和密码需一起填写或一起留空')
    for(const k of ['password','uuid','username','cipher','flow'])if(a[k])n[k]=a[k]
    if(type==='vless'){if(!a.publicKey||!a.sni)throw Error('请填写 Reality 公钥和 SNI');Object.assign(n,{tls:true,servername:a.sni,'client-fingerprint':'chrome','reality-opts':{'public-key':a.publicKey,'short-id':a.shortId||''}})}
    else if(a.sni)n.sni=a.sni
    present(await api('node-preview',{text:JSON.stringify(n),template:target,scope:'pool'}))
   }})
  }})
 }
 if(action==='add-node')open({title:'导入节点',desc:'粘贴节点链接或 YAML，在本地转换后预览。',fields:[f('text','节点信息','','area')],action:'识别并预览',run:async v=>present(await api('node-preview',{...v,scope:'pool'}))})
 if(action==='ai')open({title:'配置助手',desc:'节点凭据在本地处理。MiniMax 根据规则和组的摘要给出建议，不直接发布。',fields:[sel('mode','任务',[['rule','用自然语言写规则'],['node','识别节点并建议分组'],['diagnose','诊断配置问题'],['optimize','检查并优化规则']]),f('text','描述意图，或在节点模式粘贴节点数据','','area')],action:'生成建议',run:async v=>present(await api('assistant',{...v,template:target}))})
 if(action==='preview'){const r=await api('preview/'+target+'?network='+network);const moved=(r.moved||[]).map((m:any)=>m.line+'\n  第 '+m.from+' 位 → 第 '+m.to+' 位');const given=(r.added||[]).map((x:string)=>'+ '+x).concat((r.removed||[]).map((x:string)=>'− '+x));const samples=(r.samples||[]).filter((x:any)=>x.changed).map((x:any)=>x.request+'：'+(x.before.line||'无')+' → '+(x.after.line||'无'));const fields:Field[]=[];if(moved.length)fields.push(f('moved','移动的规则',moved.join('\n'),'area'));if(given.length)fields.push(f('diff','新增与删除',given.join('\n'),'area'));if(samples.length)fields.push(f('samples','示例请求的首个命中变化',samples.join('\n'),'area'));open({title:p.name+' · '+net.name,desc:r.rules+' 条规则，'+r.nodes+' 个节点，'+r.resources+' 份规则资源。'+(r.affects==='matching'?'比较的是实际匹配顺序。':'没有匹配顺序变化。')+(r.fallback?.before!==r.fallback?.after?'兜底规则位置发生变化，请核对。':'兜底固定在末尾。'),fields,action:'完成',run:()=>{}})}
 if(action==='publish'){const request=crypto.randomUUID();confirm('发布当前草稿','将校验所有平台和所有线路，通过后统一更新订阅。',async()=>{await api('release',{revision,expected:s.live.id,request});await refresh();notify('已发布')},'校验并发布')}
 if(action==='auto')confirm('自动发布',s.auto.enabled?'暂停自动发布，保留当前生效配置。':'今后保存有效草稿后将自动构建发布。',async()=>{await api('automation',{enabled:!s.auto.enabled});await refresh()})
 if(action==='rollback')confirm('恢复版本 #'+id,'订阅将指向该版本，同时暂停自动发布。',async()=>{await api('rollback',{release:Number(id),expected:s.live.id});await refresh()})
 if(action==='advanced'){open({title:'客户端高级设置',desc:p.name+' · '+d.engine+'，此处只修改引擎设置。',fields:[f('settings','设置 JSON',JSON.stringify(d.settings,null,2),'area')],run:v=>edit('template_edit',{template:target,name:d.name,groups:d.groups,settings:JSON.parse(v.settings)})})}
 if(action==='yaml'){const r=await api('templates/'+target+'/yaml?network='+network);open({title:'候选配置',desc:'预览包含节点凭据。正式订阅会引用本次发布的规则集。',fields:[f('yaml','YAML',r.yaml,'area')],action:'完成',run:()=>{}})}
 if(action==='device-new'||action==='device-edit'){
  const dev=id?s.devices.find(x=>x.id===id):undefined
  open({title:dev?'设备设置':'添加设备',desc:dev?.scope==='type'?'此处的设置适用于使用这份配置的所有设备。':'默认按平台和引擎共用，例如 iOS-Stash。需要单独设置、停用或记录回执时，再填写设备别名。',fields:[sel('profile','平台',entries(s.profiles).map(([k,v])=>[k,v.name] as Option),dev?.profile||profile),...(dev?.scope==='type'?[]:[f('name','设备别名（选填）',dev?.name||'')])],action:'下一步',run:v=>{
   const chosen=v.profile,platform=s.profiles[chosen].platform
   const appOpts=clients.filter(c=>c.os.includes(platform)).map(c=>[c.id,c.name+'（'+c.engine+'）'] as Option)
   const defaultApp=(dev?.app&&appOpts.some(o=>o[0]===dev.app)?dev.app:appOpts.find(o=>clients.find(c=>c.id===o[0])?.engine===dev?.engine)?.[0])||appOpts[0]?.[0]||''
   open({title:(v.name||'新设备')+' · 客户端',desc:'选择这台设备实际使用的应用；同一格式内换应用保留地址，换成另一种语法时会更换令牌并需要重新导入。',fields:[
    sel('app','客户端应用',appOpts,defaultApp),
    sel('network','默认线路',nets,dev?.network||network),
    sel('enabled','状态',[['yes','启用'],['no','停用']],dev?.enabled===false?'no':'yes')
   ],action:'保存设备',run:async a=>{
    const pf=s.profiles[chosen],chosenClient=clients.find(c=>c.id===a.app)
    if(!chosenClient)throw Error('请选择这台设备实际使用的客户端')
    const engine=chosenClient.engine
    const data:any={id:dev?.id,name:v.name?.trim(),scope:dev?(dev.scope||'independent'):(v.name?.trim()?'independent':'type'),profile:chosen,engine,app:chosenClient.id,network:a.network,enabled:a.enabled==='yes',template:pf.adapters[engine]||pf.adapters.stash||pf.adapters.mihomo||Object.values(pf.adapters)[0]}
    try{await api('edit',{revision:s.revision,op:'device_save',data});await refresh();notify(dev?'设备已更新':'设备已添加')}
    catch(e){
     if(!String((e as Error).message).includes('重新导入'))throw e
     open({title:'更换配置格式',desc:'这台设备的旧地址会立即失效，需要在 '+a.engine+' 中重新导入。',fields:[],action:'确认更换并重新导入',run:async()=>{await api('edit',{revision:s.revision,op:'device_save',data:{...data,reissue:true}});await refresh();notify('已更换格式，旧地址已失效')}})
    }
   }})
  }})
 }
 if(action==='device-preference'){
  const dev=s.devices.find(x=>x.id===id);if(!dev)throw Error('设备不存在')
  const policy=s.profiles[dev.profile]?.policy,groups=[...new Set(s.templates.filter(t=>t.policy===policy).flatMap(t=>t.groups))]
  const current=dev.overrides?.[dev.network||'default']?.groups?.[groups[0]]?.prefer||[]
  open({title:'线路例外 · '+dev.name,desc:'只影响这台设备在「'+(s.networks[dev.network||'default']?.name||'默认线路')+'」上的选择；共享配置和其他设备不变。',fields:[
   sel('group','业务策略组',choices(groups),groups[0]),
   sel('type','选择方式',[['','继承模板'],['select','手动选择'],['fallback','按序故障切换'],['url-test','延迟优选']],dev.overrides?.[dev.network||'default']?.groups?.[groups[0]]?.type||''),
   order('prefer','这台设备的优先成员',choices([...new Set([...groups,'DIRECT','REJECT'])]),current),
   sel('clear','清除此线路的设备例外',[['no','保留'],['yes','清除']])
  ],run:a=>edit('device_preference',{id:dev.id,network:dev.network||'default',group:a.group,type:a.type,prefer:lines(a.prefer),clear:a.clear==='yes'})})
 }
 if(action==='device-feedback'){
  const dev=s.devices.find(x=>x.id===id);if(!dev)throw Error('设备不存在')
  const summary=await api('devices/'+dev.id+'/feedback')
  const last=(summary.imports||[]).slice(0,3).map((x:any)=>new Date(x.at*1000).toLocaleString()+' · '+x.client+' '+x.version+' · 接受 '+x.accepted+' 条').join('；')
  open({title:'回执与反馈 · '+dev.name,desc:'采集默认关闭，只保存规则命中次数和版本，不保存域名或浏览记录。当前 '+summary.samples+' 条命中摘要，保留 '+summary.settings.retention_days+' 天。'+(last?' 最近导入：'+last:'')+' 设备实际是否已应用仍以「已应用」回执为准。',fields:[
   sel('enabled','本地反馈采集',[['no','关闭'],['yes','开启']],summary.settings.enabled?'yes':'no'),
   f('retention','保存天数（1–90）',String(summary.settings.retention_days)),
   f('client','客户端','mihomo'),f('version','客户端版本'),
   f('release','配置内容版本',String(dev.download_release||s.live?.id||'')),
   f('content','Mihomo /connections JSON（可留空）','','area'),
   sel('clear','清除已保存的反馈',[['no','保留'],['yes','清除']])
  ],action:'保存并导入',run:async v=>{
   await api('devices/'+dev.id+'/feedback/settings',{enabled:v.enabled==='yes',retention_days:Number(v.retention)})
   if(v.clear==='yes'){await api('devices/'+dev.id+'/feedback/clear',{});notify('已清除这台设备的反馈')}
   else if(v.content.trim()){
    const r=await api('devices/'+dev.id+'/feedback',{content:v.content,client:v.client,version:v.version,content_release:Number(v.release)})
    notify('已导入 '+r.accepted+' 条命中摘要，'+r.unknown+' 条无法归属')
   }else notify('反馈设置已保存')
   await refresh()
  }})
 }
 if(action==='source'){const src=s.sources.find(x=>x.id===id);const url=src&&s.role==='admin'?(await api('sources/'+encodeURIComponent(id)+'/settings')).url:''
  open({title:src?'编辑机场订阅':'添加机场订阅',desc:'只提取节点到共享池。节点组单独维护匹配条件；更改不会立即替换已发布配置。',fields:[f('name','来源名称',src?.name),f('url',src&&s.role!=='admin'?'替换订阅地址（可留空）':'订阅地址',url),sel('udp','UDP 转发',[['inherit','保留来源设置'],['on','开启'],['off','关闭']],src?.udp||'inherit'),f('filter','节点名筛选（正则，可留空）',src?.filter||''),sel('maintenance','维护方式',[['studio','定时刷新'],['manual','手动刷新'],['external','外部维护']],src?.maintenance||'studio'),f('interval','刷新间隔（秒）',String(src?.interval||21600))],run:v=>edit('source_save',{...v,id:id||null,scope:'pool'})})}
 if(action==='node-group-new'||action==='node-group-edit'){
  const spec=d.node_groups?.[id];open({title:id?'编辑动态节点组':'新建节点组',desc:'按节点名称匹配。香港示例：香港|Hong Kong|🇭🇰。留空匹配所选来源的所有节点；没有匹配时拒绝连接。',fields:[f('name','组名',id),sel('type','选择方式',[['url-test','延迟优选'],['fallback','故障切换'],['select','手动选择'],['load-balance','负载均衡']],d.groups.find(g=>g.name===id)?.type||'url-test'),sel('source','节点来源',[['','全部来源'],['manual','手动节点'],...s.sources.map(x=>[x.id,x.name] as Option)],spec?.source||''),f('pattern','节点名称匹配',spec?.pattern||''),sel('scope','维护范围',[['policy','整个方案（各平台共享）'],['target','仅此基础模板']],id&&!d.shared_groups?.includes(id)?'target':'policy')],run:v=>edit('node_group_save',{template:target,original:id||null,...v})})}
 if(action==='source-refresh'||action==='resource-refresh'){try{const r=await api('refresh',{kind:action==='source-refresh'?'source':'resource',key:id});notify((r.changed?'快照已更新':'已检查，内容未变')+(typeof r.nodes==='number'?' · '+r.nodes+' 个节点':''))}finally{await refresh()}}
 if(action==='resource-edit'){const r=await api('resources/'+encodeURIComponent(id));open({title:'编辑远程规则',desc:s.resources.find(x=>x.name===id)?.remote?id+' · 保存正文将改用本地快照，停止从原地址刷新。':id,fields:[f('content','YAML · payload',r.content,'payload')],run:v=>edit('resource_edit',{name:id,content:v.content})})}
 if(action==='resource-new'){let r=s.resources.find(v=>v.name===id);open({title:'设置远程规则',fields:[f('name','资源名称',id),sel('format','格式',choices(['yaml','mrs']),r?.format),sel('behavior','行为',choices(['domain','ipcidr','classical']),r?.behavior),f('url','远程 HTTPS 地址（可留空）'),sel('managed','每日刷新',[['no','关闭'],['yes','开启']],r?.managed?'yes':'no'),...(!r?[f('content','初始 YAML','payload:\n  - example.com','area')]:[])],run:v=>edit('resource_bind',{...v,template:target,managed:v.managed==='yes'})})}
}
