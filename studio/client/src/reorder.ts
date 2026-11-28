export type Move='up'|'down'|'top'|'bottom'|'before'|'after'
export function shifted(ids:string[],selection:string[],fixed:string[],move:Move,anchor=''){
 const locks=new Set(fixed), chosen=new Set(selection.filter(x=>!locks.has(x)))
 const work=ids.filter(x=>!locks.has(x)), pinned=ids.filter(x=>locks.has(x))
 if(!chosen.size)return ids
 if(move==='up'||move==='down'){
  if(move==='down')work.reverse()
  for(let i=1;i<work.length;i++)if(chosen.has(work[i])&&!chosen.has(work[i-1]))[work[i-1],work[i]]=[work[i],work[i-1]]
  if(move==='down')work.reverse()
  return [...work,...pinned]
 }
 const picked=work.filter(x=>chosen.has(x)),rest=work.filter(x=>!chosen.has(x))
 let at=move==='top'?0:rest.length
 if(move==='before'||move==='after'){
  at=rest.indexOf(anchor);if(at<0)return ids
  if(move==='after')at++
 }
 return [...rest.slice(0,at),...picked,...rest.slice(at),...pinned]
}
