"""Validate the portable primitives. Engine-specific grammar remains in its renderer."""
import re
import ipaddress
from . import compiler as cc

DOMAIN=re.compile(r"(?=.{1,253}$)(?:[A-Za-z0-9_](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9_])?\.)*[A-Za-z0-9_](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9_])?\Z")
def validate(line):
    if not isinstance(line,str) or not line or any(c in line for c in ("\r","\n","\x00")):raise ValueError("规则须为单行文本")
    fields=line.split(",");kind=fields[0]
    if len(fields)<2 or not fields[-1].strip():raise ValueError("规则缺少去向")
    if kind in ("MATCH","FINAL"):
        if len(fields)!=2:raise ValueError("兜底规则只能包含去向")
        return
    if len(fields)<3:raise ValueError("规则缺少匹配值或去向")
    value=fields[1]
    if kind in ("DOMAIN","DOMAIN-SUFFIX") and value!="{FEED_HOST}":
        try:a=value.encode("idna").decode()
        except UnicodeError:raise ValueError("域名格式无效") from None
        if not DOMAIN.fullmatch(a):raise ValueError("请填写域名，不含协议、路径或通配符")
    if kind in ("IP-CIDR","IP-CIDR6","SRC-IP-CIDR"):
        try:
            net=ipaddress.ip_network(value,strict=False)
            if kind=="IP-CIDR6" and net.version!=6:raise ValueError
        except ValueError:raise ValueError("IP 网段格式无效") from None
    if kind in ("DST-PORT","SRC-PORT"):
        for v in value.split("/"):
            m=re.fullmatch(r"(\d{1,5})(?:-(\d{1,5}))?",v)
            if not m or not 1<=int(m[1])<=int(m[2] or m[1])<=65535:raise ValueError("端口或端口范围无效")
    if kind in ("DOMAIN","DOMAIN-SUFFIX","DOMAIN-KEYWORD","RULE-SET","IP-CIDR","IP-CIDR6","DST-PORT","SRC-PORT"):
        if any(v not in ("no-resolve","no-track","pre-matching","src") for v in fields[3:]):raise ValueError("规则含不能识别的修饰符")


def overlaps(w,t):
    suffix={};networks={};result=[]
    for rid in t["order"]:
        if w.get("rule_state",{}).get(rid,{}).get("disabled"):continue
        line=t.get("resolved_rules",{}).get(rid,w["rules"][rid]);fields=line.split(",")
        typ,val=fields[:2];earlier=None
        if typ in ("DOMAIN","DOMAIN-SUFFIX"):
            parts=val.casefold().split(".")
            earlier=next((suffix[".".join(parts[i:])] for i in range(len(parts)) if ".".join(parts[i:]) in suffix),None)
            if typ=="DOMAIN-SUFFIX":suffix.setdefault(val.casefold(),rid)
        elif typ in ("IP-CIDR","IP-CIDR6"):
            try:n=ipaddress.ip_network(val,strict=False)
            except ValueError:continue
            for prefix in range(n.prefixlen+1):
                key=(n.version,int(n.network_address)>>(n.max_prefixlen-prefix),prefix,tuple(fields[3:]))
                if key in networks:earlier=networks[key];break
            networks.setdefault((n.version,int(n.network_address)>>(n.max_prefixlen-n.prefixlen),n.prefixlen,tuple(fields[3:])),rid)
        if earlier and earlier!=rid:result.append({"id":rid,"earlier":earlier,"issue":"前面的范围已覆盖此条件"})
    return result
