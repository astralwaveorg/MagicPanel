<script lang="ts">
 import LogList from "./LogList.svelte"
 import {onMount} from 'svelte'
 import {api,type State} from './net'
 let {workspace,notify,refresh,logUpdate=0}:{logUpdate?:number,workspace:State,notify:(v:string)=>void,refresh:()=>Promise<void>}=$props()
 let info=$state<any>(null),error=$state(''),busy=$state(false),account=$state(''),role=$state('reader'),selected=$state(0),creating=$state(false),newname=$state(''),password=$state(''),newrole=$state('reader')
 const names:Record<string,string>={admin:'管理员',editor:'编辑者',publisher:'发布者',reader:'只读'}
 async function load(){busy=true;error='';try{info=await api('status')}catch(e){error=(e as Error).message}finally{busy=false}}
 onMount(()=>{void load()})
 async function grant(){if(!account)return;busy=true;error='';try{await api('accounts/role',{user:account,role,expected:info.accounts.find((a:any)=>a.name===account).role});account='';notify('权限已更新');await load()}catch(e){error=(e as Error).message}finally{busy=false}}
 async function create(){busy=true;error='';try{await api('accounts/create',{name:newname,password,role:newrole});password='';newname='';creating=false;await load();notify('账号已创建')}catch(e){error=(e as Error).message}finally{busy=false}}
 async function restore(){busy=true;error='';try{await api('drafts/restore',{revision:selected,expected:info.revision});selected=0;await refresh();await load();notify('已恢复为新的草稿，自动发布已暂停')}catch(e){error=(e as Error).message}finally{busy=false}}
</script>
<div class="title"><div><h1>运行状态</h1><p>查看发布、来源刷新和备份。异常按影响列出。</p></div><button disabled={busy} onclick={load}>刷新</button></div>
{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if info}
<div class="health-grid"><section class="panel"><small>当前发布</small><h2>#{info.release}</h2><p>来自草稿 {info.deployed_revision}，当前草稿 {info.revision}。</p></section><section class="panel"><small>最近备份</small><h2>{info.backup?new Date(info.backup*1000).toLocaleDateString():'尚无备份'}</h2><p>数据库和解密所需密钥成对保存。</p></section></div>
<section class="panel"><h2>需要留意</h2>{#each info.warnings as item}<p>{item}</p>{:else}<p>当前没有触发告警。</p>{/each}
<details><summary>逐目标报告 · {info.outputs.length} 个平台/格式/线路</summary><div class="list">{#each info.outputs as x}<article><div><b>{x.platform} · {x.engine} · {x.network}</b><small>{x.optional?'可选格式 · ':''}内容版本 #{x.content_release} · {x.retained_from?'沿用发布 #'+x.retained_from+' · ':''}{x.error?('不可交付：'+x.error):('已筛除 '+x.excluded+' 个节点，'+x.empty+' 个组暂无候选'+(x.egress?'，默认出口 '+x.egress:''))}</small></div></article>{/each}</div></details></section>
{#if info.accounts.length}<section class="panel"><h2>账号权限</h2><p>编辑者的更改需要发布者或管理员发布。只有管理员可以分配权限和更换密钥。</p><div class="filters"><label>账号<select bind:value={account} onchange={()=>role=info.accounts.find((a:any)=>a.name===account)?.role||'reader'}><option value="">选择账号</option>{#each info.accounts as a}<option value={a.name}>{a.name} · {names[a.role]}</option>{/each}</select></label><label>权限<select bind:value={role}>{#each Object.entries(names) as [k,v]}<option value={k}>{v}</option>{/each}</select></label><button disabled={!account||busy||account===workspace.user||info.accounts.find((a:any)=>a.name===account)?.role===role} onclick={grant}>保存权限</button></div><button onclick={()=>{creating=!creating;password=''}}>{creating?'取消新建':'新建账号'}</button>{#if creating}<form onsubmit={e=>{e.preventDefault();create()}}><label>新账号名称<input bind:value={newname} required autocomplete="off"></label><label>初始密码<input type="password" bind:value={password} minlength="14" maxlength="512" required autocomplete="new-password"></label><label>新账号权限<select bind:value={newrole}>{#each Object.entries(names) as [k,v]}<option value={k}>{v}</option>{/each}</select></label><button class="solid" disabled={busy}>创建账号</button></form>{/if}</section>{/if}
{#if workspace.role==='admin'&&info.history.length}<section class="panel"><h2>草稿历史</h2><p>保留最近 30 次编辑。恢复会生成新草稿，已发布订阅仍使用原版本。</p><label>历史修订<select bind:value={selected}><option value={0}>选择修订</option>{#each info.history as h}<option value={h.revision}>草稿 {h.revision} · {new Date(h.at*1000).toLocaleString()}</option>{/each}</select></label>{#if selected}<button disabled={busy} onclick={restore}>恢复为新草稿并暂停自动发布</button>{/if}</section>{/if}
<LogList refreshKey={logUpdate} kind="events" role={workspace.role} live={workspace.live.id} revision={workspace.revision}/>
{:else if !error}<p role="status">正在读取运行记录…</p>{/if}
