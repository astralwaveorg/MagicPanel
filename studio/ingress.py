"""Verify OmniSub's parsed node against its source before any consumer can store it."""
import base64
import re
from urllib.parse import parse_qsl, unquote, urlsplit
from .dialects import hy2_secret


# Node parsing needs no rules. An omitted config loads OmniSub's remote default even for list=true.
_NODE_PROFILE = "data:text/plain;base64," + base64.b64encode(
    b"[custom]\nenable_rule_generator=false\n"
).decode("ascii")


def _port(node):
    raw = node.get("port")
    if isinstance(raw, bool) or not str(raw).isascii() or not str(raw).isdigit() or len(str(raw)) > 5 or not 1 <= int(raw) <= 65535:
        raise ValueError("转换器返回的端口无效")
    return int(raw)


def checked_uris(uris, convert):
    from .compiler import load
    # Keep input order intact. A credential from another host must never pass a set comparison.
    result = []
    for start in range(0, len(uris), 80):
        batch = uris[start:start + 80]
        doc = load(convert({"target": "clash", "list": "true", "emoji": "false",
                            "sort": "false", "insert": "false", "config": _NODE_PROFILE, "url": "|".join(batch)}))
        rows = doc.get("proxies") if isinstance(doc, dict) else None
        if not isinstance(rows, list) or len(rows) != len(batch):
            raise ValueError("部分输入未被解析，请按协议分批检查")
        for uri, node in zip(batch, rows):
            if not isinstance(node, dict):
                raise ValueError("转换器返回的节点格式无效")
            scheme = uri.split(":", 1)[0].lower()
            if scheme in ("hy2", "hysteria2"):
                node = checked_hy2(uri, node)
            elif node.get("type") in ("hysteria2", "hy2"):
                raise ValueError("转换结果与输入顺序不一致")
            elif scheme in ("vless", "trojan", "anytls", "tuic"):
                p = urlsplit(uri)
                if node.get("type") != scheme or str(node.get("server","")).casefold() != (p.hostname or "").casefold() or _port(node) != (p.port or 443):
                    raise ValueError("转换后的节点端点与输入不一致")
                key = "uuid" if scheme in ("vless","tuic") else "password"
                if node.get(key) != unquote(p.username or "") or (scheme=="tuic" and node.get("password")!=unquote(p.password or "")):
                    raise ValueError("转换后的节点凭据与输入不一致")
            result.append(node)
    return result


def checked_hy2(uri, node):
    p = urlsplit(uri)
    auth, sep, endpoint = p.netloc.rpartition("@")
    if not sep or not auth or re.search(r"%(?![0-9a-fA-F]{2})", auth):
        raise ValueError("Hysteria2 链接中的认证字段无效")
    # Hysteria2 permits a port range in the authority; require an explicit YAML node for that form.
    try:
        port = p.port or 443
    except ValueError:
        raise ValueError("跳端口链接请使用含完整端口范围的节点 YAML") from None
    exact = unquote(auth, errors="strict")
    if node.get("type") not in ("hy2","hysteria2") or str(node.get("server","")).casefold() != (p.hostname or "").casefold() or _port(node) != port or hy2_secret(node) not in (auth, exact):
        raise ValueError("Hysteria2 端点或凭据与输入不一致")
    out = dict(node)
    out.pop("auth", None)
    out.update(password=exact,type="hysteria2")
    params = parse_qsl(p.query, keep_blank_values=True, errors="strict")
    if len(dict(params)) != len(params):
        raise ValueError("Hysteria2 链接含重复参数")
    for key, val in params:
        if key=="insecure" and val in ("0","1","false","true"):
            out["skip-cert-verify"]=val in ("1","true")
        elif key in ("sni","obfs","obfs-password") and val:
            out[key]=val
        elif key=="pinSHA256" and re.fullmatch(r"(?:[0-9a-fA-F]{2}:?){31}[0-9a-fA-F]{2}",val):
            digest=val.replace(":","").lower()
            pins=[str(out[k]).replace(":","").lower() for k in ("fingerprint","server-cert-fingerprint") if out.get(k)]
            if any(pin!=digest for pin in pins):raise ValueError("转换后的证书指纹与输入不一致")
            out["fingerprint"]=digest
        else:
            raise ValueError("Hysteria2 链接包含尚未适配的参数，请使用节点 YAML")
    if p.fragment:
        out["name"]=unquote(p.fragment,errors="strict")
    return out
