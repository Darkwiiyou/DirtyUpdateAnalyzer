"""Local section index and deterministic byte-bounded JSON pages."""
from contextlib import closing
import json
import sqlite3

import update_scan as scan


def encode(value):
    return json.dumps(value,ensure_ascii=True,separators=(",",":"),allow_nan=False)


def index(folder, changes, graph, evidence, tasks, loader):
    sections=dict(changes)
    for key in ("duplicate_ids","conflicts"):
        sections[key]=[dict(id=k,providers=v) for k,v in graph[key].items()]
    sections.update(tasks=tasks,missing=graph["missing"],references=graph["edges"],
                    logs=evidence["logs"],dumps=evidence["dumps"],loader=[loader],
                    captures=evidence["session"]["captures"],excluded=evidence["session"]["excluded"])
    with closing(sqlite3.connect(folder/"sections.sqlite")) as db, db:
        db.execute("CREATE TABLE entries (section TEXT, position INTEGER, data TEXT, PRIMARY KEY(section,position)) WITHOUT ROWID")
        for section,rows in sections.items():
            db.executemany("INSERT INTO entries VALUES (?,?,?)",
                           ((section,i,encode(row)) for i,row in enumerate(rows)))
    return {k:len(v) for k,v in sections.items()}


def section(folder,kind):
    path=folder/"sections.sqlite"
    if not path.is_file():
        changes=scan.load(folder/"changes.json")
        if kind and kind not in changes:
            raise ValueError("Section unavailable. Check the comparison and rescan with a full baseline.")
        for name,group in changes.items():
            if not kind or name==kind:
                for row in group:
                    yield dict(section=name,**row)
        return
    summary=scan.load(folder/"summary.json")
    groups=summary["sections"]
    if kind and kind not in groups:
        if summary["comparison"]=="inventory only":
            raise ValueError("No comparison. Supply --baseline with a previous game or scan.")
        raise ValueError(f"Section {kind} unavailable. Check status for coverage and available sections.")
    # Preserve the original brief order and leave auxiliary sections opt-in.
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        for name in ([kind] if kind else summary["counts"]):
            for (value,) in db.execute("SELECT data FROM entries WHERE section=? ORDER BY position",(name,)):
                row=json.loads(value)
                yield dict(row,section=name)


def matches(row,args):
    for key in ("status","severity","role","asset","method","feature"):
        if getattr(args,key,None) and row.get(key)!=getattr(args,key):
            return False
    return not args.query or args.query.casefold() in json.dumps(row,ensure_ascii=False).casefold()


def pieces(row,capacity):
    """Page nested lists by element. An oversized scalar uses reversible JSON fragments."""
    raw=encode(row)
    if len(raw)<=capacity:
        yield row
        return
    lists={k:v for k,v in row.items() if isinstance(v,list) and v}
    if lists:
        parent={k:v for k,v in row.items() if k not in lists}
        if len(encode(parent))<capacity//2:
            for k,values in lists.items():
                part=[]
                for i,item in enumerate(values):
                    itemrow=dict(parent,portion=k,first=i-len(part),**{k:part+[item]})
                    if len(encode(itemrow))>capacity:
                        if part:
                            yield dict(parent,portion=k,first=i-len(part),**{k:part})
                            part=[]
                        single=dict(parent,portion=k,first=i,**{k:[item]})
                        if len(encode(single))>capacity:
                            yield from fragments(encode(single),capacity)
                            continue
                    part.append(item)
                if part:
                    yield dict(parent,portion=k,first=len(values)-len(part),**{k:part})
            return
    yield from fragments(raw,capacity)


def fragments(raw,capacity):
    step=(capacity-120)//2
    for pos in range(0,len(raw),step):
        yield dict(fragment=raw[pos:pos+step],char_offset=pos,chars=len(raw))


def page(rows,args):
    budget=args.max_bytes
    if not 1024<=budget<=16*1024*1024 or args.offset<0 or not 1<=args.limit<=500:
        raise ValueError("Use 1024 to 16777216 bytes, a nonnegative offset and a limit of 1 to 500")
    out=[]
    size=128
    pos=0
    for row in rows:
        for piece in pieces(row,budget-160):
            if pos>=args.offset:
                size+=len(encode(piece))+1
                if len(out)>=args.limit or size>budget:
                    return dict(schema="dirttown.page/1",rows=out,next_offset=pos)
                out.append(piece)
            pos+=1
    return dict(schema="dirttown.page/1",rows=out,next_offset=None)
