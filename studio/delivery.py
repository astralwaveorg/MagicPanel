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
    rotated credential still reaches the device. Losing every node is still an error.
    """
    from . import native_scope
    from .node_health import project
    scoped = native_scope.apply(copy.deepcopy(cfg), mapping or {})
    present = {n["name"] for n in scoped.get("proxies", [])}
    unavailable = {row["name"] for row in native_scope.issues(scoped, engine)["unavailable"]}
    unavailable |= {x for x, y in (mapping or {}).items() if x in present and y not in present}
    empty = project(scoped, unavailable)
    # An empty proxy list is a legitimate direct/fail-closed result: readiness reports
    # no_proxy/direct_only so the claim page never presents it as a proxy exit.
    result = apple.build(c, scoped, engine, extra, platform)
    result.update(incompatible=len(unavailable), empty=empty)
    return result


def base_config(c, release, tid, net):
    row = c.execute("SELECT body FROM catalogs WHERE release=?", (release,)).fetchone()
    if not row:
        return None
    entry = json.loads(s.unseal(row[0]))["targets"].get(tid, {}).get(net)
    if not entry or not entry.get("config"):
        return None
    return cc.load(s.read_blob(c, entry["config"]))


def retain_conf(c, previous, old_entry, new_cfg, engine, extra=(), base_tid="", net="default", removed=None):
    """Reuse a previous native output only when doing so cannot revive stale state.

    The file must keep working (every blob readable), carry no revoked node, use the current
    credential for every node it lists, keep the same fallback, and omit no new rule that would
    send traffic somewhere other than that fallback. Anything else must block or fail instead.
    """
    if old_entry.get("format") != "conf" or old_entry.get("error") or not old_entry.get("config"):
        return None
    for blob in [old_entry["config"], *old_entry.get("resources", [])]:
        try:
            s.read_blob(c, blob)
        except ValueError:
            return None
    text = s.read_blob(c, old_entry["config"]).decode()
    rules, _, proxies = apple.conf_parts(text)
    if not rules:
        return None
    content_release = old_entry.get("retained_from", previous)
    retired = {v for mark in (removed or {}).get(base_tid, []) if content_release <= mark["through"] for v in mark["names"]}
    if retired.intersection(proxies):
        return None
    from .node_health import key
    old_base = base_config(c, previous, base_tid, net) if base_tid else None
    old_nodes = {n["name"]: n for n in (old_base or {}).get("proxies", [])}
    new_nodes = {n["name"]: n for n in new_cfg.get("proxies", [])}
    for name in proxies:
        if name not in old_nodes or name not in new_nodes:
            return None
        if key(old_nodes[name]) != key(new_nodes[name]):
            return None
    new_fallback = cc.rule_target(new_cfg["rules"][-1])
    if cc.rule_target(rules[-1]) != new_fallback:
        return None
    rendered = set(rules)
    groups = {g["name"]: g for g in new_cfg.get("proxy-groups", []) or []}
    nodes = {n["name"] for n in new_cfg.get("proxies", []) or []}

    def rank(name, path=frozenset()):
        """3 = refuse, 2 = proxy, 1 = direct; a dropped rule may not loosen this."""
        if name == "REJECT":
            return 3
        if name == "DIRECT" or not name:
            return 1
        if name in nodes:
            return 2
        group = groups.get(name)
        if not group or name in path:
            return 1
        return max([rank(member, path | {name}) for member in group.get("proxies") or []] or [1])

    fallback_rank = rank(new_fallback)
    for line in list(extra) + list(new_cfg["rules"]):
        if line.startswith(("MATCH,", "FINAL,")):
            continue
        dest = cc.rule_target(line)
        if dest == new_fallback:
            continue
        try:
            row = apple.rule(line, engine)
        except (ValueError, KeyError, TypeError):
            # The client cannot express this rule. Dropping it must not loosen the destination.
            if rank(dest) > fallback_rank:
                return None
            continue
        if row not in rendered:
            if rank(dest) > fallback_rank:
                return None
    return {**old_entry, "retained_from": content_release,
            "note": "沿用发布 #" + str(content_release) + " 的配置；新规则或参数无法等价表达"}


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
    retired_cache = {}

    def old_entry_for(pid, eng, net):
        prof = previous.get("deliveryProfiles", {}).get(pid, {})
        old_tid = prof.get("adapters", {}).get(eng)
        return previous.get("targets", {}).get(old_tid, {}).get(net, {})

    def retain(pid, eng, net, base_tid, new_cfg, extra):
        if previous_release is None:
            return None
        kept = retain_conf(c, previous_release, old_entry_for(pid, eng, net), new_cfg, eng, extra,
                           base_tid, net, removed)
        if kept:
            retired_cache[(pid, eng, net)] = True
        return kept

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
                    cache[k] = {**entry, "engine": engine, "yaml_revision": 2, "config": s.put_blob(c, text.encode())}
                targets[tid][net] = cache[k]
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
                k = (ent["config"], eng, extra, p["platform"], tuple(sorted(mapping.items())))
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
                            result.update(rule_ids=list(extra) + ids, egress=ent.get("egress"),
                                          target=tid, network=net, optional=not needed)
                            if ent.get("qualified"):
                                result.update(qualified=True, excluded=ent.get("excluded", 0) + result["incompatible"],
                                              empty=ent.get("empty", 0) + result["empty"])
                            cache[k] = result
                    except (ValueError, KeyError, TypeError) as e:
                        kept = retain(pid, eng, net, tid, cc.load(s.read_blob(c, ent["config"])), extra) \
                            if isinstance(e, (ValueError, apple.UnrepresentableNode)) else None
                        if kept:
                            cache[k] = {**kept, "optional": not needed}
                        else:
                            reason = str(e) if isinstance(e, ValueError) else "模板字段不完整"
                            if needed:
                                raise ValueError(f"{p['name']} / {eng} / {net}：{reason}") from None
                            cache[k] = {"error": f"{p['name']} / {eng} / {net}：{reason}", "optional": True,
                                        "format": "conf", "config": "", "resources": [], "nodes": 0,
                                        "rule_ids": [], "target": tid, "network": net}
                targets[aid][net] = cache[k]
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
                    cache[k] = portable(c, ent, "mihomo", router=platform == "openwrt")
                targets[aid][net] = cache[k]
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
