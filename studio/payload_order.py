"""Move original YAML items in an editor buffer; never write to the repository or draft."""
import re
import yaml
from . import compiler, store


_TAIL=re.compile(r"[^\r\n]*")


def arrange(body):
    text=body.get("content")
    if not isinstance(text,str) or not 0<len(text.encode())<=1_000_000:
        raise ValueError("规则正文为空或超过 1 MB")
    doc=compiler.load(text)
    values=doc.get("payload") if isinstance(doc,dict) else None
    if not isinstance(values,list) or len(values)>20_000 or not all(isinstance(x,str) for x in values):
        raise ValueError("批量排序支持最多 20000 条 YAML 文本规则，可在正文中直接调整其他格式")
    root=yaml.compose(text,Loader=yaml.SafeLoader)
    seq=next((v for k,v in root.value if k.value=="payload"),None)
    if not isinstance(seq,yaml.SequenceNode):
        raise ValueError("请在 YAML 正文中调整引用的列表")
    spans=[];last=0
    for node in seq.value:
        a,b=node.start_mark.index,node.end_mark.index
        if a<last or a>=b or node.start_mark.line!=node.end_mark.line:
            raise ValueError("正文包含别名或跨行条目，请在编辑器中直接移动，保留原有格式")
        if not seq.flow_style:
            # Move a trailing inline comment with its rule. Keep line endings, section
            # comments, the document header and footer at their original positions.
            start=text.rfind("\n",0,a)+1
            if not re.fullmatch(r" *- +",text[start:a]):
                raise ValueError("此 YAML 使用了特殊缩进，请在正文中直接调整")
            b=_TAIL.match(text,b).end()
        spans.append((a,b));last=b
    ids=[str(i) for i in range(len(values))]
    stamp=store.digest(text.encode())
    if "order" not in body:return {"items":list(zip(ids,values)),"fixed":[],"stamp":stamp}
    if stamp!=body.get("stamp"):raise ValueError("正文已变化，请取消排序后重新打开")
    order=body["order"]
    if not isinstance(order,list) or not all(isinstance(i,str) for i in order) or len(order)!=len(ids) or set(order)!=set(ids):
        raise ValueError("请保留所有规则，每条只能出现一次")
    out=[];end=0
    for (a,b),i in zip(spans,order):
        x,y=spans[int(i)]
        out.extend((text[end:a],text[x:y]));end=b
    result="".join([*out,text[end:]])
    if compiler.load(result)!={**doc,"payload":[values[int(i)] for i in order]}:
        raise ValueError("无法无损调整此 YAML，请在正文中直接移动")
    return {"content":result}
