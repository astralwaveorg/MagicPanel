"""Qualify a configured egress with a real TLS exchange. No URLs, listeners or core options from users."""
import ipaddress
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time

import httpx
from . import compiler as cc
from .dialects import normalize

URLS = ("https://www.gstatic.com/generate_204", "https://cp.cloudflare.com/generate_204")
TYPES = {"ss", "vmess", "vless", "trojan", "hysteria", "hysteria2", "tuic", "anytls", "http", "socks5"}
SCALARS = set("""name type server port password username uuid alterId cipher network tls udp tfo sni servername
skip-cert-verify fingerprint client-fingerprint flow packet-encoding auth auth-str token up down ports hop-interval
obfs obfs-password protocol plugin ws-path fast-open congestion-controller udp-relay-mode disable-sni reduce-rtt
ip-version udp-over-tcp""".split())
NESTED = {"ws-opts":{"path","headers","max-early-data","early-data-header-name","v2ray-http-upgrade","v2ray-http-upgrade-fast-open"},
          "ws-headers":{"Host","host"}, "reality-opts":{"public-key","short-id","support-x25519mlkem768"},
          "plugin-opts":{"host","mode","tls","skip-cert-verify","path","mux","password","version","headers"},
          "grpc-opts":{"grpc-service-name"}}
class Restricted(ValueError): pass

def public_ip(host,port):
    rows=socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)
    ips=[ipaddress.ip_address(row[4][0]) for row in rows]
    if not ips or any(not ip.is_global or ip.is_multicast or ip.is_unspecified or (ip.version==6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo)) for ip in ips):
        raise Restricted
    return str(next((ip for ip in ips if ip.version==4),ips[0]))

def prepare(original):
    n={k:v for k,v in normalize(original,"mihomo").items() if v is not None}
    for key in ("benchmark-disabled","benchmark-url","benchmark-timeout"):
        n.pop(key,None)
    if n.get("type") not in TYPES or set(n)-SCALARS-NESTED.keys()-{"alpn"} or n.get("plugin") not in (None,"shadow-tls","obfs","v2ray-plugin"):
        raise Restricted
    if any(not isinstance(v,(bool,int,float,str)) for k,v in n.items() if k in SCALARS):raise Restricted
    if "alpn" in n and not (isinstance(n["alpn"],list) and all(isinstance(v,str) for v in n["alpn"])):raise Restricted
    for k,allowed in NESTED.items():
        if k not in n:continue
        obj=n[k]
        if not isinstance(obj,dict) or set(obj)-allowed:raise Restricted
        for a,b in obj.items():
            if a=="headers":
                if not isinstance(b,dict) or not all(isinstance(x,str) and isinstance(y,str) for x,y in b.items()):raise Restricted
            elif not isinstance(b,(str,int,bool)):raise Restricted
    host=n["server"]
    if not isinstance(host,str) or "%" in host:raise Restricted
    # Pin the dial destination. Retain TLS identity and default WS authority when the source used a hostname.
    ip=public_ip(host,int(n["port"]))
    if ip!=host:
        if n["type"] in ("vless","vmess"):n.setdefault("servername",host)
        elif n["type"] in ("hysteria","hysteria2","anytls","tuic","trojan","http","socks5"):n.setdefault("sni",host)
        if n.get("network")=="ws" and not n.get("ws-headers"):
            opts=dict(n.get("ws-opts",{}));hdr=dict(opts.get("headers",{}))
            if not any(k.lower()=="host" for k in hdr):hdr["Host"]=host
            opts["headers"]=hdr;n["ws-opts"]=opts
    n.update(name="checked-egress",server=ip)
    return n

def measure(original):
    try:n=prepare(original)
    except Restricted:return "unsupported",0
    except (KeyError,OSError,ValueError,TypeError):return "unreachable",0
    binary=Path(os.getenv("STUDIO_CORE_DIR","/opt/studio-core"))/"mihomo"
    if not binary.is_file():raise RuntimeError("节点检测核心不存在")
    with tempfile.TemporaryDirectory(prefix="studio-probe-") as td:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        token=secrets.token_hex(18)
        cfg={"port":port,"allow-lan":False,"bind-address":"127.0.0.1","authentication":["probe:"+token],
             "log-level":"silent","proxies":[n],"rules":["MATCH,checked-egress"]}
        f=Path(td)/"config.yaml";f.write_text(cc.dump(cfg));f.chmod(0o600)
        env={**os.environ,"GOMAXPROCS":"1"}
        with subprocess.Popen([str(binary),"-d",td,"-f",str(f)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env) as proc:
            try:
                for _ in range(100):
                    if proc.poll() is not None:return "unsupported",0
                    try:
                        with socket.create_connection(("127.0.0.1",port),timeout=.1):break
                    except OSError:time.sleep(.04)
                else:raise RuntimeError("检测核心未就绪")
                with httpx.Client(proxy=f"http://probe:{token}@127.0.0.1:{port}",trust_env=False,timeout=5) as h:
                    for url in URLS:
                        start=time.monotonic()
                        try:
                            with h.stream("GET",url) as resp:
                                if resp.status_code==204:return "ok",max(1,round((time.monotonic()-start)*1000))
                        except httpx.HTTPError:pass
                return "failed",0
            finally:
                proc.terminate()
                try:proc.wait(2)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
