<script lang="ts">
 import {api,type State} from './net'
 import PageList from './PageList.svelte'
 let {workspace,manual=false,go,inspect}:{workspace:State,manual?:boolean,go:(a:string)=>void,inspect:(template:string,action:string,id:string)=>void}=$props()
 let rows=$state<any[]>([]),q=$state(''),source=$state(''),health=$state(''),error=$state(''),retry=$state(0),loaded=$state(false)
 const labels:Record<string,string>={ok:'已通过',pending:'待检测',failed:'连接失败',unsupported:'无法检测',unreachable:'无法连接',private:'内网专用',stale:'检测过期'}
 $effect(()=>{void workspace.revision;void retry;let current=true;api('inventory/pool').then(r=>{if(current){rows=r.nodes;error='';loaded=true}}).catch(e=>{if(current)error=e.message});return()=>{current=false}})
 let filtered=$derived(rows.filter(n=>(!manual||!n.provider)&&(!source||n.provider===source)&&(!health||n.health===health)&&n.name.toLowerCase().includes(q.trim().toLowerCase())))
 let editable=$derived(['admin','editor'].includes(workspace.role))
</script>
<div class="pool-filters"><input aria-label="搜索节点池" placeholder="搜索节点名称" bind:value={q}>
{#if !manual}<select aria-label="按机场筛选" bind:value={source}><option value="">全部来源</option>{#each workspace.sources as s}<option value={s.id}>{s.name}</option>{/each}</select>{/if}
<select aria-label="按可用性筛选" bind:value={health}><option value="">全部检测状态</option>{#each Object.entries(labels) as [k,v]}<option value={k}>{v}</option>{/each}</select>
{#if manual&&editable}<button class="solid" onclick={()=>go('node-form')}>手动录入</button><button onclick={()=>go('add-node')}>批量导入</button>{/if}</div>
{#if error}<p class="error" role="alert">{error} <button onclick={()=>retry++}>重试</button></p>{:else if !loaded}<p>正在读取节点池…</p>{:else}
<p class="intro">{manual?'手动节点独立维护，不会被机场刷新覆盖。':'同一来源、名称和连接参数只列一次。'} 共 {filtered.length} 个。</p>
{#key q+source+health+manual}<PageList items={filtered} label={manual?'手动节点':'共享节点池'} unit="个节点" empty="没有匹配的节点。">{#snippet children(x)}<article><div><b>{x.name}</b><small>{x.source||'手动维护'} · {x.type} · {labels[x.health]||x.health} · {x.templates.length} 个模板</small></div><div class="rowbtn"><button onclick={()=>inspect(x.template,'node-refs',x.id)}>引用</button>{#if editable}{#if !x.provider}<button onclick={()=>inspect(x.template,'pool-node-edit',x.id)}>编辑</button><button onclick={()=>inspect(x.template,'pool-node-delete',x.id)}>删除</button>{/if}<button onclick={()=>inspect(x.template,'node-check',x.id)}>检测</button>{/if}</div></article>{/snippet}</PageList>{/key}{/if}

<style>
.pool-filters{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin:8px 0}
.pool-filters input{flex:1 1 12rem;width:auto}
.pool-filters select{flex:0 1 11rem;width:auto}
@media(max-width:600px){.pool-filters{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}.pool-filters input{grid-column:1/-1}.pool-filters :is(select,button){min-width:0;width:100%;min-height:44px}}
</style>
