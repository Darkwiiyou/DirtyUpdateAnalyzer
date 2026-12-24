"""Decoded pack inventory, field deltas and mod impact."""
from collections import defaultdict, deque
import difflib
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import tomllib

import packreader
from asset_graph import Index
from game_files import digest


def clean(value):
    if isinstance(value, dict):
        return {k:clean(v) for k,v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return {"$float":str(value)}
    if isinstance(value, (str,int,float,bool)):
        return value
    return {"$"+type(value).__name__:str(value)}


def mesh(data, size):
    magic, version, count, primitives, vertices, indices = struct.unpack_from("<4s5I",data)
    if magic!=b"DIGM" or version not in (2,3,4):
        raise ValueError(f"Unsupported mesh {magic!r} v{version}")
    if 24+64*count+20*primitives+28*vertices+4*indices > size or 24+64*count > len(data):
        raise ValueError("Truncated or oversized mesh tables")
    nodes = []
    for i in range(count):
        row = data[24+64*i:24+64*(i+1)]
        nodes.append(dict(name=row[:32].split(b"\0")[0].decode(),record=hashlib.sha256(row).hexdigest()))
    return dict(version=version,primitives=primitives,vertices=vertices,indices=indices,nodes=nodes)


def inventory(game):
    pack = game/"data.pack"
    files, configs, meshes, scripts, warnings = {}, {}, {}, {}, []
    with pack.open("rb") as stream:
        for name, flag, pos, size, stored in list(packreader.entries(stream)):
            ext = Path(name).suffix.lower()
            row = files[name] = dict(size=size,stored=stored,offset=pos,compression=flag,sha256=None)
            limit = {".mesh":4<<20,".toml":32<<20,".lua":4<<20,".luau":4<<20,
                     ".hlsl":4<<20,".json":8<<20,".txt":2<<20}.get(ext,0)
            try:
                data, h = bytearray(),hashlib.sha256()
                for part in packreader.payload_chunks(stream,flag,pos,size,stored):
                    h.update(part)
                    if len(data)<limit:
                        data.extend(part[:limit-len(data)])
                row["sha256"] = h.hexdigest()
                if ext==".mesh":
                    meshes[name] = mesh(data,size)
                elif limit and size>limit:
                    warnings.append(f"{name} exceeds text limit. Only hashed.")
                elif ext==".toml":
                    configs[name] = clean(tomllib.loads(data.decode("utf-8-sig")))
                elif ext==".json":
                    configs[name] = clean(json.loads(data))
                elif limit:
                    scripts[name] = data.decode("utf-8-sig").splitlines()
            except (ValueError,OSError,struct.error,RecursionError) as exc:
                warnings.append(f"{name}: {exc}")
    loose = {}
    for p in sorted((game/"shaders").rglob("*")):
        if p.is_file() and p.resolve().is_relative_to(game.resolve()):
            loose[p.relative_to(game).as_posix()] = digest(p)
    return dict(files=files,configs=configs,meshes=meshes,scripts=scripts,shaders=loose,warnings=warnings)


def delta(old,new):
    for k in sorted(old.keys() | new.keys()):
        if k not in old:
            yield k,"added",None,new[k]
        elif k not in new:
            yield k,"removed",old[k],None
        elif old[k]!=new[k] or type(old[k])!=type(new[k]):
            yield k,"changed",old[k],new[k]


def fields(a,b,path=()):
    if isinstance(a,dict) and isinstance(b,dict):
        for k in sorted(a.keys() | b.keys()):
            if k in a and k in b:
                yield from fields(a[k],b[k],(*path,k))
            else:
                yield dict(path=[*path,k],change="added" if k in b else "removed",old=a.get(k),new=b.get(k))
    elif isinstance(a,list) and isinstance(b,list):
        # Preserve order changes separately when a stable, unique ID exists.
        for key in ("id","name"):
            if a and b and all(isinstance(x,dict) and isinstance(x.get(key),str) for x in a+b):
                left,right = [{x[key]:x for x in seq} for seq in (a,b)]
                if len(left)==len(a) and len(right)==len(b):
                    if list(left)!=list(right):
                        yield dict(path=list(path),change="membership/order",old=list(left),new=list(right))
                    yield from fields(left,right,(*path,"by "+key))
                    return
        for i in range(max(len(a),len(b))):
            if i<min(len(a),len(b)):
                yield from fields(a[i],b[i],(*path,i))
            else:
                yield dict(path=[*path,i],change="added" if i>=len(a) else "removed",
                           old=a[i] if i<len(a) else None,new=b[i] if i<len(b) else None)
    elif type(a)!=type(b) or a!=b:
        yield dict(path=list(path),change="value" if type(a)==type(b) else "type",old=a,new=b)


def localize(value):
    # Match translations by the English phrase and occurrence, so inserting
    # one row never looks like thousands of unrelated translation changes.
    if not isinstance(value,dict) or not isinstance(value.get("text"),list):
        return value
    result = {}
    for row in value["text"]:
        if not isinstance(row,dict) or not isinstance(row.get("en"),str):
            return value
        result.setdefault(row["en"],[]).append({k:v for k,v in row.items() if k!="en"})
    return {**value,"text":result}


def config_delta(name,a,b):
    if name.startswith("lang/"):
        a,b = localize(a),localize(b)
    return fields(a,b)


def differences(a,b):
    rows, config, model, scripts = [],[],[],[]
    hashes = lambda v:{k:x["sha256"] for k,x in v["files"].items() if x["sha256"]}
    old,new = hashes(a),hashes(b)
    removed = defaultdict(list)
    for name in old.keys()-b["files"].keys():
        removed[old[name]].append(name)
    for name,status,x,y in delta(old,new):
        if name in a["files"] and not x or name in b["files"] and not y:
            continue
        row = dict(asset=name,change=status,old=x,new=y,
                   old_bytes=a["files"].get(name,{}).get("size"),new_bytes=b["files"].get(name,{}).get("size"))
        if status=="added" and y in removed:
            row["possible_rename_from"] = sorted(removed[y])
        rows.append(row)
        for group,output in (("configs",config),("meshes",model)):
            if name in a[group] and name in b[group]:
                output.extend(dict(asset=name,**f) for f in config_delta(name,a[group][name],b[group][name]))
        if name in a["scripts"] or name in b["scripts"]:
            diff = difflib.unified_diff(a["scripts"].get(name,[]),b["scripts"].get(name,[]),
                                        "old/"+name,"new/"+name,lineterm="")
            scripts.extend(dict(asset=name,line=line) for line in diff)
    return dict(assets=rows,fields=[f for f in config if not f["asset"].startswith("lang/")],
                translations=[f for f in config if f["asset"].startswith("lang/")],models=model,scripts=scripts,
                shaders=[dict(file=k,change=s,old=x,new=y) for k,s,x,y in delta(a["shaders"],b["shaders"])])


def graph(pack,roots):
    index = Index()
    for key in pack["files"]:
        try:
            index.asset(key,"game",key,pack["configs"].get(key))
        except (KeyError,TypeError,AttributeError,ValueError) as exc:
            index.warnings.append(f"{key}: {exc}")
    for name,model in pack["meshes"].items():
        for n,node in enumerate(model["nodes"]):
            key = "model node:"+name+"#"+node["name"]
            index.declare(key,"game",name,["nodes",n],byte_offset=24+64*n)
            index.link(key,"asset:"+name,"game",name,["nodes",n],"model node table")
    for root in roots:
        try:
            index.mod(root)
        except (ValueError,OSError,TypeError,KeyError,AttributeError,struct.error) as exc:
            index.warnings.append(f"{root}: {exc}")
    return index.result()


def impact(graph,assets):
    incoming = defaultdict(list)
    for e in graph["edges"]:
        incoming[e["target"]].append(e)
    for row in assets:
        start = "asset:"+row["asset"]
        seen = {start}
        queue = deque([[start]])
        while queue:
            path = queue.popleft()
            key = path[-1]
            for decl in graph["nodes"].get(key,[]):
                if len(path)>1 or decl["provider"]!="game":
                    yield dict(asset=row["asset"],consumer=key,via=path,provider=decl["provider"],file=decl["file"])
            for edge in incoming[key]:
                source = edge["source"]
                if source not in seen:
                    seen.add(source)
                    queue.append([*path,source])


def override_review(old,new,index,changed):
    """Three-way comparison. Show where an override masks a new default."""
    for row in changed:
        key = row["asset"]
        for d in index["nodes"].get("asset:"+key,[]):
            if d["provider"]=="game":
                continue
            path = Path(d["file"])
            info = dict(asset=key,mod=d["provider"],file=str(path))
            if key not in old["configs"] or key not in new["configs"] or path.suffix.lower()!=".toml":
                yield dict(**info,review="Changed or removed asset. Review replacement manually.")
                continue
            try:
                mod = clean(tomllib.loads(path.read_text(encoding="utf-8-sig")))
            except (OSError,ValueError) as exc:
                yield dict(**info,review=str(exc))
                continue
            a,b = old["configs"][key],new["configs"][key]
            edits = {tuple(d["path"]):d for d in config_delta(key,a,mod)}
            for diff in config_delta(key,a,b):
                keys = tuple(diff["path"])
                edit = edits.get(keys)
                if edit==diff:
                    continue
                if not edit and any(k[:len(keys)]==keys or keys[:len(k)]==k for k in edits):
                    yield dict(**info,**diff,review="Overlapping structural edit")
                else:
                    yield dict(**info,**diff,override=edit["new"] if edit else diff["old"],
                               review="Divergent edit" if edit else "Carries previous default")


def source_hits(roots,changed):
    """Literal references are leads only. Never execute mod source."""
    terms = defaultdict(set)
    for row in changed:
        for term in (row["asset"],Path(row["asset"]).name,Path(row["asset"]).stem):
            if len(term)>=4:
                terms[term.lower()].add(row["asset"])
    if not terms:
        return
    for root in roots:
        for p in sorted(root.rglob("*")):
            if p.suffix.lower() not in {".lua",".luau",".cpp",".c",".h",".hpp",".inl",".cs",".rs",".toml",".json",".py"}:
                continue
            if any(x in {".git","build","third_party","node_modules"} for x in p.relative_to(root).parts):
                continue
            if not p.is_file() or not p.resolve().is_relative_to(root.resolve()) or p.stat().st_size>4<<20:
                continue
            for n,line in enumerate(p.read_text(encoding="utf-8-sig",errors="replace").splitlines(),1):
                for token in set(re.findall(r"[\w./-]+",line.lower())):
                    for hit in {token,Path(token).name,Path(token).stem} & terms.keys():
                        for asset in sorted(terms[hit]):
                            yield dict(asset=asset,file=str(p),line=n,token=hit)

