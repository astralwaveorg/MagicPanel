<script lang="ts">
 import {api} from './net'
 import PageList from './PageList.svelte'
 let {template,network,revision,canEdit,refresh,notify}:{template:string,network:string,revision:number,canEdit:boolean,refresh:()=>Promise<void>,notify:(x:string)=>void}=$props()
 let result=$state<any>(null),err=$state(''),retry=$state(0),busy=$state(false),confirm=$state(false)
 $effect(()=>{void revision;void retry;const args=new URLSearchParams({template,network});let current=true;result=null;err='';confirm=false;api('inventory/rules?'+args).then(r=>{if(current)result=r}).catch(e=>{if(current)err=e.message});return()=>{current=false}})
 async function apply(){busy=true;try{await api('edit',{revision:result.revision,op:'rule_dedupe',data:{template,remove:result.duplicates.filter((x:any)=>x.removable).map((x:any)=>x.id)}});await refresh();notify('已清理当前模板草稿的等价重复项')}catch(e){err=(e as Error).message}finally{busy=false;confirm=false}}
</script>
{#if err}<p class="error" role="alert">{err} <button onclick={()=>retry++}>重新检查</button></p>{/if}
{#if result}<div class="sectionhead"><div><h2>规则体检</h2><small>当前线路 {result.lines.length} 条有效规则 · {result.conflicts.length} 项冲突或重复。清理前核对全部 {result.networks} 条线路。</small></div>
{#if result.duplicates.some((x:any)=>x.removable)&&canEdit}<button disabled={busy} onclick={()=>confirm?apply():confirm=true}>{confirm?'确认清理草稿':'清理等价重复项'}</button>{#if confirm}<button onclick={()=>confirm=false}>取消</button>{/if}{/if}</div>
<PageList items={result.conflicts as any[]} label="冲突检查" unit="项" empty="此线路没有相同匹配条件的重复或冲突。">{#snippet children(x)}<article><div><b>{x.issue}</b><small>{x.line||x.id}</small></div></article>{/snippet}</PageList>
{#if result.duplicates.length}<h3>跨线路等价检查</h3><PageList items={result.duplicates as any[]} label="重复规则" unit="条" empty="没有重复条目。">{#snippet children(x)}<article><div><b>{x.line}</b><small>{x.removable?'所有线路均被相同规则提前命中，可从当前模板清理。':x.detail.join('；')}</small></div></article>{/snippet}</PageList>{/if}
{:else if !err}<p>正在检查有效规则…</p>{/if}
