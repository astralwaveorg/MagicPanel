"""Surge uses a WireGuard section paired with a policy, rather than inline credentials."""
import base64
import hashlib
import ipaddress
import re


def section(n):
    if n.get("peers") or n.get("amnezia-wg-option") or n.get("remote-dns-resolve") or n.get("dialer-proxy"):
        raise ValueError("此 WireGuard 多端或扩展配置需要独立客户端配置")
    def key(k):
        raw=n.get(k)
        try:valid=isinstance(raw,str) and len(base64.b64decode(raw,validate=True))==32
        except (ValueError,TypeError):valid=False
        if not valid:raise ValueError("WireGuard 密钥必须是 32 字节 Base64")
        return raw
    def ip(k,version):
        addr=ipaddress.ip_interface(n[k]).ip
        if addr.version!=version:raise ValueError("WireGuard 本地地址族错误")
        return str(addr)
    sid="wg-"+hashlib.sha256(n["name"].encode()).hexdigest()[:20]
    rows=["[WireGuard "+sid+"]","private-key = "+key("private-key"),"self-ip = "+ip("ip",4)]
    if n.get("ipv6"):rows.append("self-ip-v6 = "+ip("ipv6",6))
    if "mtu" in n:rows.append("mtu = "+str(int(n["mtu"])))
    if n.get("dns"):rows.append("dns-server = "+", ".join(str(ipaddress.ip_address(v)) for v in n["dns"]))
    host=n["server"]
    try:
        addr=ipaddress.ip_address(host);host=f"[{addr}]" if addr.version==6 else str(addr)
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}",host):raise ValueError("WireGuard 对端地址无效") from None
    port=int(n["port"])
    if not 1<=port<=65535:raise ValueError("WireGuard 端口无效")
    routes=n.get("allowed-ips",["0.0.0.0/0"]+(["::/0"] if n.get("ipv6") else []))
    if not isinstance(routes,list) or not routes:raise ValueError("WireGuard 路由范围无效")
    allowed=", ".join(str(ipaddress.ip_network(v,strict=False)) for v in routes)
    fields=["public-key = "+key("public-key"),'allowed-ips = "'+allowed+'"',"endpoint = "+host+":"+str(port)]
    if n.get("pre-shared-key"):fields.append("preshared-key = "+key("pre-shared-key"))
    if n.get("persistent-keepalive"):fields.append("keepalive = "+str(int(n["persistent-keepalive"])))
    if n.get("reserved"):
        v=n["reserved"]
        if not isinstance(v,list) or len(v)!=3 or any(type(b)!=int or not 0<=b<=255 for b in v):raise ValueError("WireGuard reserved 需要三个字节")
        fields.append("client-id = "+"/".join(map(str,v)))
    rows.append("peer = ("+", ".join(fields)+")")
    return "wireguard, section-name="+sid,rows
