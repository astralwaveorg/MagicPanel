import time
import re
import socket
import ssl
import threading
from . import source_nodes, store as s, compiler as cc, assistant as ai, fetch
LOCK=threading.Lock()

class RefreshBusy(ValueError):pass

def refresh(kind,key,actor,*,manual=False):
    if not LOCK.acquire(blocking=False):raise RefreshBusy("已有刷新任务在运行，请稍后再试")
    try:
        with s.tx() as c:
            revision,w=s.workspace(c)
            table="sources" if kind=="source" else "resources"
            row=w[table][key]
            url=row.get("url")
            if not url:raise source_nodes.SourceError("此项没有远程地址")
            if kind=="source":
                # Imported airports already carry their old provenance. Adopt the pool only
                # as part of a successful refresh, never during an install or a failed fetch.
                if w.get("origin_build") and row.get("scope")!="pool" and "owned" in row:source_nodes.share_existing(w,row)
                target_rows=source_nodes.targets(w,row)
        try:body=fetch.get(url,row.get("ua") or "MagicPanel-Studio",row.get("headers") or [])
        except ssl.SSLError:raise source_nodes.SourceError("来源 TLS 校验失败，保留已有快照") from None
        except socket.gaierror:raise source_nodes.SourceError("来源域名解析失败，保留已有快照") from None
        except TimeoutError:raise source_nodes.SourceError("来源请求超时，保留已有快照") from None
        except ValueError as e:
            status=re.fullmatch(r"来源返回 HTTP (\d{3})",str(e))
            raise source_nodes.SourceError(("来源返回 HTTP "+status[1] if status else "来源地址或响应无效")+"，保留已有快照") from None
        except Exception:raise source_nodes.SourceError("无法连接来源，保留已有快照") from None
        if kind=="source":
            try:
                text=fetch.node_text(body);engines={v["engine"] for v in target_rows.values()}
                if row.get("scope")=="pool":
                    from .pool import variants as project
                    nodes=ai.parse_nodes(text,subscription=True)
                    if any(not isinstance(n,dict) or not all(n.get(k) for k in ("name","type","server","port")) or not 1<=int(n["port"])<=65535 for n in nodes):raise ValueError("节点字段无效")
                    variants,row["incompatible"]=project(nodes,engines,row.get("udp","inherit"))
                    row["snapshot_nodes"]=nodes
                else:variants={e:ai.convert(text,e,subscription=True) for e in engines}
            except (ValueError,KeyError,TypeError):raise source_nodes.SourceError("订阅解析或协议校验失败，请检查订阅格式和客户端类型；保留已有快照") from None
            count=source_nodes.apply(w,key,variants,manual)
        else:
            if row["format"]=="mrs":
                if not body.startswith(b"MRS") and not body.startswith(bytes.fromhex("28b52ffd")):raise source_nodes.SourceError("响应不符合 MRS 格式")
            elif row["format"]=="yaml":
                doc=cc.load(body)
                if not isinstance(doc,dict) or not doc.get("payload"):raise source_nodes.SourceError("响应不含有效规则")
            else:raise source_nodes.SourceError("不支持此规则资源格式")
        with s.tx(True) as c:
            oldrev,old=s.workspace(c)
            if oldrev!=revision:raise source_nodes.SourceError("刷新期间草稿已变化，请重试")
            if kind!="source":
                cid=s.put_blob(c,body);row["blob"]=cid
                for t in w["templates"].values():
                    e=t["base"].get("rule-providers",{}).get(key)
                    if e:e["url"]="studio:"+cid
            from .inventory import reconcile
            reconcile(w,old)
            changed=old!=w
            if changed:
                c.execute("UPDATE draft SET revision=revision+1,body=?",(s.encode_workspace(w),));s.event(c,actor,"更新来源快照")
                from .access import hold_for_review
                hold_for_review(c,actor)
            if kind=="source":c.execute("DELETE FROM source_refresh_queue WHERE id=?",(key,))
            c.execute("INSERT OR REPLACE INTO checks VALUES(?,?,?,?)",(kind,key,int(time.time()),""))
        return {"changed":changed,**({"nodes":count} if kind=="source" else {})}
    except Exception as exc:
        if kind in ("source","resource") and "row" in locals():
            safe="来源已变化，请重新打开"
            with s.tx(True) as c:
                _,current=s.workspace(c)
                if key in current[table] and current[table][key].get("url")==url:
                    # Persist only controlled messages; a parser can include credentials in its exception.
                    message=str(exc)
                    safe=message if isinstance(exc,source_nodes.SourceError) else "模板或节点校验未通过，已保留已有快照"
                    c.execute("INSERT OR REPLACE INTO checks VALUES(?,?,?,?)",(kind,key,int(time.time()),safe))
                    if kind=="source":c.execute("DELETE FROM source_refresh_queue WHERE id=?",(key,))
            raise ValueError(safe) from None
        raise
    finally:LOCK.release()

def due():
    with s.tx() as c:
        _,w=s.workspace(c)
        pending=c.execute("SELECT id,ticket FROM source_refresh_queue ORDER BY rowid LIMIT 1").fetchone()
        checks={(r[0],r[1]):r[2] for r in c.execute("SELECT kind,key,at FROM checks")}
    if pending:
        key,ticket=pending
        try:refresh("source",key,"订阅来源刷新")
        except RefreshBusy:return
        except (ValueError,KeyError):pass
        with s.tx(True) as c:c.execute("DELETE FROM source_refresh_queue WHERE id=? AND ticket=?",(key,ticket))
        return
    now=int(time.time())
    for kind,rows in [("source",w["sources"]),("resource",w["resources"])]:
        for k,r in rows.items():
            if r.get("maintenance")=="external":continue
            if r.get("managed") and now-checks.get((kind,k),0)>=max(300,int(r.get("interval",86400))):
                try:refresh(kind,k,"自动刷新")
                except (ValueError,KeyError):pass
                return
