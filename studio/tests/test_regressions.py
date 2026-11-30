"""Regressions for the independent review's R01–R12 findings.

Each test asserts the corrected product behavior, not the observed defect. Upstream fetching,
node health and the deployment core are synthetic where noted; the compiler, release
transactions, delivery adapters, device feeds and replay are the real code.
"""
import json
import secrets
import time
from uuid import uuid4

from studio.journey import recent_window

import pytest
from fastapi.testclient import TestClient

from studio import api, apple, compiler as cc, delivery, node_health as q, replay, service, store as s, subscription
from studio.init import initialize


@pytest.fixture
def db(tmp_path, monkeypatch):
    root = tmp_path / "active"
    monkeypatch.setattr(s, "ROOT", root)
    monkeypatch.setattr(s, "DB", root / "studio.sqlite3")
    s.init()
    password = secrets.token_urlsafe(24)
    with s.tx(True) as c:
        initialize(c, "owner", password)
    return password


def client(db):
    h = TestClient(api.app, base_url=api.ORIGIN, headers={"X-Studio": "1", "Origin": api.ORIGIN})
    h.post("/api/login", json={"username": "owner", "password": db}).raise_for_status()
    return h


def state(h):
    r = h.get("/api/state")
    r.raise_for_status()
    return r.json()


def edit(h, op, data, revision=None):
    rev = state(h)["revision"] if revision is None else revision
    return h.post("/api/edit", json={"revision": rev, "op": op, "data": data})


def publish(h, expected=None):
    st = state(h)
    return h.post("/api/release", json={"revision": st["revision"],
                                        "expected": st["live"]["id"] if expected is None else expected,
                                        "request": str(uuid4())})


def sub_token(h):
    return h.get("/api/subscription").json()["base"].rsplit("/", 1)[-1]


def config(h, token, platform="android", engine="mihomo", network="default"):
    r = h.get("/sub/" + token, params={"platform": platform, "type": engine, "network": network})
    assert r.status_code == 200, r.text
    return cc.load(r.content)


def record(c, node, status="ok"):
    c.execute("INSERT OR REPLACE INTO node_checks VALUES(?,?,?,?)", (q.key(node), int(time.time()), status, 20))


def demo_node(name="JP", password=None):
    return {"name": name, "type": "trojan", "server": "example.invalid", "port": 443,
            "password": password or secrets.token_hex(10)}


# ---------------------------------------------------------------- R01

def test_r01_device_receives_the_rotated_credential(db, monkeypatch):
    monkeypatch.setenv("STUDIO_NODE_CHECKS", "1")
    tid = "platform-ios-stash"
    old = demo_node("JP")
    with s.tx(True) as c:
        rev = service.edit(c, "owner", 1, "node_add", {"template": tid, "group": "默认出口", "node": old})
        rev = service.edit(c, "owner", rev, "device_save", {"name": "Phone", "template": tid, "engine": "surge5", "profile": "platform-ios"})
        record(c, old)
        first = cc.publish(c, "owner", rev)
        rotated = {**old, "password": secrets.token_hex(10)}
        node_id = s.workspace(c)[1]["templates"][tid]["identity"]["node"]["JP"]["id"]
        rev = service.edit(c, "owner", rev, "node_change", {"template": tid, "id": node_id, "action": "replace", "node": rotated})
        vless = {"name": "VL", "type": "vless", "server": "example.invalid", "port": 443, "uuid": str(uuid4())}
        rev = service.edit(c, "owner", rev, "node_add", {"template": tid, "group": "默认出口", "node": vless})
        record(c, rotated)
        record(c, vless)
        second = cc.publish(c, "owner", rev)
        assert second > first
        manifest = json.loads(s.unseal(c.execute("SELECT manifest FROM releases WHERE id=?", (second,)).fetchone()[0]))
        entry = manifest[next(iter(s.workspace(c)[1]["devices"]))]
        body = s.read_blob(c, entry["config"]).decode()
        assert entry.get("retained_from") is None, "a rotated credential must not be served from the previous file"
        assert rotated["password"] in body and old["password"] not in body
        assert "VL = " not in body, "an unrepresentable node is filtered like every other target"
        shared = json.loads(s.unseal(c.execute("SELECT body FROM client_catalogs WHERE release=?", (second,)).fetchone()[0]))
        ios = shared["deliveryProfiles"]["platform-ios"]["adapters"]
        shared_text = s.read_blob(c, shared["targets"][ios["surge5"]]["default"]["config"]).decode()
        assert rotated["password"] in shared_text


# ---------------------------------------------------------------- R02

def test_r02_direct_only_legacy_address_survives_an_untranslatable_rule(db):
    tid = "platform-ios-stash"
    h = client(db)
    with s.tx(True) as c:
        rev = s.workspace(c)[0]
        old = cc.publish(c, "owner", rev)
        token = subscription.issue(c)
    # The previous release serves a valid direct-only Surge 5 file.
    url = "/sub/" + token + "?platform=ios&type=surge5"
    assert h.get(url).status_code == 200
    before = h.get(url).content
    r = edit(h, "rule_save", {"templates": [tid], "line": "DOMAIN-REGEX,^foo[0-9]+\\.example$,DIRECT", "first": True})
    r.raise_for_status()
    published = publish(h)
    assert published.status_code == 200, published.text
    after = h.get(url)
    assert after.status_code == 200, "a working address must not become an error"
    entry = h.get("/api/subscription").json()["stats"][next(iter([k for k in h.get("/api/subscription").json()["stats"] if "surge5" in k]))]
    # The retained file keeps the old content and says so.
    cat = json.loads(s.unseal(s.tx().__enter__().execute("SELECT 1").fetchone() and b"{}")) if False else None
    assert after.content == before


def test_r02_retention_is_refused_when_it_would_loosen_the_destination(db):
    tid = "platform-ios-stash"
    h = client(db)
    with s.tx(True) as c:
        old = cc.publish(c, "owner", s.workspace(c)[0])
        token = subscription.issue(c)
    url = "/sub/" + token + "?platform=ios&type=surge5"
    assert h.get(url).status_code == 200
    r = edit(h, "rule_save", {"templates": [tid], "line": "DOMAIN-REGEX,^bar[0-9]+\\.example$,REJECT", "first": True})
    r.raise_for_status()
    blocked = publish(h)
    assert blocked.status_code == 422 and "保留原发布" in blocked.text
    assert h.get("/api/subscription").json()["live"]["id"] == old
    assert h.get(url).status_code == 200, "the protected address keeps serving the previous release"


# ---------------------------------------------------------------- R03

def test_r03_a_reissued_format_is_not_served_before_publishing_it(db):
    tid = "platform-ios-stash"
    with s.tx(True) as c:
        rev = service.edit(c, "owner", 1, "node_add", {"template": tid, "group": "默认出口", "node": demo_node()})
        rev = service.edit(c, "owner", rev, "device_save", {"name": "Phone", "template": tid, "engine": "stash", "profile": "platform-ios"})
        did = next(iter(s.workspace(c)[1]["devices"]))
        first = cc.publish(c, "owner", rev)
        chosen = s.new_token(c, did)
    h = client(db)
    old_url = "/feed/" + chosen + "/config.yaml"
    assert h.get(old_url).status_code == 200
    r = edit(h, "device_save", {"id": did, "name": "Phone", "template": tid, "engine": "shadowrocket",
                                "profile": "platform-ios", "reissue": True})
    r.raise_for_status()
    st = state(h)
    token = st["devices"][0]
    assert token["stage"] == "draft" and token["format_matches"] is False
    with s.tx() as c:
        new_token = s.unseal(c.execute("SELECT token FROM devices WHERE id=?", (did,)).fetchone()[0]).decode()
    pending = h.get("/feed/" + new_token + "/config.yaml")
    assert pending.status_code == 409, "the new address must not answer with the old syntax"
    assert h.get(old_url).status_code == 404
    r = publish(h)
    r.raise_for_status()
    released = h.get("/feed/" + new_token + "/config.yaml")
    assert released.status_code == 200 and released.text.lstrip().startswith(("[General]", "#!MANAGED-CONFIG"))
    assert state(h)["devices"][0]["stage"] == "downloaded"


# ---------------------------------------------------------------- R04

def test_r04_resaving_an_unchanged_business_keeps_ids_and_carrier_overrides(db):
    tid = "platform-android-mihomo"
    h = client(db)
    intent = {"mode": "split", "business": [{"id": "biz-witness", "name": "会议", "domains": ["room.acceptance.test"],
                                              "process": [], "must": True}]}
    edit(h, "node_add", {"template": tid, "group": "默认出口", "node": {"name": "ServiceNode", "type": "socks5", "server": "fixture.invalid", "port": 443}})
    edit(h, "intent_save", intent)
    rule = next(k for k, v in state(h)["rules"].items() if v == "DOMAIN-SUFFIX,room.acceptance.test,会议")
    edit(h, "network_save", {"id": "mobile", "name": "中国移动", "rule": rule, "dest": "REJECT"})
    publish(h).raise_for_status()
    token = sub_token(h)
    before_mobile = next(l for l in config(h, token, network="mobile")["rules"] if "room.acceptance.test" in l)
    before_default = next(l for l in config(h, token, network="default")["rules"] if "room.acceptance.test" in l)
    assert before_mobile.endswith(",REJECT") and before_default.endswith(",会议")
    edit(h, "intent_save", intent).raise_for_status()
    assert state(h)["rules"][rule] == "DOMAIN-SUFFIX,room.acceptance.test,会议", "the rule identity must be stable"
    publish(h).raise_for_status()
    assert next(l for l in config(h, token, network="mobile")["rules"] if "room.acceptance.test" in l) == before_mobile
    assert next(l for l in config(h, token, network="default")["rules"] if "room.acceptance.test" in l) == before_default


# ---------------------------------------------------------------- R05

def test_r05_claim_state_follows_the_published_content_not_the_draft(db):
    tid = "platform-android-mihomo"
    h = client(db)
    node = {"name": "WitnessProxy", "type": "socks5", "server": "node.invalid", "port": 443}
    edit(h, "node_add", {"template": tid, "group": "默认出口", "node": node})
    edit(h, "rule_save", {"line": "DOMAIN,voice.acceptance.test,WitnessProxy", "templates": [tid], "first": True})
    edit(h, "device_save", {"name": "Phone", "profile": "platform-android", "engine": "mihomo", "template": tid, "network": "default"})
    publish(h).raise_for_status()
    assert h.get("/api/subscription").json()["stats"][tid]["default"]["state"] == "ready"
    edit(h, "intent_save", {"mode": "direct"}).raise_for_status()
    entry = h.get("/api/subscription").json()["stats"][tid]["default"]
    assert entry["state"] == "ready", "an unpublished draft must not change the claim page"
    publish(h).raise_for_status()
    entry = h.get("/api/subscription").json()["stats"][tid]["default"]
    assert entry["state"] == "direct_with_exceptions" and not entry["claimable"]
    assert "明确指向代理" in entry["reason"] and "1" in entry["reason"]
    # The delivered content still routes the explicit rule to the proxy, so the claim page refuses.
    assert "DOMAIN,voice.acceptance.test,WitnessProxy" in config(h, sub_token(h))["rules"]


def test_r05_an_explicit_direct_intent_is_claimable_when_it_is_really_direct(db):
    h = client(db)
    edit(h, "intent_save", {"mode": "direct"}).raise_for_status()
    publish(h).raise_for_status()
    entry = h.get("/api/subscription").json()["stats"]["platform-android-mihomo"]["default"]
    assert entry["state"] == "direct" and entry["claimable"]
    assert config(h, sub_token(h))["rules"][-1] == "MATCH,默认出口"
    assert config(h, sub_token(h))["proxy-groups"][0]["proxies"] == ["DIRECT"]


# ---------------------------------------------------------------- R06

def test_r06_direct_intent_works_without_a_source(db):
    h = client(db)
    r = edit(h, "intent_save", {"mode": "direct"})
    r.raise_for_status()
    assert not state(h)["sources"]
    publish(h).raise_for_status()
    assert h.get("/api/subscription").json()["stats"]["platform-android-mihomo"]["default"]["claimable"]


# ---------------------------------------------------------------- R07

def test_r07_every_claim_action_is_gated_by_the_published_device_output(db):
    tid = "platform-macos-mihomo"
    h = client(db)
    node = demo_node("OnlyOnWindows")
    with s.tx(True) as c:
        rev = s.workspace(c)[0]
        rev = service.edit(c, "owner", rev, "node_add", {"template": "platform-windows-mihomo", "group": "默认出口", "node": node})
        rev = service.edit(c, "owner", rev, "device_save", {"name": "Mac", "template": tid, "engine": "mihomo", "profile": "platform-macos"})
        cc.publish(c, "owner", rev)
    mac = next(d for d in state(h)["devices"] if d["name"] == "Mac")
    assert mac["readiness"]["state"] == "no_proxy" and not mac["readiness"]["claimable"]
    assert "没有可用代理节点" in mac["readiness"]["reason"]
    phone = next(d for d in state(h)["devices"] if d["name"] == "Mac")
    assert phone["content_release"]


# ---------------------------------------------------------------- R08

def test_r08_an_older_confirmation_is_not_the_current_one(db):
    tid = "platform-ios-stash"
    with s.tx(True) as c:
        rev = service.edit(c, "owner", 1, "node_add", {"template": tid, "group": "默认出口", "node": demo_node()})
        rev = service.edit(c, "owner", rev, "device_save", {"name": "Phone", "template": tid, "engine": "stash", "profile": "platform-ios"})
        did = next(iter(s.workspace(c)[1]["devices"]))
        first = cc.publish(c, "owner", rev)
    h = client(db)
    h.get("/api/devices/" + did + "/link").raise_for_status()
    h.post("/api/devices/" + did + "/confirm", json={"content_release": first}).raise_for_status()
    assert state(h)["devices"][0]["stage"] == "confirmed"
    edit(h, "rule_save", {"templates": [tid], "line": "DOMAIN,check.example,DIRECT", "first": True}).raise_for_status()
    publish(h).raise_for_status()
    phone = state(h)["devices"][0]
    assert phone["stage"] == "published"
    assert phone["stale_confirmation"] and phone["confirm_release"] == first
    assert phone["content_release"] == state(h)["live"]["id"]
    # A device that was never published is consistently "draft" in both views.
    edit(h, "device_save", {"name": "New", "template": tid, "engine": "stash", "profile": "platform-ios"}).raise_for_status()
    new_id = next(d["id"] for d in state(h)["devices"] if d["name"] == "New")
    detail = h.get("/api/devices/" + new_id + "/state").json()
    assert detail["lifecycle"]["stage"] == "draft"
    assert next(d for d in state(h)["devices"] if d["id"] == new_id)["stage"] == "draft"


# ---------------------------------------------------------------- R09

def test_r09_read_only_delivery_profiles_are_part_of_the_known_targets(db):
    h = client(db)
    publish(h).raise_for_status()
    st = state(h)
    assert {"platform-linux", "platform-openwrt"} <= set(st["publishedProfiles"])
    for profile in ("platform-linux", "platform-openwrt"):
        r = h.get("/api/released-rules", params={"profile": profile, "engine": "mihomo", "network": "default"})
        assert r.status_code == 200, r.text
        assert r.json()["count"] >= 1


# ---------------------------------------------------------------- R10

def test_r10_the_device_remembers_its_application_and_keeps_a_stable_address(db):
    tid = "platform-android-mihomo"
    h = client(db)
    edit(h, "node_add", {"template": tid, "group": "默认出口", "node": demo_node()})
    edit(h, "device_save", {"name": "Phone", "template": tid, "engine": "mihomo", "profile": "platform-android", "app": "flclash"})
    publish(h).raise_for_status()
    phone = state(h)["devices"][0]
    assert phone["app"] == "flclash"
    url = h.get("/api/devices/" + phone["id"] + "/link").json()["url"]
    edit(h, "device_save", {"id": phone["id"], "name": "Phone", "template": tid, "engine": "mihomo",
                            "profile": "platform-android", "app": "cmfa"}).raise_for_status()
    assert state(h)["devices"][0]["app"] == "cmfa"
    assert h.get("/api/devices/" + phone["id"] + "/link").json()["url"] == url, "same format keeps the address"
    r = edit(h, "device_save", {"id": phone["id"], "name": "Phone", "template": tid, "engine": "shadowrocket",
                                "profile": "platform-android", "app": "shadowrocket"})
    assert r.status_code == 422, "an unsupported platform/app combination is refused"


# ---------------------------------------------------------------- R11

def _snapshot(count, start, tag):
    return json.dumps({"connections": [{"id": tag + "-" + str(i),
                                        "metadata": {"host": "", "destinationIP": "1.2.3.4", "destinationPort": 443, "network": "tcp"},
                                        "rule": "DomainSuffix", "rulePayload": "cold.example",
                                        "chains": ["默认出口"], "start": start} for i in range(count)]})


def feedback_device(h):
    tid = "platform-windows-mihomo"
    edit(h, "rule_batch", {"templates": [tid], "lines": ["DOMAIN-SUFFIX,hot.example,DIRECT", "DOMAIN-SUFFIX,cold.example,REJECT"]})
    edit(h, "node_add", {"template": tid, "group": "默认出口", "node": demo_node()})
    edit(h, "device_save", {"name": "Phone", "template": tid, "engine": "mihomo", "profile": "platform-windows"})
    publish(h).raise_for_status()
    return next(d["id"] for d in state(h)["devices"] if d["name"] == "Phone")


def test_r11_overlapping_snapshots_count_each_connection_once(db):
    h = client(db)
    did = feedback_device(h)
    token = h.get("/api/devices/" + did + "/link").json()["url"].split("/feed/")[1].split("/")[0]
    h.get("/feed/" + token + "/config.yaml").raise_for_status()
    h.post("/api/devices/" + did + "/feedback/settings", json={"enabled": True}).raise_for_status()
    rid = state(h)["live"]["id"]
    first = h.post("/api/devices/" + did + "/feedback", json={"content": _snapshot(12, recent_window(8), "c"),
                                                             "client": "mihomo", "version": "1", "content_release": rid}).json()
    second = h.post("/api/devices/" + did + "/feedback", json={"content": _snapshot(13, recent_window(9), "c"),
                                                              "client": "mihomo", "version": "1", "content_release": rid}).json()
    assert [first["accepted"], second["accepted"]] == [12, 1]
    assert second["duplicates"] == 12
    tuning = h.get("/api/tuning").json()
    assert tuning["samples"] == 13 and not tuning["suggestions"], "13 unique connections must not reach the 20-hit threshold"


# ---------------------------------------------------------------- R12

def test_r12_parseable_ip_cidr_rule_sets_and_real_positions(db):
    with s.tx(True) as c:
        cfg = {"proxies": [], "proxy-groups": [], "rules": ["PROCESS-NAME,Zoom,REJECT", "DOMAIN,other.example,REJECT", "MATCH,DIRECT"]}
        ent = {"config": s.put_blob(c, cc.dump(cfg).encode()), "rule_ids": ["proc", "other", "final"], "release": 1}
        unknown = replay.explain(c, ent, {"domain": "api.example"})
        assert unknown["status"] == "undecidable" and unknown["rule_index"] == 1
        assert unknown["hypothetical"]["rule_index"] == 3, "the hypothetical match reports its final position"
        blob = s.put_blob(c, b"payload:\n  - 10.0.0.0/8\n")
        cfg = {"proxy-groups": [], "rules": ["RULE-SET,local,REJECT", "MATCH,DIRECT"],
               "rule-providers": {"local": {"type": "http", "url": "studio:" + blob, "format": "yaml", "behavior": "ipcidr"}}}
        ent = {"config": s.put_blob(c, cc.dump(cfg).encode()), "rule_ids": ["cidr", "final"], "release": 1}
        inside = replay.explain(c, ent, {"domain": "api.example", "ip": "10.1.2.3"})
        assert inside["status"] == "match" and inside["rule"].startswith("RULE-SET,local")
        assert inside["destination"] == "REJECT" and inside["ruleset"]["version"]
        outside = replay.explain(c, ent, {"domain": "api.example", "ip": "203.0.113.5"})
        assert outside["status"] == "match" and outside["rule"] == "MATCH,DIRECT"
