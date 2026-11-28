"""Isolated end-to-end release: verify every published subscription, its rule asset and carrier intent."""
import json
import secrets
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
import httpx
from fastapi.testclient import TestClient
from . import api,compiler as cc,store as s,service,subscription,recovery
from .init import initialize


def run():
    with tempfile.TemporaryDirectory() as tmp:
        s.ROOT=Path(tmp)/"data";s.DB=s.ROOT/"studio.sqlite3";s.init()
        pw=secrets.token_urlsafe(20);secrets_by_name={n:secrets.token_urlsafe(16) for n in ("East","West")}
        with s.tx(True) as c:
            initialize(c,"qa",pw)
            rev,w=s.workspace(c);asset=s.put_blob(c,b"payload: ['+.example.org']\n")
            w["rules"]["media"]="RULE-SET,scope,默认出口";w["policies"]["default"]["order"].insert(0,"media")
            for t in w["templates"].values():
                t["order"].insert(0,"media")
                t["base"].update(proxies=[{"name":n,"type":"hysteria2","server":"example.net","port":443,"auth":k} for n,k in secrets_by_name.items()])
                t["base"]["proxy-groups"][0]["proxies"]=["East","West"]
                t["base"]["rule-providers"]={"scope":{"type":"http","format":"yaml","behavior":"domain","url":"studio:"+asset}}
            w["networks"]["mobile"]["groups"]={"默认出口":{"type":"fallback","prefer":["West","East"]}}
            c.execute("UPDATE draft SET revision=2,body=?",(s.encode_workspace(w),))
            rid=cc.publish(c,"qa",2);token=subscription.issue(c);_,cat=subscription.catalog(c,token)
        count=0;engines=set();validated=set()
        with TestClient(api.app,base_url=api.ORIGIN) as h:
            for pid,p in cat["deliveryProfiles"].items():
                for eng in p["adapters"]:
                    for net in cat["networks"]:
                        resp=h.get("/sub/"+token,params={"template":pid,"type":eng,"network":net})
                        assert resp.status_code==200 and resp.headers["x-studio-release"]==str(rid)
                        names=["West","East"] if net=="mobile" else ["East","West"]
                        if eng in ("stash","mihomo"):
                            cfg=cc.load(resp.content)
                            assert cfg["proxy-groups"][0]["proxies"]==names and cfg["rules"]==["RULE-SET,scope,默认出口","MATCH,默认出口"]
                            assert all(n["auth" if eng=="stash" else "password"]==secrets_by_name[n["name"]] for n in cfg["proxies"])
                            target=cfg["rule-providers"]["scope"]["url"]
                        else:
                            rows=resp.text.splitlines();assert rows[-1]=="FINAL,默认出口"
                            group=next(row for row in rows if row.startswith("默认出口 = "));assert ", ".join(names) in group
                            for n,v in secrets_by_name.items():
                                row=next(row for row in rows if row.startswith(n+" = "))
                                assert ("auth=" if eng=="shadowrocket" else "password=")+v in row
                            target=next(row.split(",")[1] for row in rows if row.startswith("RULE-SET,"))
                        obj=h.get(target)
                        assert obj.status_code==200 and s.digest(obj.content)==urlsplit(target).path.rsplit("/",1)[1]
                        assert (b"payload:" in obj.content) if eng in ("stash","mihomo") else (b"DOMAIN-SUFFIX,example.org" in obj.content)
                        count+=1;engines.add(eng);validated.add(pid)
            assert h.get("/sub/"+secrets.token_urlsafe(32)).status_code==404
        return {"combinations":count,"profiles":len(validated),"formats":sorted(engines),"restore":recovery.snapshot(s.ROOT,Path(tmp)/"restore")}


if __name__=="__main__":print(json.dumps(run(),ensure_ascii=False))
