<script lang="ts">
 import {onMount} from 'svelte'
 import {engineNames} from './formats'
 import {api} from './net'
 let {notify}:{notify:(text:string)=>void}=$props()
 let rows=$state<any[]>([]),error=$state(''),fallback=$state('')
 onMount(()=>{api('config-presets').then(r=>rows=r.items).catch(e=>error=e.message)})
 async function copy(x:any){fallback='';error='';try{const check=await fetch(x.url,{method:'HEAD'});if(!check.ok)throw Error('此配置暂时无法领取，请检查当前发布和节点检测。');try{await navigator.clipboard.writeText(x.url);notify('已复制配置的固定地址')}catch{fallback=x.url}}catch(e){error=(e as Error).message}}
</script>
{#if rows.length}<div class="sectionhead"><h2>已保存的个性配置</h2></div><div class="list">{#each rows as r}<article><div><b>{r.label}</b><small>{engineNames[r.engine]||r.engine} · {r.nodes?'仅节点':'完整配置'} · 固定地址</small></div><div class="rowbtn"><button onclick={()=>copy(r)}>复制地址</button><a class="button" href={'#subscription?preset='+encodeURIComponent(r.id)}>修改选项</a></div></article>{/each}</div>{/if}
{#if fallback}<label>手动复制地址<input readonly value={fallback}></label>{/if}{#if error}<p role="alert" class="error">{error}</p>{/if}
