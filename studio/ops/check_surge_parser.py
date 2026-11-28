"""Check synthetic examples with Surge's official parser. Never read an installation or take input."""
import json
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import uuid4

from studio import store as s, apple

URL="https://services.nssurge.com/v1/"
def request(path, profile=None):
    req=Request(URL+path,headers={"Content-Type":"text/plain","User-Agent":"MagicPanel-Studio-qualification"},data=profile)
    with urlopen(req,timeout=18) as r:return json.load(r)

def run():
    version=request("version")["version"]
    with TemporaryDirectory() as tmp:
        s.ROOT=Path(tmp);s.DB=s.ROOT/"studio.sqlite3";s.init()
        host={"server":"example.net","port":443}
        nodes=[dict(host,type="hysteria2",name="h2",auth="example",ports="3000-3100",sni="example.net"),
               dict(host,type="tuic",name="t4",token="example"),
               dict(host,type="tuic",name="t5",uuid=str(uuid4()),password="example"),
               dict(host,type="vmess",name="vm",uuid=str(uuid4()),alterId=0,tls=True,cipher="aes-128-gcm")]
        cfg={"proxies":nodes,"proxy-groups":[{"name":"route","type":"select","proxies":[x["name"] for x in nodes]}],
             "rules":["DOMAIN-SUFFIX,example.org,route","DST-PORT,443,route","MATCH,DIRECT"]}
        with s.tx(True) as c:
            doc=s.read_blob(c,apple.build(c,cfg,"surge",platform="macos")["config"])
    for text,expected in ((doc,True),(doc.replace(b"h2 = hysteria2, example.net, 443",b"h2 = hysteria2, example.net"),False)):
        res=request("config/validate",text)
        if res.get("valid") is not expected:
            raise ValueError("合成配置检查结果与预期不同："+str(res.get("error",{}))[:400])
    print(f"Surge parser {version}: accepted complete synthetic profile, rejected malformed control")

if __name__=="__main__":
    if len(sys.argv)!=1:raise SystemExit("只允许内置合成样例")
    run()
