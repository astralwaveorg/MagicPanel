"""Checked, standalone node feeds. Never probe a host or fetch an upstream while serving."""
import base64
import ipaddress
import re
import time
from urllib.parse import quote, urlencode

from . import apple, compiler, node_health, store, subscription
from .published_yaml import read_node


def rocket_uri(n):
    """Only emit share links whose handshake options we can serialize without loss."""
    typ=n["type"]
    common={"name","type","server","port","udp"}
    tls={"tls","sni","servername","skip-cert-verify","network"}
    allowed={"ss":{"cipher","password"},"trojan":{"password"}|tls,
             "vless":{"uuid","flow","encryption","client-fingerprint","reality-opts","ws-opts","ws-path","ws-headers"}|tls,
             "hysteria2":{"password","sni","skip-cert-verify","obfs","obfs-password"}}
    if typ not in allowed or set(n)-common-allowed[typ] or n.get("udp") is False:return None
    host=str(n["server"])
    if ":" in host:host="["+str(ipaddress.IPv6Address(host))+"]"
    elif not re.fullmatch(r"[A-Za-z0-9.-]+",host):return None
    if not 1<=int(n["port"])<=65535:return None
    if typ=="ss":
        credentials=n["cipher"]+":"+n["password"]
        auth=quote(credentials,safe=":") if n["cipher"].startswith("2022-") else base64.urlsafe_b64encode(credentials.encode()).decode().rstrip("=")
    else:auth=quote(n["uuid"] if typ=="vless" else n["password"],safe="")
    query={}
    sni=n.get("servername") or n.get("sni")
    if sni:query["sni"]=sni
    if n.get("skip-cert-verify"):query["insecure" if typ=="hysteria2" else "allowInsecure"]="1"
    net=n.get("network") or "tcp"
    if typ=="vless":
        query["encryption"]=n.get("encryption") or "none"
        if query["encryption"]!="none":return None
        query["security"]="tls" if n.get("tls") else "none"
        if n.get("flow"):query["flow"]=n["flow"]
        if n.get("client-fingerprint"):query["fp"]=n["client-fingerprint"]
        if reality:=n.get("reality-opts"):
            if set(reality)-{"public-key","short-id"} or not reality.get("public-key"):return None
            query.update(security="reality",pbk=reality["public-key"])
            if reality.get("short-id"):query["sid"]=reality["short-id"]
        query["type"]=net
        if net=="ws":
            ws=n.get("ws-opts") or {}
            if set(ws)-{"path","headers"}:return None
            headers=ws.get("headers",n.get("ws-headers",{}))
            if set(k.lower() for k in headers)-{"host"}:return None
            query["path"]=ws.get("path",n.get("ws-path","/"))
            if headers:query["host"]=next(iter(headers.values()))
        elif net!="tcp" or any(n.get(k) for k in ("ws-opts","ws-path","ws-headers")):return None
    elif net!="tcp" or typ=="trojan" and n.get("tls") is False:return None
    if typ=="hysteria2" and ("obfs" in n or "obfs-password" in n):
        if n.get("obfs")!="salamander" or not n.get("obfs-password"):return None
        query.update(obfs="salamander");query["obfs-password"]=n["obfs-password"]
    return f'{typ}://{auth}@{host}:{n["port"]}'+("?"+urlencode(query) if query else "")+"#"+quote(n["name"],safe="")


def classic(n):
    # A conservative provider for clients using the original Clash core. Never discard a
    # transport option just to make a newer protocol look valid on an older client.
    common={"name","type","server","port","udp"}
    extra={"ss":{"cipher","password"},"trojan":{"password","sni","skip-cert-verify"},
           "socks5":{"username","password","tls","skip-cert-verify"},
           "http":{"username","password","tls","skip-cert-verify"},
           "vmess":{"uuid","alterId","cipher","tls","servername","skip-cert-verify","network","ws-opts"}}
    typ=n["type"]
    if typ not in extra or set(n)-common-extra[typ]:return False
    if typ=="ss" and n.get("cipher") not in ("aes-128-gcm","aes-256-gcm","chacha20-ietf-poly1305"):return False
    if typ=="vmess" and (n.get("network","tcp") not in ("tcp","ws") or set(n.get("ws-opts") or {})-{"path","headers"}):return False
    return True

def build(c,cat,opts):
    engine=opts["_engine"];p=cat.get("deliveryProfiles",cat["profiles"])[opts["_profile"]]
    native=engine in apple.KINDS
    tid=(p["adapters"].get("stash") or p["adapters"].get("mihomo")) if native else p["adapters"][engine]
    entry=cat["targets"][tid][opts.get("network","default")]
    cfg=compiler.load(store.read_blob(c,entry["config"]))
    if cfg.get("proxy-providers"):raise ValueError("外部节点提供者未展开，不能提供已检测的节点清单")
    ev=node_health.evidence(c);now=int(time.time());out=[];unverified=incompatible=0
    hidden=p.get("node_adapters",{}).get(engine,{})
    for row in cfg.get("proxies",[]):
        try:
            if node_health.status(node_health.key(row),ev,now)[0]!="ok":
                unverified+=1;continue
            # A provider cannot resolve references to groups in the original complete profile.
            if row.get("dialer-proxy") or row["name"] in hidden:raise ValueError()
            if opts.get("_classic") and not classic(row):raise ValueError()
            if engine=="shadowrocket":
                value=rocket_uri(read_node(row,"mihomo"))
                if not value:raise ValueError()
            elif native:
                label=apple.scalar(row["name"])
                if "=" in label or label.startswith(("[","!","//")) or label.upper() in ("DIRECT","REJECT") or row["type"]=="wireguard":raise ValueError()
                value=label+" = "+apple.node(read_node(row,"stash"),engine)
            else:
                value=read_node(row,engine) if entry.get("yaml_revision",1)==1 else row
            out.append((row["name"],value))
        except (ValueError,TypeError,KeyError):incompatible+=1
    if opts.get("sort"):out.sort(key=lambda x:x[0].casefold())
    values=[v for _,v in out]
    if native:
        body=("\n".join(values)+"\n").encode() if values else b""
        if engine=="shadowrocket":body=base64.b64encode(body)
    else:
        body=compiler.dump({"proxies":values}).encode()
        if "scv" in opts or "tfo" in opts:
            # A legacy URL can override these flags. Check original credentials before applying them.
            body=subscription.render(body,"",0,opts,yaml_revision=2)
    return body,dict(count=len(out),unverified=unverified,incompatible=incompatible,
                     format="links" if engine=="shadowrocket" else "policy" if native else "yaml")
