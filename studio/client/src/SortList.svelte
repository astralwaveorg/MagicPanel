<script lang="ts">
 import {api} from './net'
 import {shifted,type Move} from './reorder'
 let {kind,template='',profile='',engine='',label='手动排序',hint,refresh,notify}:{kind:string,template?:string,profile?:string,engine?:string,label?:string,hint:string,refresh:()=>Promise<void>,notify:(v:string)=>void}=$props()
 let opened=$state(false),busy=$state(false),error=$state(''),rows=$state<[string,string][]>([]),ids=$state<string[]>([]),fixed=$state<string[]>([]),selection=$state<string[]>([]),anchor=$state(''),query=$state(''),stamp=''
 let scope=$derived({kind,template,profile,engine}),names=$derived(new Map(rows)),locks=$derived(new Set(fixed)),chosen=$derived(new Set(selection)),visible=$derived(ids.filter(i=>names.get(i)?.toLowerCase().includes(query.trim().toLowerCase()))),eligible=$derived(visible.filter(i=>!locks.has(i))),all=$derived(eligible.length>0&&eligible.every(i=>chosen.has(i))),changed=$derived(ids.some((v,i)=>v!==rows[i]?.[0]))
 async function open(){opened=true;busy=true;error='';query='';anchor='';selection=[];rows=[];ids=[];try{const data=await api('ordering?'+new URLSearchParams(scope));rows=data.items;ids=data.items.map((r:[string,string])=>r[0]);fixed=data.fixed;stamp=data.stamp}catch(e){error=(e as Error).message}finally{busy=false}}
 function mark(id:string){selection=chosen.has(id)?selection.filter(x=>x!==id):[...selection,id];if(anchor===id)anchor=''}
 function selectVisible(){selection=all?selection.filter(x=>!eligible.includes(x)):[...new Set([...selection,...eligible])];if(selection.includes(anchor))anchor=''}
 function move(action:Move){ids=shifted(ids,selection,fixed,action,anchor)}
 async function save(){busy=true;error='';try{await api('ordering',{...scope,order:ids,stamp});await refresh();opened=false;notify(kind==='sources'||kind==='resources'?'列表顺序已保存':'顺序已保存到草稿')}catch(e){error=(e as Error).message}finally{busy=false}}
</script>
{#if !opened}<button class="sort-trigger" onclick={open}>{label}</button>{:else}
<section class="panel sort-panel" aria-label={label}><div class="sectionhead"><div><h3>{label}</h3><p>{hint}</p></div><button disabled={busy} onclick={()=>opened=false}>取消</button></div>
{#if error}<p class="error" role="alert">{error}</p>{/if}
{#if busy&&!rows.length}<p>正在读取列表…</p>{:else if !rows.length}<p>暂无可排序的条目。</p>{:else}
<div class="sort-tools"><input type="search" placeholder="筛选条目" aria-label="筛选排序条目" bind:value={query}/><label class="sort-check"><input type="checkbox" checked={all} onchange={selectVisible} disabled={!eligible.length}/>全选筛选结果</label><span aria-live="polite">已选 {selection.length} 项</span></div>
<div class="actions sort-moves">{#each [['top','置顶'],['up','上移'],['down','下移'],['bottom','置底']] as [k,v]}<button disabled={busy||!selection.length} onclick={()=>move(k as Move)}>{v}</button>{/each}
<select aria-label="选择参照条目" bind:value={anchor}><option value="">选择参照条目</option>{#each ids.filter(i=>!chosen.has(i)&&!locks.has(i)) as i}<option value={i}>{names.get(i)}</option>{/each}</select>
<button disabled={busy||!selection.length||!anchor} onclick={()=>move('before')}>移到前面</button><button disabled={busy||!selection.length||!anchor} onclick={()=>move('after')}>移到后面</button></div>
<div class="sort-rows">{#each visible as i (i)}<label class="sort-row"><input type="checkbox" disabled={locks.has(i)||busy} checked={chosen.has(i)} onchange={()=>mark(i)}/><small>{ids.indexOf(i)+1}</small><span>{names.get(i)}</span>{#if locks.has(i)}<small>固定末尾</small>{/if}</label>{:else}<p>没有匹配的条目。</p>{/each}</div>
<button class="solid" disabled={busy||!changed} onclick={save}>{busy?'正在保存…':'保存顺序'}</button>{/if}</section>{/if}
