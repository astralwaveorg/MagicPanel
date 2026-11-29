"""Deterministic evaluation of one routing rule against one described request.

A rule returns "yes", "no" or "unknown". "unknown" is a first-class result: when an earlier
rule cannot be decided from the supplied request fields, later matches must not be presented
as certain. Code that walks a rule list stops at the first "yes" and reports the first
"unknown" that could still win.
"""
import ipaddress
import re

MODIFIERS={"no-resolve","no-track","pre-matching","src"}
MAX_PATTERN=2000


def fields(line):
    """Split on top-level commas so logic rules such as AND,((DOMAIN,a),(NETWORK,tcp)),X work."""
    out=[];buf="";depth=0
    for ch in line:
        if ch=="(":depth+=1
        elif ch==")":depth=max(0,depth-1)
        if ch=="," and depth==0:out.append(buf);buf=""
        else:buf+=ch
    out.append(buf)
    return [x.strip() for x in out]


def kind_of(line):
    return fields(line)[0].upper() if isinstance(line,str) and line else ""


def target_of(line):
    items=line.split(",");i=len(items)-1
    while i>0 and items[i].strip().lower() in MODIFIERS:i-=1
    return items[i].strip()


def _bool(value):
    return "yes" if value else "no"


def _domain(value,req):
    name=(req.get("domain") or "").casefold().rstrip(".")
    if not name:return "unknown"
    val=str(value).casefold().rstrip(".")
    return _bool(name==val)


def _suffix(value,req):
    name=(req.get("domain") or "").casefold().rstrip(".")
    if not name:return "unknown"
    val=str(value).casefold().lstrip("+.").rstrip(".")
    return _bool(name==val or name.endswith("."+val))


def _keyword(value,req):
    name=(req.get("domain") or "").casefold()
    if not name:return "unknown"
    return _bool(str(value).casefold() in name)


def _regex(value,req):
    name=req.get("domain") or ""
    if not name:return "unknown"
    if len(value)>MAX_PATTERN:return "unknown"
    try:return _bool(re.search(value,name,re.I))
    except re.error:return "unknown"


def _wildcard(value,req):
    name=(req.get("domain") or "").casefold()
    if not name:return "unknown"
    pattern=re.escape(str(value).casefold()).replace(r"\*",".*").replace(r"\?",".")
    return _bool(re.fullmatch(pattern,name))


def _cidr(value,req,key="ip",version=None):
    raw=req.get(key)
    if not raw:return "unknown"
    try:
        addr=ipaddress.ip_address(raw);net=ipaddress.ip_network(value,strict=False)
    except ValueError:return "unknown"
    if version and net.version!=version:return "no"
    return _bool(addr.version==net.version and addr in net)


def _port(spec,value):
    if value is None:return "unknown"
    try:
        number=int(value)
    except (TypeError,ValueError):return "unknown"
    for part in str(spec).split("/"):
        m=re.fullmatch(r"(\d{1,5})(?:-(\d{1,5}))?",part.strip())
        if not m:continue
        lo=int(m[1]);hi=int(m[2] or m[1])
        if lo<=number<=hi:return "yes"
    return "no"


def _process(value,req,regex=False):
    seen=req.get("process")
    if not seen:return "unknown"
    if regex:
        try:return _bool(re.search(value,seen,re.I))
        except re.error:return "unknown"
    return _bool(str(value).casefold()==str(seen).casefold())


def _logical(kind,expr,req,resolver):
    # expr looks like ((DOMAIN,a),(NOT,((NETWORK,udp))))
    expr=expr.strip()
    if not (expr.startswith("(") and expr.endswith(")")):return "unknown"
    parts=[p.strip() for p in _split_group(expr[1:-1]) if p.strip()]
    if not parts:return "unknown"
    results=[evaluate(p[1:-1] if p.startswith("(") and p.endswith(")") else p,req,resolver) for p in parts]
    if kind=="AND":
        if "no" in results:return "no"
        return "unknown" if "unknown" in results else "yes"
    if kind=="OR":
        if "yes" in results:return "yes"
        return "unknown" if "unknown" in results else "no"
    if kind=="NOT":
        if len(results)!=1:return "unknown"
        return {"yes":"no","no":"yes"}.get(results[0],"unknown")
    return "unknown"


def _split_group(inner):
    parts=[];depth=0;buf=""
    for ch in inner:
        if ch=="(":depth+=1
        elif ch==")":depth-=1
        if ch=="," and depth==0:
            parts.append(buf);buf=""
        else:buf+=ch
    if buf.strip():parts.append(buf)
    return parts


def _member(item,req):
    """A rule-set payload entry is a condition; any trailing policy in the file is ignored."""
    items=fields(item)
    if not items:return "unknown"
    kind=items[0].upper()
    if kind in ("MATCH","FINAL"):return "yes"
    if len(items)<2 or not items[1]:return "unknown"
    return evaluate(kind+","+items[1]+",__set__",req,None)


def evaluate(line,req,resolver=None):
    """resolver(name) -> list of payload lines, or None when the rule set is unknown/binary."""
    if not isinstance(line,str) or not line:return "unknown"
    items=fields(line);kind=items[0].upper()
    if kind in ("MATCH","FINAL"):return "yes"
    if len(items)<3:return "unknown"
    value=items[1]
    if kind=="DOMAIN":return _domain(value,req)
    if kind=="DOMAIN-SUFFIX":return _suffix(value,req)
    if kind=="DOMAIN-KEYWORD":return _keyword(value,req)
    if kind=="DOMAIN-REGEX":return _regex(value,req)
    if kind=="DOMAIN-WILDCARD":return _wildcard(value,req)
    if kind=="IP-CIDR":return _cidr(value,req,version=4)
    if kind=="IP-CIDR6":return _cidr(value,req,version=6)
    if kind=="SRC-IP-CIDR":return _cidr(value,req,key="src_ip")
    if kind in ("DST-PORT","DEST-PORT"):return _port(value,req.get("port"))
    if kind=="SRC-PORT":return _port(value,req.get("src_port"))
    if kind=="PROCESS-NAME":return _process(value,req)
    if kind=="PROCESS-PATH":return _process(value,req)
    if kind=="PROCESS-NAME-REGEX":return _process(value,req,regex=True)
    if kind=="PROCESS-PATH-REGEX":return _process(value,req,regex=True)
    if kind in ("NETWORK","PROTOCOL"):
        seen=(req.get("network") or "").lower()
        if not seen:return "unknown"
        return _bool(seen==str(value).lower())
    if kind=="USER-AGENT":
        seen=req.get("user_agent")
        return "unknown" if not seen else _bool(value.casefold() in seen.casefold())
    if kind=="URL-REGEX":
        seen=req.get("url")
        return "unknown" if not seen else _regex(value,{"domain":seen})
    if kind=="RULE-SET":
        if resolver is None:return "unknown"
        payload=resolver(value)
        if payload is None:return "unknown"
        # Rule-set members carry a condition, not a destination; the referencing rule owns that.
        results=[_member(item,req) for item in payload]
        if "yes" in results:return "yes"
        return "unknown" if "unknown" in results else "no"
    if kind in ("AND","OR","NOT"):
        return _logical(kind,value,req,resolver)
    return "unknown"


def first_match(lines,req,resolver=None,ids=None):
    """Walk the effective order. Returns the first definite match plus any earlier undecidable rule."""
    ids=list(ids) if ids else [None]*len(lines)
    for index,line in enumerate(lines):
        verdict=evaluate(line,req,resolver)
        if verdict=="yes":return {"status":"match","index":index,"line":line,"id":ids[index]}
        if verdict=="unknown":
            return {"status":"undecidable","index":index,"line":line,"id":ids[index]}
    return {"status":"no-match","index":None,"line":None,"id":None}


def describe(req):
    parts=[]
    if req.get("domain"):parts.append("域名 "+req["domain"])
    if req.get("ip"):parts.append("IP "+req["ip"])
    if req.get("port") is not None:parts.append("端口 "+str(req["port"]))
    if req.get("process"):parts.append("进程 "+req["process"])
    if req.get("network"):parts.append(req["network"].upper())
    return " · ".join(parts) or "空请求"
