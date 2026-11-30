<script lang="ts">
 import {type Detail} from './net'
 import PageList from './PageList.svelte'
 let {detail,nodes,go,edit}:{detail:Detail,nodes:boolean,go:(action:string,id?:string)=>void,edit:boolean}=$props()
 let q=$state('');let leaf=$derived(new Set(detail.nodes.map(n=>n.name)))
 let rows=$derived(detail.groups.filter(g=>(detail.group_roles?.[g.name]?detail.group_roles[g.name]==='node':Boolean(detail.node_groups?.[g.name]||(g.proxies?.length&&g.proxies.every(x=>leaf.has(x)))))===nodes&&g.name.toLowerCase().includes(q.toLowerCase())))
</script>
<div class="inventory-search"><input aria-label="搜索分组" placeholder="搜索组名" bind:value={q}><button class="solid" disabled={!edit} onclick={()=>go(nodes?'node-group-new':'group-new')}>{nodes?'新建节点组':'新建策略组'}</button></div>
<p class="intro">{nodes?'节点组归集具体节点，例如香港、美国或某个机场。动态组在来源刷新后重新匹配。':'策略组决定业务流量的出口，可以引用节点组、其他策略组或具体节点。'}</p>
{#key q+nodes}<PageList items={rows} label={nodes?'节点分组':'策略分组'} unit="组" empty="没有匹配的分组。">{#snippet children(g)}{@const spec=detail.node_groups?.[g.name]}<article><div><b>{g.name}</b><small>{g.type} · {spec?(spec.pattern||'全部节点'):'手动成员'} · {(g.proxies||[]).slice(0,4).join(' → ')}</small></div><div class="rowbtn"><button disabled={!edit} onclick={()=>go(spec?'node-group-edit':'group-edit',g.name)}>编辑</button>{#if nodes&&!spec}<button disabled={!edit} onclick={()=>go('node-group-edit',g.name)}>改为动态组</button>{/if}<button disabled={!edit} onclick={()=>go('group-delete',g.name)}>删除</button></div></article>{/snippet}</PageList>{/key}
