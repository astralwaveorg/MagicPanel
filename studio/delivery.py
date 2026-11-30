"""Supplement released templates with client outputs, independently of the mutable draft."""
import copy
import json
import os

from . import compiler as cc, store as s, apple


def portable(c, entry, engine, router=False):
    cfg = cc.load(s.read_blob(c, entry["config"]))
    cfg = {k: v for k, v in cfg.items() if k in ("proxies", "proxy-groups", "rules", "rule-providers", "proxy-providers", "mode", "log-level")}
    if not router:
        cfg["allow-lan"] = False
    if engine == "mihomo":
        from .dialects import normalize
        if "proxies" in cfg:
            cfg["proxies"] = [normalize(n, engine) for n in cfg["proxies"]]
        for n in cfg.get("proxies", []):
            for key in ("benchmark-url", "benchmark-timeout", "benchmark-disabled"):
                n.pop(key, None)
        for g in cfg.get("proxy-groups", []):
            if g["type"] in ("fallback", "url-test", "load-balance"):
                g.setdefault("url", "https://www.gstatic.com/generate_204")
        from .corecheck import verify
        verify(c, cfg, cc.dump(cfg))
    return {**entry, "yaml_revision": 2, "config": s.put_blob(c, cc.dump(cfg).encode())}


def apple_output(c, cfg, engine, platform, extra=(), mapping=None):
    """Render an Apple profile with the same client-capability filter as every other target.

    A node this client cannot express is excluded instead of aborting the whole output, so a
    rotated credential still reaches the device. Readiness reports when no proxy remains.
    """
    scoped,incompatible,empty=_apple_projection(cfg,engine,mapping)
    result=apple.build(c,scoped,engine,extra,platform)
    return {**result,"incompatible":incompatible,"empty":empty}


def _apple_projection(cfg,engine,mapping):
    from . import native_scope
    from .node_health import project
    scoped = native_scope.apply(copy.deepcopy(cfg), mapping or {})
    present = {n["name"] for n in scoped.get("proxies", [])}
    unavailable = {row["name"] for row in native_scope.issues(scoped, engine)["unavailable"]}
    unavailable |= {x for x, y in (mapping or {}).items() if x in present and y not in present}
    empty = project(scoped, unavailable)
    return scoped,len(unavailable),empty


def published_entry(c,entry):
    """Read routing facts from immutable content when an older manifest lacks them."""
    if not entry or entry.get("error"):return entry
    if entry.get("format")=="conf":
        if entry.get("native_routing_version")!=1:
            return {**entry,**apple.routing_facts(s.read_blob(c,entry["config"]).decode())}
    elif "proxy_exceptions" not in entry:
        from .intent import describe_egress,proxy_exceptions
        cfg=cc.load(s.read_blob(c,entry["config"]))
        return {**entry,"egress":describe_egress(cfg),"proxy_exceptions":proxy_exceptions(cfg)}
    return entry


def base_config(c, release, tid, net):
    row = c.execute("SELECT body FROM catalogs WHERE release=?", (release,)).fetchone()
    if not row:
        return None
    entry = json.loads(s.unseal(row[0]))["targets"].get(tid, {}).get(net)
    if not entry or not entry.get("config"):
        return None
    return cc.load(s.read_blob(c, entry["config"]))


def retain_conf(c, previous, old_entry, new_cfg, engine, extra=(), base_tid="", net="default",
                removed=None, *, platform=None, mapping=None):
    """Keep the old bytes only if the new ordered rules have the same routing behavior."""
    if old_entry.get("format")!="conf" or old_entry.get("error") or not old_entry.get("config"):
        return None
    content_release=old_entry.get("retained_from",previous)
    try:
        old=s.read_blob(c,old_entry["config"]).decode()
        for blob in old_entry.get("resources",[]):s.read_blob(c,blob)
        prior_rules,_,proxies=apple.conf_parts(old)
        retired={v for mark in (removed or {}).get(base_tid,[]) if content_release<=mark["through"] for v in mark["names"]}
        if not prior_rules or retired.intersection(proxies):return None

        cfg,_,_=_apple_projection(new_cfg,engine,mapping)
        groups={g["name"]:g for g in cfg.get("proxy-groups",[])}
        from functools import lru_cache
        @lru_cache(None)
        def destination(name):
            # A selector with distinct exits is equivalent only to that very selector.
            group=groups.get(name)
            if group and group.get("type")=="select" and group.get("proxies") and not group.get("use") and not any(
                    group.get(k) for k in ("include-all","include-all-proxies","include-all-providers")):
                members={destination(n) for n in group["proxies"]}
                if len(members)==1:return next(iter(members))
            return name

        # Dropping an untranslatable condition is safe only if *every* possible later
        # first match chooses the same destination. Native overrides precede these rules.
        kept=[];suffix=set()
        for line in reversed(cfg["rules"]):
            if (platform=="ios" or engine=="shadowrocket") and line.startswith("PROCESS-NAME,"):continue
            dest=destination(cc.rule_target(line))
            try:apple.rule(line,engine)
            except ValueError:
                from .rule_match import MODIFIERS, fields
                if fields(line)[-1].lower() in MODIFIERS or suffix!={dest}:return None
            else:kept.append(line)
            suffix.add(dest)
        cfg["rules"]=kept[::-1]
        proof=apple.build(c,cfg,engine,extra,platform)
        if proof["config"]!=old_entry["config"]:
            # A pinned ruleset may have changed. Its old snapshot is harmless only
            # when the two files have identical settings and one uniform destination.
            new=s.read_blob(c,proof["config"]).decode()
            divider="\n[Rule]\n"
            if divider not in old or old.partition(divider)[0]!=new.partition(divider)[0]:return None
            targets={destination(cc.rule_target(line)) for line in prior_rules+apple.conf_parts(new)[0]}
            if len(targets)!=1:return None
    except (KeyError,TypeError,ValueError):
        return None
    return {**published_entry(c,old_entry),"retained_from":content_release,
            "note":"沿用发布 #"+str(content_release)+" 的配置；已核对规则去向等价"}


def prepare(c, rid, cat, removed=None, required=None):
    profiles = copy.deepcopy(cat["profiles"])
    targets = {}
    cache = {}
    prior = c.execute("SELECT a.release FROM client_catalogs a JOIN live l ON l.release=a.release").fetchone()
    previous_release = prior[0] if prior else None
    previous = {}
    if previous_release is not None:
        row = c.execute("SELECT body FROM client_catalogs WHERE release=?", (previous_release,)).fetchone()
        previous = json.loads(s.unseal(row[0])) if row else {}

    def old_entry_for(pid, eng, net):
        prof = previous.get("deliveryProfiles", {}).get(pid, {})
        old_tid = prof.get("adapters", {}).get(eng)
        return previous.get("targets", {}).get(old_tid, {}).get(net, {})

    def retain(pid, eng, net, base_tid, new_cfg, extra):
        if previous_release is None:
            return None
        return retain_conf(c, previous_release, old_entry_for(pid, eng, net), new_cfg, eng, extra,
                           base_tid, net, removed, platform=profiles[pid]["platform"],
                           mapping=profiles[pid].get("node_adapters",{}).get(eng,{}))

    from .dialects import normalize
    from .corecheck import verify
    # Older releases may contain mixed source dialects even within one template.
    for p in profiles.values():
        for engine, tid in p["adapters"].items():
            if tid in targets:
                continue
            targets[tid] = {}
            for net, entry in cat["targets"][tid].items():
                k = (entry["config"], engine, "base")
                if k not in cache:
                    cfg = cc.load(s.read_blob(c, entry["config"]))
                    if cfg.get("proxy-providers"):
                        raise ValueError("请将节点来源展开为已校验的节点后发布")
                    if "proxies" in cfg:
                        cfg["proxies"] = [normalize(n, engine) for n in cfg["proxies"]]
                    text = cc.dump(cfg)
                    if engine == "mihomo":
                        verify(c, cfg, text)
                    cache[k] = s.put_blob(c, text.encode())
                targets[tid][net] = {**entry, "engine":engine, "yaml_revision":2, "config":cache[k]}
    for pid, p in list(profiles.items()):
        if p["platform"] not in ("macos", "ios", "tvos"):
            continue
        tid = p["adapters"].get("stash") or p["adapters"].get("mihomo")
        if not tid:
            continue
        engines = []
        if p["platform"] in ("ios", "tvos") and "mihomo" not in p["adapters"]:
            engines += ["mihomo"]
        if p["platform"] in ("ios", "macos"):
            engines += ["surge", "surge5"]
        if p["platform"] == "ios":
            engines += ["shadowrocket"]
        for eng in engines:
            aid = "client:" + pid + ":" + eng
            p["adapters"][eng] = aid
            targets[aid] = {}
            # A format that no device uses and that is not the platform default is optional:
            # its failure is reported per target instead of blocking every other client.
            needed = required is None or (pid, eng) in required
            for net, ent in targets[tid].items():
                extra = tuple(p.get("native_rules", {}).get(eng, []))
                mapping = p.get("node_adapters", {}).get(eng, {})
                k = (ent["config"], eng, extra, pid, tuple(sorted(mapping.items())), tuple(ent.get("rule_ids",[])),
                     ent.get("qualified"), ent.get("excluded"), ent.get("empty"))
                if k not in cache:
                    try:
                        if eng == "mihomo":
                            cache[k] = portable(c, ent, eng)
                            cache[k].update(rule_ids=list(ent.get("rule_ids", [])), egress=ent.get("egress"),
                                            target=tid, network=net, optional=not needed)
                        else:
                            cfg = cc.load(s.read_blob(c, ent["config"]))
                            result = apple_output(c, cfg, eng, p["platform"], extra, mapping)
                            mobile = p["platform"] == "ios" or eng == "shadowrocket"
                            ids = [rid_ for rid_, line in zip(ent.get("rule_ids", []), cfg.get("rules", []))
                                   if not (mobile and line.startswith("PROCESS-NAME,"))]
                            result.update(rule_ids=list(extra) + ids,
                                          target=tid, network=net, optional=not needed)
                            if ent.get("qualified"):
                                result.update(qualified=True, excluded=ent.get("excluded", 0) + result["incompatible"],
                                              empty=ent.get("empty", 0) + result["empty"])
                            cache[k] = result
                    except (ValueError, KeyError, TypeError) as e:
                        kept = retain(pid, eng, net, tid, cc.load(s.read_blob(c, ent["config"])), extra) \
                            if isinstance(e, (ValueError, apple.UnrepresentableNode)) else None
                        if kept:
                            targets[aid][net] = {**kept, "target":tid, "network":net, "optional":not needed}
                            continue
                        else:
                            reason = str(e) if isinstance(e, ValueError) else "模板字段不完整"
                            if needed:
                                raise ValueError(f"{p['name']} / {eng} / {net}：{reason}") from None
                            targets[aid][net] = {"error": f"{p['name']} / {eng} / {net}：{reason}", "optional": True,
                                        "format": "conf", "config": "", "resources": [], "nodes": 0,
                                        "rule_ids": [], "target": tid, "network": net}
                            continue
                targets[aid][net] = {**cache[k],"target":tid,"network":net}
    win = profiles.get("platform-windows")
    if win and "mihomo" in win["adapters"]:
        for platform, label in (("linux", "Linux"), ("openwrt", "OpenWrt")):
            pid = "platform-" + platform
            aid = "client:" + platform + ":mihomo"
            if pid in profiles:
                continue
            profiles[pid] = {"platform": platform, "name": label, "adapters": {"mihomo": aid}, "policy": win["policy"]}
            targets[aid] = {}
            for net, ent in targets[win["adapters"]["mihomo"]].items():
                k = (ent["config"], platform)
                if k not in cache:
                    cache[k] = portable(c, ent, "mihomo", router=platform == "openwrt")["config"]
                targets[aid][net] = {**ent, "config":cache[k], "network":net}
    c.execute("INSERT OR REPLACE INTO client_catalogs VALUES(?,?)",
              (rid, s.seal(s.encode({"deliveryProfiles": profiles, "targets": targets}))))


def upgrade(c):
    for row in c.execute("SELECT release,body FROM catalogs WHERE release NOT IN (SELECT release FROM client_catalogs)").fetchall():
        prepare(c, row[0], json.loads(s.unseal(row[1])))


def protect_existing_outputs(c, previous, current):
    """A successful address must never become a permanent error without an explicit decision.

    Every output that was deliverable in the previous release is protected, including formats
    that carried no node yet. A target may only stay available by being retained (noted with its
    content version) or by being rebuilt; it may not silently turn into an error.
    """

    def catalog(rid):
        row = c.execute("SELECT body FROM client_catalogs WHERE release=?", (rid,)).fetchone()
        return json.loads(s.unseal(row[0])) if row else {}

    before, after = catalog(previous), catalog(current)
    for pid, p in before.get("deliveryProfiles", {}).items():
        for engine, tid in p["adapters"].items():
            next_tid = after.get("deliveryProfiles", {}).get(pid, {}).get("adapters", {}).get(engine)
            outputs = after.get("targets", {}).get(next_tid, {})
            for net, old in before.get("targets", {}).get(tid, {}).items():
                new = outputs.get(net)
                if not old.get("error") and (new is None or new.get("error")):
                    raise ValueError(f"{p['name']} / {engine} / {net}：已使用的配置不再可用，保留原发布")
