"""Portable, read-only game snapshots. Cache data only at the user's destination."""
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import re
import struct

import captures
import build_evidence
from dump_scene import read_dump
import executable_map as binary
import game_assets as assets
from game_files import digest
from game_image import identity

FORMAT = "dirttown.snapshot/1"
SNAPSHOT = "snapshot.json.gz"


def write(path,data):
    text = json.dumps(data,ensure_ascii=False,allow_nan=False,default=str,separators=(",",":"))
    if path.suffix==".gz":
        with gzip.open(path,"wt",encoding="utf8",compresslevel=1) as f:
            f.write(text)
    else:
        path.write_text(text+"\n",encoding="utf8")


def load(path):
    if path.suffix==".gz":
        with gzip.open(path,"rt",encoding="utf8") as f:
            return json.load(f)
    return json.loads(path.read_text(encoding="utf8"))


def fingerprint(game,build=None):
    pack = game/"data.pack"
    if not pack.is_file() and not (game/"dirttown.exe").is_file():
        raise ValueError(f"No dirttown.exe or data.pack in {game}")
    ident = identity(game)
    if build:
        if not build.isascii() or not build.isdigit() or ident["build"] and ident["build"]!=build:
            raise ValueError("Invalid or conflicting Steam build number")
        if not ident["build"]:
            ident.update(build=build,build_source="manual")
    ident["pack_sha256"] = digest(pack) if pack.is_file() else None
    return ident


def snapshot(game,build=None,fast=False,expected=None):
    inputs = [game/x for x in ("dirttown.exe","data.pack")]
    def stamps():
        return [(p.stat().st_size,p.stat().st_mtime_ns) if p.exists() else None for p in inputs]
    original = stamps()
    ident = fingerprint(game,build)
    if expected is not None and expected!=ident:
        raise ValueError("Game changed after review. Review the builds again.")
    warnings = []
    pack = image = None
    print("Indexing decoded assets in",game,flush=True)
    try:
        pack = assets.inventory(game)
        warnings.extend(pack.pop("warnings"))
    except (ValueError,OSError,struct.error) as exc:
        warnings.append("Pack unavailable: "+str(exc))
    if not fast:
        print("Indexing executable, strings and instruction contexts",flush=True)
        try:
            image = binary.inspect(inputs[0])
            warnings.extend(image.pop("warnings"))
        except (ValueError,OSError,struct.error) as exc:
            warnings.append("Executable unavailable: "+str(exc))
    if original!=stamps():
        raise ValueError("Game changed during scan. Retry when Steam finishes.")
    if pack is None and image is None:
        raise ValueError("No usable inputs. "+" ".join(warnings))
    return dict(schema=FORMAT,identity=ident,pack=pack,image=image,warnings=warnings)


def prior(path,fast=False):
    if path.is_dir() and ((path/"data.pack").exists() or (path/"dirttown.exe").exists()):
        return snapshot(path,fast=fast)
    data = load(path/SNAPSHOT if path.is_dir() else path)
    if data.get("schema")!=FORMAT:
        raise ValueError("Choose a game folder or a portable snapshot.json.gz")
    return data


def history(out,ident,same_branch=False,builds=None):
    """Prefer the most recent complete, different input pair. Never promote mod data."""
    for file in sorted(out.glob("scan-*/summary.json"),reverse=True):
        try:
            item = load(file)
            other = item["target"]
            if same_branch:
                build_evidence.apply_identity(other,builds or {},[])
                if not ident.get("branch") or ident["branch"]!=other.get("branch"):
                    continue
            if item["complete"] and all(other.get(k) for k in ("sha256","pack_sha256")) and (
                    any(ident.get(k)!=other.get(k) for k in ("sha256","pack_sha256"))):
                if (file.parent/SNAPSHOT).is_file():
                    return file.parent
        except (OSError,ValueError,KeyError,TypeError):
            continue


def evidence(args,game,ident,warnings):
    marks,logs,dumps = [],[],[]
    for path in args.capture:
        try:
            marks.append(captures.read_mark(path))
        except Exception as exc:
            warnings.append(f"Capture {path.name}: {exc}")
    live = captures.validate(marks,ident)
    for path in args.dump:
        try:
            dumps.append(read_dump(path,ident,live["captures"]))
        except Exception as exc:
            warnings.append(f"Dump {path.name}: {exc}")
    for path in args.log:
        try:
            with path.open(encoding="utf-8-sig",errors="replace") as stream:
                text = stream.read(16<<20)
                if stream.read(1):
                    warnings.append(path.name+" log truncated at 16M characters")
            info=build_evidence.log_identity(text,ident)
            runs = sorted({m["tick"] for m in live["captures"] if m.get("run") and m["tick"] is not None
                           and m["run"] in (text[:32768]+"\n"+path.name)})
            status=info["revision"]
            if status=="mismatch":
                warnings.append(f"{path.name}: log identity conflicts with the target.")
            events = [dict(line=n,text=s[:512]) for n,s in enumerate(text.splitlines(),1)
                      if re.search(r"\b(error|failed|fatal|warning|crash|loaded|missing|saving|saved|unsupported|mismatch)\b",s,re.I)]
            logs.append(dict(file=path.name,sha256=digest(path),**info,
                             matching_run_ticks=runs if status!="mismatch" else [],events=events))
        except OSError as exc:
            warnings.append(str(exc))
    return dict(session=live,logs=logs,dumps=dumps)


def inspect_loader(game,ident,latest,warnings):
    dll = game/"version.dll"
    result = dict(installed=dll.is_file())
    if dll.is_file():
        try:
            raw = dll.read_bytes()
            marker = re.search(rb"DT-MOD-LOADER-VERSION=([\d.]+);",raw)
            result.update(sha256=binary.sha(raw),version=marker[1].decode() if marker else None)
        except OSError as exc:
            warnings.append("Could not read version.dll: "+str(exc))
    if latest:
        print("Checking GitHub for mod loader updates",flush=True)
        import urllib.request
        try:
            url = "https://api.github.com/repos/veilednet/DirtTownModLoader/releases/latest"
            with urllib.request.urlopen(url,timeout=12) as f:
                release = json.loads(f.read(2<<20))
            notes = release.get("body") or ""
            mentions = [str(s) for s in (ident["build"],ident["revision"]) if s and str(s) in notes]
            result.update(latest=release["tag_name"],release=release["html_url"],mentions=mentions,
                          assets={a["name"]:a.get("digest") for a in release["assets"]})
        except (OSError,ValueError,KeyError,TypeError) as exc:
            warnings.append("Loader release lookup failed: "+str(exc))
    return result


def native_changes(a,b):
    result = {}
    for key in ("sections","strings","symbols"):
        result[key] = [dict(name=k,change=s,old=x,new=y) for k,s,x,y in assets.delta(a[key],b[key])
                       if key!="strings" or s!="changed"]
    functions,offsets = binary.relocate(a,b)
    result.update(functions=functions,operands=offsets)
    known = {row["target"] for row in functions if "target" in row}
    result["unpaired"] = [dict(rva=k,size=v["size"],refs=v["refs"]) for k,v in b["functions"].items() if k not in known]
    groups = defaultdict(set)
    for row in offsets:
        groups[row["kind"],row["old"],row["new"]].add(row["function"])
    result["patterns"] = [dict(kind=k,old=x,new=y,functions=sorted(s),count=len(s))
                          for (k,x,y),s in sorted(groups.items(),key=lambda t:-len(t[1])) if len(s)>1]
    return result


def compare(base,current,mods):
    changes = {}
    pack = current["pack"]
    graph = assets.graph(pack or dict(files={},meshes={}),mods)
    if base and base["pack"] and pack:
        old = base["pack"]
        changes.update(assets.differences(old,pack))
        changes["impact"] = [dict(side=side,**r) for side,g in (("previous",assets.graph(old,mods)),("current",graph))
                             for r in assets.impact(g,changes["assets"])]
        changes["overrides"] = list(assets.override_review(old,pack,graph,changes["assets"]))
        changes["source"] = []
    if base and base["image"] and current["image"]:
        changes.update(native_changes(base["image"],current["image"]))
    return changes,graph

