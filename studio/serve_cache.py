"""Bounded memory cache of rendered bodies. Call only after token, release and option checks."""
from collections import OrderedDict
from threading import Lock
from . import store
CACHE=OrderedDict()
LIMIT=12*1024*1024
USED=0
LOCK=Lock()


def get(entry,rid,root,options,render):
    global USED
    # Keys contain no token; the origin is part of the digest as resource URLs are absolute.
    key=(entry["config"],entry.get("yaml_revision",1),rid,store.digest(root.encode()),tuple(sorted((k,v) for k,v in options.items() if k in ("list","sort","tfo","scv","_engine"))))
    with LOCK:
        found=CACHE.get(key)
        if found is not None:
            CACHE.move_to_end(key);return found
    data=render()
    if len(data)>LIMIT//2:return data
    with LOCK:
        if key not in CACHE:
            CACHE[key]=data;USED+=len(data)
        while CACHE and (USED>LIMIT or len(CACHE)>128):
            USED-=len(CACHE.popitem(last=False)[1])
    return data
