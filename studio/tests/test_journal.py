"""Retention is for the visible journal; a historical publication still owns its files."""
import sqlite3

import pytest

from fastapi.testclient import TestClient
from studio import api, journal, store as s
from studio.tests.test_production_contract import db


def test_upgrade_from_long_history_and_restart_after_clear():
    c=sqlite3.connect(":memory:");c.row_factory=sqlite3.Row;c.executescript(s.DDL)
    for n in range(1,121):
        c.execute("INSERT INTO releases VALUES(?,1,0,'old',X'01')",(n,))
        s.event(c,"actor",str(n))
    c.execute("INSERT INTO live VALUES(1,2)")
    journal.initialize(c)
    assert [r[0] for r in c.execute("SELECT id FROM release_log ORDER BY id")]==[2,*range(72,121)]
    assert c.execute("SELECT min(id),count(*) FROM events").fetchone()[:]==(21,100)
    # Rollback to a release outside the window; the live row still counts toward the 50.
    c.execute("UPDATE live SET release=1")
    assert journal.page(c,"releases")["items"][0]["id"]==1
    with pytest.raises(ValueError,match="生效版本已变化"):journal.clear(c,"releases",120,"owner",2)
    assert journal.clear(c,"releases",120,"owner",1)=={"deleted":49}
    assert journal.page(c,"releases")["items"][0]["id"]==1
    journal.initialize(c)
    assert journal.page(c,"releases")["total"]==1
    assert c.execute("SELECT count(*) FROM releases").fetchone()[0]==120
    # A clear after changing pages must not delete operations added since that view.
    top=journal.page(c,"events")
    for _ in range(4):s.event(c,"owner","later")
    oldpage=journal.page(c,"events",2,top["through"])
    assert len(oldpage["items"])==10 and oldpage["items"][0]["id"]==top["items"][-1]["id"]-1
    journal.clear(c,"events",top["through"],"owner")
    assert journal.page(c,"events")["total"]==4
    end=journal.page(c,"events")["through"];journal.clear(c,"events",end,"owner")
    s.event(c,"owner","after empty");journal.clear(c,"events",end,"owner")
    assert journal.page(c,"events")["items"][0]["action"]=="after empty"


def test_journal_api_and_served_content_survive_clear(db):
    with TestClient(api.app,base_url=api.ORIGIN,headers={"X-Studio":"1"}) as h:
        path="/api/logs/"
        h.post("/api/login",json={"username":"owner","password":db}).raise_for_status()
        token=h.get("/api/subscription").json()["base"]
        before=h.get(token,params={"platform":"openwrt","type":"mihomo","list":"true"});before.raise_for_status()
        for kind in ("releases","events"):
            url=path+kind
            data=h.get(url).json()
            assert data["page"]==data["pages"]==1
            assert h.post(url+"/clear",json={}).status_code==422
            h.post(url+"/clear",json={"through":data["through"],"expected":data["live"]}).raise_for_status()
            assert h.get(url).json()["total"]==(1 if kind=="releases" else 0)
        after=h.get(token,params={"platform":"openwrt","type":"mihomo","list":"true"})
        assert after.status_code==200 and after.content==before.content
        h.post("/api/accounts/create",json={"name":"observer","password":db,"role":"reader"}).raise_for_status()
        h.post("/api/logout",json={})
        h.post("/api/login",json={"username":"observer","password":db}).raise_for_status()
        for kind in ("events","releases"):
            assert h.get(path+kind).status_code==200
            assert h.post(path+kind+"/clear",json={"through":99}).status_code==403
