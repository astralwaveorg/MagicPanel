"""Normalize candidate nodes at build time. Downloading a frozen release never calls this compiler."""
import re
from .published_yaml import HY2_TYPES, hy2_secret, read_node


def hopping(value):
    text=str(value).strip().lower()
    if text in ("*","all"):text="1-65535"
    ranges=[]
    for spec in re.split(r"[,;]",text):
        m=re.fullmatch(r"(\d{1,5})(?:[:-](\d{1,5}))?",spec.strip())
        if not m:raise ValueError("跳端口范围无效")
        lo,hi=int(m[1]),int(m[2] or m[1])
        if not 1<=lo<=hi<=65535:raise ValueError("跳端口超出有效范围")
        ranges.append((lo,hi))
    return ranges


def normalize(node, engine):
    out=read_node(node,engine)
    if out.get("type")=="hysteria2" and (out.get("ports") or out.get("mport")):
        variants=[hopping(out.pop(k)) for k in ("ports","mport") if out.get(k)]
        if len(variants)>1 and variants[0]!=variants[1]:raise ValueError("跳端口范围不一致")
        ranges=variants[0];out["ports"]=",".join(str(a) if a==b else f"{a}-{b}" for a,b in ranges)
        if not out.get("port"):out["port"]=ranges[0][0]
    return out
