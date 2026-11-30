<script lang="ts">
 import {api} from './net'
 let {release,notify}:{release:number,notify:(message:string)=>void}=$props()
 const choices=[
  ['mihomo','openwrt','OpenClash / Mihomo'],['stash','ios','Stash'],
  ['surge','ios','Surge 6'],['surge5','ios','Surge 5'],['shadowrocket','ios','Shadowrocket']
 ]
 let selected=$state('mihomo'),manual=$state(''),error=$state(''),busy=$state(false)
 async function copy(){
  const row=choices.find(x=>x[0]===selected)!
  manual='';error='';busy=true
  try{
   const meta=await api('subscription/nodes?'+new URLSearchParams({template:'platform-'+row[1],type:selected}))
   if(!meta.count){error='当前没有通过检测且适用于此引擎的节点。';return}
   try{await navigator.clipboard.writeText(meta.url);notify('已复制 '+row[2]+' 的纯节点地址，共 '+meta.count+' 个节点')}
   catch{manual=meta.url}
  }catch(e){error=(e as Error).message}finally{busy=false}
 }
</script>
{#if release}<section class="panel">
 <div class="sectionhead"><div><h3>纯节点订阅</h3><p>使用自己的分流模板时，直接复制节点来源。此共享地址无需登记设备，不能单独撤销。</p></div></div>
 <div class="actions"><label>节点格式<select aria-label="节点格式" disabled={busy} bind:value={selected} onchange={()=>{manual='';error=''}}>{#each choices as row}<option value={row[0]}>{row[2]}</option>{/each}</select></label>
 <button disabled={busy} onclick={copy}>{busy?'正在核对…':'复制纯节点地址'}</button><a href="#subscription?use=router-nodes">路由器节点订阅</a></div>
 {#if error}<p role="alert" class="error">{error}</p>{/if}
 {#if manual}<label>手动复制纯节点地址<textarea readonly value={manual}></textarea></label>{/if}
</section>{/if}
