"""Explicit substitutions for one Apple client; apply after carrier selection and before rendering."""
from copy import deepcopy
from . import inventory, compiler as cc


def parse(text):
    if not isinstance(text,str) or len(text)>120000:raise ValueError("适配表过大")
    out={}
    for i,line in enumerate(text.splitlines(),1):
        if not line.strip():continue
        a,sep,b=line.partition(" => ")
        if not sep or not a.strip() or not b.strip() or a==b or a.strip() in out:raise ValueError(f"第 {i} 行请填写不同的「原节点 => 替代节点」")
        out[a.strip()]=b.strip()
    if set(out)&set(out.values()):raise ValueError("替代节点不能再次被替代")
    return out


def apply(cfg,mapping):
    if not mapping:return cfg
    cfg=deepcopy(cfg)
    names={n["name"] for n in cfg.get("proxies",[])}
    if (set(mapping)|set(mapping.values()))-names:raise ValueError("客户端节点适配引用了不存在或已停用的节点")
    cfg["proxies"]=[n for n in cfg["proxies"] if n["name"] not in mapping]
    for n in cfg["proxies"]:
        if n.get("dialer-proxy") in mapping:n["dialer-proxy"]=mapping[n["dialer-proxy"]]
    for g in cfg.get("proxy-groups",[]):
        if "proxies" in g:g["proxies"]=list(dict.fromkeys(mapping.get(x,x) for x in g["proxies"]))
    cfg["rules"]=[inventory.target(l,cc.rule_target(l),mapping.get(cc.rule_target(l),cc.rule_target(l))) for l in cfg["rules"]]
    return cfg


def issues(cfg,kind):
    from . import apple
    from .dialects import normalize
    good=[];bad=[]
    for n in cfg.get("proxies",[]):
        try:apple.node(normalize(n,"stash"),kind)
        except (KeyError,ValueError,TypeError) as e:
            reason=str(e) if isinstance(e, ValueError) else "缺少必需字段"
            bad.append({"name":n["name"],"type":n["type"],"reason":reason[:120]})
        else:good.append(n["name"])
    return {"unavailable":bad,"available":good}
