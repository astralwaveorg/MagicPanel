"""Run in an isolated Studio image with its private converter. Uses only ephemeral local examples."""
import secrets
from urllib.parse import quote
from studio import assistant, compiler, converter, store

def require(condition):
    if not condition:raise RuntimeError("本地节点未能完整转换")

def run():
    from pathlib import Path
    if not str(Path(store.ROOT).resolve()).startswith("/tmp/"):raise RuntimeError("请使用独立临时数据目录")
    store.init()
    secret=secrets.token_hex(12)+"@%3A"
    uri="hy2://"+quote(secret,safe="")+"@example.net:443#sample"
    for engine,key in (("stash","auth"),("mihomo","password"),("surge","password"),("shadowrocket","auth")):
        if engine in ("stash","mihomo"):
            n,=assistant.convert(uri,engine)
            require(n.get(key)==secret)
        raw,summary=converter.compile_recipe(converter.opts({"sources":uri,"target":engine}))
        require(summary.get("output")==1)
        if engine in ("stash","mihomo"):
            cfg=compiler.load(raw)
            require(cfg["proxies"][0][key]==secret and cfg["rules"][-1].startswith("MATCH,"))
        else:
            body=raw.decode();require("[Proxy Group]" in body and "[Rule]" in body and "FINAL," in body and key+"="+secret in body)
    print("OmniSub offline: editor and four complete client profiles retain credentials and routing.")

if __name__=="__main__":run()
