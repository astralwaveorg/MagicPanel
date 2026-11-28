<script lang="ts">
 import {api,type State} from './net'
 import {engineNames} from './formats'
 let {workspace,refresh,notify}:{workspace:State,refresh:()=>Promise<void>,notify:(v:string)=>void}=$props()
 let eligible=$derived(Object.entries(workspace.profiles).filter(([,p])=>['ios','macos'].includes(p.platform)))
 let pid=$state(''),engine=$state('surge'),network=$state('default'),data=$state<any>(null),text=$state(''),error=$state(''),busy=$state(false),serial=0
 let profile=$derived(pid||eligible[0]?.[0]||''),engines=$derived(workspace.profiles[profile]?.platform==='ios'?['surge','surge5','shadowrocket']:['surge','surge5'])
 async function load(p:string,e:string,n:string){const i=++serial;data=null;error='';if(!p)return;try{const result=await api('inventory/compat?'+new URLSearchParams({profile:p,engine:e,network:n}));if(i!==serial)return;data=result;text=Object.entries(result.mapping).map(([a,b])=>a+' => '+b).join('\n')}catch(ex){if(i===serial)error=(ex as Error).message}}
 $effect(()=>{void load(profile,engine,network)})
 async function save(){busy=true;error='';try{await api('edit',{revision:data.revision,op:'native_nodes',data:{profile,engine,content:text}});await refresh();await load(profile,engine,network);notify('客户端节点适配已保存到草稿')}catch(e){error=(e as Error).message}finally{busy=false}}
</script>
<section class="panel"><h2>客户端节点适配</h2><p>检查所选客户端能否保留节点的协议和认证。确需换用其他节点时，明确指定替代关系；这里只修改该平台和客户端。</p>
<div class="filters"><label>检查平台<select value={profile} onchange={(e)=>{pid=e.currentTarget.value;engine='surge'}}>{#each eligible as [id,p]}<option value={id}>{p.name}</option>{/each}</select></label><label>检查客户端<select bind:value={engine}>{#each engines as e}<option value={e}>{engineNames[e]}</option>{/each}</select></label><label>检查线路<select bind:value={network}>{#each Object.entries(workspace.networks) as [id,n]}<option value={id}>{n.name}</option>{/each}</select></label></div>
{#if error}<p role="alert" class="error">{error}</p>{/if}{#if data}<p>{data.available.length} 个节点可表达，{data.unavailable.length} 个需要处理。</p>
{#if data.unavailable.length}<details><summary>查看不支持的节点与原因</summary><div class="list">{#each data.unavailable as n}<article><div><b>{n.name}</b><small>{n.type} · {n.reason}</small></div></article>{/each}</div></details>{/if}
{#if data.available.length}<details><summary>查看可用的替代节点</summary><p>{data.available.join('、')}</p></details>{/if}
{#if ['admin','editor'].includes(workspace.role)}<label>替代关系<textarea bind:value={text} rows="5" placeholder="原节点 => 替代节点，每行一组"></textarea></label><p>策略组和规则会使用替代节点。不会改变其他客户端，也不会自动挑选出口。</p><button disabled={busy} onclick={save}>保存到草稿</button>{/if}
{:else if !error}<p>正在检查节点…</p>{/if}</section>
