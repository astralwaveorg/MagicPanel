"""Exercise authenticated reads against a restored copy. Use a temporary in-copy session only."""
import concurrent.futures
import math
import secrets
import time
from fastapi.testclient import TestClient
from . import api,store as s,subscription


def run():
    token=secrets.token_urlsafe(28)
    with s.tx(True) as c:
        row=c.execute("SELECT name FROM users LIMIT 1").fetchone()
        c.execute("INSERT INTO sessions VALUES(?,?,?)",(s.digest(token.encode()),row[0],int(time.time())+120))
        key=subscription.issue(c)
    out={}
    with TestClient(api.app,base_url=api.ORIGIN) as h:
        for label,url in (("feed","/sub/"+key+"?platform=windows&type=mihomo"),("inventory","/api/state")):
            def read(_):
                start=time.monotonic()
                r=h.get(url,headers={"Cookie":api.COOKIE+"="+token});r.raise_for_status()
                return (time.monotonic()-start)*1000
            read(0)
            for workers in (1,2):
                with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:times=sorted(pool.map(read,range(24)))
                out[label+"_"+str(workers)+"_p95_ms"]=round(times[math.ceil(len(times)*.95)-1],1)
    return out
