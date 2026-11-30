<script lang="ts">
 let {label,items,value,choose}:{label:string,items:string[],value:string,choose:(item:string)=>void}=$props()
</script>
<div class="tabs" role="group" aria-label={label}>
 {#each items as item}<button type="button" class:chosen={value===item} aria-pressed={value===item} onclick={()=>choose(item)}>{item}</button>{/each}
</div>
