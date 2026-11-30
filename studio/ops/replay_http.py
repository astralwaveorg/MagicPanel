"""Run inside an isolated, network-none Studio image; expose only an aggregate digest."""
import hashlib,hmac,http.client,json,os,re,shutil,subprocess,sys,time
from pathlib import Path
from urllib.parse import urlencode
from studio import store as s,subscription,compiler as cc,node_health
from importlib.util import find_spec
def demand(test,why):
    if not test:raise RuntimeError(why)
def run():
    s.ROOT.mkdir(mode=0o700)
    for name in ("master.key","studio.sqlite3"):shutil.copyfile(Path("/recovery")/name,s.ROOT/name)
    s.init()
    if os.environ.get("STUDIO_REPLAY_MIGRATE")=="1":
        subprocess.run([sys.executable,"-m","studio.platform_upgrade"],stdout=sys.stderr,check=True)
    with s.tx(True) as c:
        c.execute('UPDATE automation SET enabled=0')
        # This disposable copy is offline: failed network probes must not replace the
        # evidence captured on the real network in the middle of an HTTP comparison.
        for verb in ("INSERT","UPDATE","DELETE"):
            c.execute(f"CREATE TRIGGER replay_hold_{verb} BEFORE {verb} ON node_checks BEGIN SELECT RAISE(IGNORE); END")
        # No network egress or host ports; all background writes stay in the disposable copy.
        r=c.execute("SELECT token FROM subscription_key WHERE id=1").fetchone()
        if r:token=s.unseal(r[0]).decode()
        else:
            # A new workspace may not have issued a link. Use the same disposable key in each replay.
            import base64
            token=base64.urlsafe_b64encode(hmac.digest((s.ROOT/"master.key").read_bytes(),b"Studio isolated replay key","sha256")).decode().rstrip("=")
            c.execute("INSERT INTO subscription_key VALUES(1,?,?)",(s.digest(token.encode()),s.seal(token.encode())))
        rid,cat=subscription.catalog(c,token)
        devices=[s.unseal(row[0]).decode() for row in c.execute('select token from devices order by id')]
    h="127.0.0.1";port=8043
    server=subprocess.Popen([sys.executable,"-m","uvicorn","studio.api:app","--host",h,"--port",str(port),"--no-access-log"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    def fetch(path,method="GET",headers=None):
        conn=http.client.HTTPConnection(h,port,timeout=12)
        try:
            conn.request(method,path,headers=headers or {});resp=conn.getresponse()
            return resp.status,dict((k.lower(),v) for k,v in resp.getheaders()),resp.read()
        finally:conn.close()
    try:
        for _ in range(200):
            if server.poll() is not None:raise RuntimeError("server stopped before health check")
            try:
                if fetch('/healthz')[0]==200:break
            except OSError:pass
            time.sleep(.05)
        else:raise RuntimeError("server health check timeout")
        refs=set();out=[];options=[];probe=None
        prefix='/sub/'+token+'/r/'+str(rid)+'/'
        for pid,p in sorted(cat['deliveryProfiles'].items()):
            for e,tid in sorted(p['adapters'].items()):
                for n,entry in sorted(cat['targets'][tid].items()):
                    path='/sub/'+token+'?'+urlencode(dict(template=pid,type=e,network=n))
                    code,hdr,b=fetch(path);demand(code==200 and hdr.get('x-studio-release')==str(rid),"configuration status or release changed")
                    digest=hashlib.sha256(b).hexdigest();demand(hdr.get('etag')=='"'+digest+'"',"incorrect configuration ETag")
                    out.append([pid,e,n,digest,hdr.get('content-type'),hdr.get('content-disposition')])
                    refs.update(re.findall(re.escape(prefix)+r'([a-f0-9]{64})(?![a-f0-9])',b.decode()))
                    if probe is None:probe=(path,hdr['etag'])
                    if e in ("mihomo","stash") and n=="default":
                        flags={"list":"true","sort":"true","scv":"false"}
                        if e=="mihomo":flags["tfo"]="false"
                        code,meta,content=fetch(path+'&'+urlencode(flags))
                        # Normalise the one intended change across versions: eligibility. Prove
                        # the actual response against an independent projection of the complete
                        # HTTP artifact, then fingerprint the same flagged nodes across images.
                        with s.tx() as c:
                            eligible_only=node_health.strict(c) and find_spec("studio.node_lists") is not None
                            ev=node_health.evidence(c)
                        _,params,_=subscription.options([("template",pid),("type",e),("network",n),*flags.items()],cat)
                        snapshot=subscription.render(b,"",rid,params,2)
                        expected=snapshot
                        remaining=cc.load(b).get("proxies",[])
                        if eligible_only:
                            approved={x["name"] for x in remaining if not x.get("dialer-proxy") and
                                      node_health.status(node_health.key(x),ev,time.time())[0]=="ok"}
                            remaining=[x for x in cc.load(snapshot)["proxies"] if x["name"] in approved]
                            expected=cc.dump({"proxies":remaining}).encode()
                        if not remaining and eligible_only:
                            demand(code==503,"an empty checked provider was served")
                        else:
                            demand(code==200 and meta.get("x-studio-release")==str(rid) and content==expected,
                                   "node-list members, settings, bytes or status changed unexpectedly")
                        options.append([pid,e,hashlib.sha256(snapshot).hexdigest()])
        demand(probe is not None,"no issued configurations")
        code,_,b=fetch(probe[0],headers={"If-None-Match":probe[1]});demand(code==304 and not b,"conditional request failed")
        assets=[]
        for key in sorted(refs):
            code,hdr,b=fetch(prefix+key)
            demand(code==200 and hashlib.sha256(b).hexdigest()==key,"immutable resource mismatch")
            assets.append([key,hdr.get('content-type')])
        dev=[]
        for i,dt in enumerate(devices):
            code,hdr,b=fetch('/feed/'+dt+'/config.yaml')
            dev.append([i,code,hashlib.sha256(b).hexdigest(),hdr.get('content-type')])
        demand(all(x[1]==200 for x in dev),"an issued device feed failed")
        print(json.dumps(dict(release=rid,configs=len(out),list_variants=len(options),resources=len(assets),devices=len(dev),fingerprint=hashlib.sha256(json.dumps([out,options,assets,dev],sort_keys=True).encode()).hexdigest())))
    finally:
        server.terminate()
        try:server.wait(timeout=5)
        except subprocess.TimeoutExpired:server.kill();server.wait()
if __name__=='__main__':
    try:run()
    except Exception as e:
        print('Replay failed:',str(e) if type(e)==RuntimeError else type(e).__name__,file=sys.stderr)
        raise SystemExit(1)
