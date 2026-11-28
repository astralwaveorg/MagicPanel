<script lang="ts">
 import SortList from './SortList.svelte'
 import {api} from './net'
 let {content,change}:{content:string,change:(text:string)=>void}=$props()
 let notice=$state('')
 async function load(){notice='';return api('payload-order',{content})}
 async function apply(order:string[],stamp:string){
  const start=content,result=await api('payload-order',{content:start,stamp,order})
  if(content!==start)throw Error('正文已变化，请重新打开排序')
  change(result.content);notice='已调整编辑区内的顺序，尚未提交。'
 }
</script>
<SortList kind="payload" label="调整正文顺序" hint="勾选规则后可批量移动。保存顺序只更新编辑区。" loadOrder={load} applyOrder={apply}/>
{#if notice}<small role="status">{notice}</small>{/if}
