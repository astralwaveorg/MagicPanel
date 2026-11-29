"""Describe how the effective match order changed, not just which lines appeared.

A pure reorder has no added or removed lines, yet it can change the first match of a request.
The preview therefore reports each moved line's old and new position, what it now precedes,
and the first match of representative requests before and after.
"""
from difflib import SequenceMatcher

from . import rule_match


def _unique_positions(lines):
    first={};count={}
    for i,line in enumerate(lines):
        count[line]=count.get(line,0)+1
        first.setdefault(line,i)
    return {line:i for line,i in first.items() if count[line]==1},count


def moves(before,after):
    old,count= _unique_positions(before);new,_=_unique_positions(after)
    out=[]
    for line,index in new.items():
        if line in old and old[line]!=index:
            out.append({"line":line,"from":old[line]+1,"to":index+1,
                        "behind":after[index-1] if index>0 else None,
                        "ahead":[x for x in after[index+1:index+3]]})
    return sorted(out,key=lambda row:row["to"])


def samples(before,after,limit=6):
    requests=[]
    for line in list(before)+list(after):
        items=rule_match.fields(line);kind=items[0].upper() if items else ""
        if len(items)<2:continue
        value=items[1]
        domain=None
        if kind=="DOMAIN":domain=value
        elif kind=="DOMAIN-SUFFIX":domain="www."+value.lstrip("+.")
        elif kind=="DOMAIN-KEYWORD":domain=value+".example"
        if domain and domain not in {x.get("domain") for x in requests}:
            requests.append({"domain":domain})
        if len(requests)>=limit:break
    result=[]
    for req in requests:
        first=rule_match.first_match(before,req)
        second=rule_match.first_match(after,req)
        result.append({"request":rule_match.describe(req),"domain":req.get("domain"),
                       "before":{"index":None if first["index"] is None else first["index"]+1,"line":first["line"],"status":first["status"]},
                       "after":{"index":None if second["index"] is None else second["index"]+1,"line":second["line"],"status":second["status"]},
                       "changed":(first["line"],first["status"])!=(second["line"],second["status"])})
    return result


def compare(before,after):
    remaining=list(after)
    removed=[]
    for line in before:
        if line in remaining:remaining.remove(line)
        else:removed.append(line)
    changes=samples(before,after)
    return {"added":[line for line in after if line not in before],"removed":removed,
            "moved":moves(before,after),"order_changed":before!=after,"samples":changes,
            "affects":"matching" if before!=after else "none",
            "fallback":{"before":before[-1] if before else None,"after":after[-1] if after else None}}
