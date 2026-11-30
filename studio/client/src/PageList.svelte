<script lang="ts" generics="T">
 import type {Snippet} from 'svelte'
 let {items,children,unit,label,empty}:{items:T[],children:Snippet<[T]>,unit:string,label:string,empty:string}=$props()
 const size=25
 let requested=$state(1)
 let pages=$derived(Math.max(1,Math.ceil(items.length/size))),page=$derived(Math.min(pages,requested))
 let region:HTMLDivElement
 function turn(next:number){
  requested=next
  region?.scrollIntoView({block:'start'});region?.focus({preventScroll:true})
 }
</script>
<div class="paged-results" bind:this={region} tabindex="-1" aria-label={label+'列表'} role="region">
 {#if pages>1}<div class="pager"><small aria-live="polite">共 {items.length} {unit} · 第 {page} / {pages} 页</small><button disabled={page===1} onclick={()=>turn(page-1)}>上一页</button><button disabled={page===pages} onclick={()=>turn(page+1)}>下一页</button></div>{/if}
 <div class="list">{#each items.slice((page-1)*size,page*size) as item}{@render children(item)}{:else}<p class="empty">{empty}</p>{/each}</div>
 {#if pages>1}<div class="pager"><small>第 {page} / {pages} 页</small><button disabled={page===1} onclick={()=>turn(page-1)}>上一页</button><button disabled={page===pages} onclick={()=>turn(page+1)}>下一页</button></div>{/if}
</div>
