"""Hash-only first comparison. No executable bytes, scripts, or asset contents."""
from pathlib import Path
import json
import sys


from executable_map import sha, unique_keys
from game_assets import delta, impact
from update_scan import load, write


def leaves(data,path=()):
    if isinstance(data,dict):
        for key,value in data.items():
            yield from leaves(value,(*path,key))
    elif isinstance(data,list) and len(data)<=128:
        for i,value in enumerate(data):
            yield from leaves(value,(*path,i))
    else:
        yield path,data


def hashed_fields(pack):
    return {name:{json.dumps(path):sha(json.dumps(value,sort_keys=True,ensure_ascii=False).encode())
                  for path,value in leaves(data)}
            for name,data in pack["configs"].items() if not name.startswith("lang/")}


def reduce_snapshot(data):
    pack,image = data["pack"],data["image"]
    return dict(identity={k:data["identity"][k] for k in ("build","revision","sha256","pack_sha256")},
                assets={k:v["sha256"] for k,v in pack["files"].items()},
                config=hashed_fields(pack),shaders=pack["shaders"],
                routines={k:[v["sha256"],v["shape"]] for k,v in image["functions"].items()})


def compare_reference(ref,current,graph,mods):
    import game_assets
    pack,image = current["pack"],current["image"]
    changes = {}
    if pack:
        rows = [dict(asset=k,change=s,old=x,new=y) for k,s,x,y in
                delta(ref["assets"],{k:v["sha256"] for k,v in pack["files"].items()})
                if k not in pack["files"] or y]
        hashed = hashed_fields(pack)
        changes["assets"] = rows
        changes["fields"] = []
        for name,values in hashed.items():
            if name not in ref["config"]:
                continue
            for key,status,x,y in delta(ref["config"][name],values):
                path = json.loads(key)
                value = pack["configs"][name]
                if y:
                    for part in path:
                        value = value[part]
                changes["fields"].append(dict(asset=name,path=path,change=status,old_sha256=x,new=(value if not isinstance(value,list) else dict(length=len(value),sha256=y)) if y else None))
        changes["shaders"] = [dict(file=k,change=s,old=x,new=y) for k,s,x,y in delta(ref["shaders"],pack["shaders"])]
        changes["impact"] = list(impact(graph,rows))
        changes["source"] = list(game_assets.source_hits(mods,rows))
    if image:
        old = {k:dict(sha256=x,shape=y) for k,(x,y) in ref["routines"].items()}
        new = image["functions"]
        pairs,used = {},set()
        for key,label in (("sha256","identical bytes"),("shape","opcode sequence")):
            right = unique_keys(new,key)
            for val,a in unique_keys(old,key).items():
                b = right.get(val)
                if b and b not in used and a not in pairs and (key=="sha256" or len(new[b]["prefix"])>=8):
                    pairs[a] = dict(target=b,method=label,moved=a!=b)
                    used.add(b)
        changes["functions"] = [dict(previous=k,**pairs.get(k,dict(method="unresolved"))) for k in old]
    return changes


if __name__=="__main__":
    write(Path(sys.argv[1]),[reduce_snapshot(load(Path(p))) for p in sys.argv[2:]])

