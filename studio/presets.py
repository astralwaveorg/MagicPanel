"""Saved choices for the unified subscription. Each saved profile has its own revocable, sealed token."""
import json,re,secrets
from . import store as s,subscription as subs

def rows(c,origin):
    return [{"id":r[0],"label":r[1],"url":origin+"/p/"+s.unseal(r[3]).decode(),**json.loads(r[2])} for r in c.execute("SELECT id,label,options,token FROM config_presets ORDER BY label,id")]

def save(c,p):
    label=p.get("label");rid=p.get("id")
    if not isinstance(label,str) or not 1<=len(label.strip())<=80:raise ValueError("请填写 1–80 字的配置名")
    label=label.strip()
    if rid and not c.execute("SELECT 1 FROM config_presets WHERE id=?",(rid,)).fetchone():raise ValueError("保存的配置不存在")
    if c.execute("SELECT 1 FROM config_presets WHERE label=? AND id!=?",(label,rid or "")).fetchone():raise ValueError("已有同名配置")
    if not rid and c.execute("SELECT count(*) FROM config_presets").fetchone()[0]>=100:raise ValueError("最多保存 100 份个性配置")
    key=c.execute("SELECT token FROM subscription_key WHERE id=1").fetchone()
    if not key:raise ValueError("请先发布可领取的配置")
    _,cat=subs.catalog(c,s.unseal(key[0]).decode())
    o={k:p.get(k) for k in ("pid","app","engine","network","name","nodes","sorted","scv","tfo")}
    pf=cat.get("deliveryProfiles",cat["profiles"]).get(o["pid"])
    if not pf or o["engine"] not in pf["adapters"] or o["network"] not in cat["networks"]:raise ValueError("发布版本不包含此平台、格式或线路")
    if not isinstance(o["app"],str) or not re.fullmatch("[a-z0-9_-]{1,40}",o["app"]):raise ValueError("客户端无效")
    if not isinstance(o["name"],str) or not re.fullmatch(r"[\w .（）()-]{0,80}",o["name"]) or o["name"] in (".",".."):raise ValueError("输出名称无效")
    if any(type(o[k]) is not bool for k in ("nodes","sorted")) or any(o[k] not in ("inherit","true","false") for k in ("scv","tfo")):raise ValueError("输出选项无效")
    if rid:
        old=json.loads(c.execute("SELECT options FROM config_presets WHERE id=?",(rid,)).fetchone()[0])
        if (old["engine"],old["nodes"])!=(o["engine"],o["nodes"]):raise ValueError("改变引擎或内容类型请另存一份，以免已有地址改变语法")
        c.execute("UPDATE config_presets SET label=?,options=? WHERE id=?",(label,json.dumps(o,ensure_ascii=False),rid))
    else:
        rid=secrets.token_hex(10);token=secrets.token_urlsafe(32).encode()
        c.execute("INSERT INTO config_presets VALUES(?,?,?,?,?)",(rid,label,json.dumps(o,ensure_ascii=False),s.digest(token),s.seal(token)))
    return rid

def resolve(c,token):
    from fastapi import HTTPException
    row=c.execute("SELECT options FROM config_presets WHERE digest=?",(s.digest(token.encode()),)).fetchone() if len(token)==43 else None
    if not row:raise HTTPException(404)
    o=json.loads(row[0])
    args=dict(template=o["pid"],type=o["engine"],network=o["network"])
    if o["name"]:args["name"]=o["name"]
    if o["nodes"]:args.update(list="true",checked="true")
    if o["sorted"] and o["engine"] in ("stash","mihomo"):args["sort"]="true"
    if not o["nodes"] and o["engine"] in ("stash","mihomo"):
        for k in ("scv","tfo"):
            if o[k]!="inherit" and (k!="tfo" or o["engine"]=="mihomo"):args[k]=o[k]
    shared=c.execute("SELECT token FROM subscription_key WHERE id=1").fetchone()
    if not shared:raise HTTPException(404)
    return s.unseal(shared[0]).decode(),args
