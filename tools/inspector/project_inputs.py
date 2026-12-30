"""Read declarative projects and find literal consumers without running project code."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

SOURCE = {".lua",".luau",".cpp",".c",".h",".hpp",".inl",".cs",".rs",".toml",".json",
          ".py",".asm",".ps1",".js",".ts",".cppm",".cc",".cxx",".ini",".yaml",".yml"}
EXCLUDE = {".git","build","third_party","node_modules","reports","__pycache__",".venv","vendor"}
KINDS = {"field","asset","routine","operand","sdk","loader","symbol","array"}


def read_project(args):
    path=args.project
    args.source = [p.resolve() for p in args.source]
    if not path:
        return {}
    root=path.resolve()
    if not root.is_dir():
        root=path.resolve().parent
    manifest=root/"update-project.json" if path.is_dir() else path.resolve()
    if not manifest.exists() and path.is_dir():
        args.source.append(root)
        return dict(name=root.name)
    data=json.loads(manifest.read_text(encoding="utf-8-sig"))
    if data.get("schema")!="dirttown.project/1" or not data.get("name"):
        raise ValueError("Expected dirttown.project/1 with a project name")
    allowed={"schema","name","revision","sources","mods","watch","dependencies","loader","catalog"}
    if set(data)-allowed:
        raise ValueError("Unknown project keys: "+", ".join(sorted(set(data)-allowed)))
    def local(value):
        p=(root/value).resolve()
        if not p.is_relative_to(root):
            raise ValueError("Project paths must stay inside the project. Use explicit CLI inputs for siblings.")
        return p
    for key,attr,default in (("sources","source",["."]),("mods","mod",[])):
        if not isinstance(data.get(key,default),list):
            raise ValueError(key+" must be an array")
        getattr(args,attr).extend(local(p) for p in data.get(key,default))
    for key in ("watch","catalog"):
        if data.get(key) and not getattr(args,key):
            setattr(args,key,local(data[key]))
    ids=set()
    watches=set()
    for dep in data.get("dependencies",[]):
        name=dep["id"]
        if not isinstance(name,str) or not name or name in ids or dep["kind"] not in KINDS:
            raise ValueError("Each dependency needs a unique id and supported kind")
        ids.add(name)
        watch=dep.get("watch",name)
        if watch in watches:
            raise ValueError("Use a distinct watch for each dependency")
        watches.add(watch)
        if "arguments" in dep and (not isinstance(dep["arguments"],list) or
                                     not all(isinstance(p,str) for p in dep["arguments"])):
            raise ValueError("Arguments must be an array of names or types")
        for key in ("symbol","watch","field","asset","owner","type","units","count","capacity","test","calling_convention"):
            if key in dep and (not isinstance(dep[key],str) or not dep[key]):
                raise ValueError("Expected a string for "+key)
        if "width" in dep and dep["width"] not in (1,2,4,8):
            raise ValueError("Invalid operand width")
        if "stride" in dep and (type(dep["stride"])!=int or dep["stride"]<1):
            raise ValueError("Expected a positive stride")
    data["manifest_sha256"]=hashlib.sha256(manifest.read_bytes()).hexdigest()
    return data


def split_inputs(roots,sources):
    """Repository roots are source inputs. Only packages can claim game paths."""
    mods=[]
    for root in roots:
        package=any((root/k).exists() for k in ("override","mods","vehicle","mod.toml"))
        repo=any((root/k).exists() for k in (".git","src","source","CMakeLists.txt","package_release.py","sdk"))
        if not repo or package:
            mods.append(root)
        if repo:
            sources.append(root)
    return list(dict.fromkeys(mods)),list(dict.fromkeys(sources))


def files(roots):
    seen=set()
    # Resolve both sides of the containment check, including Windows 8.3 aliases.
    for root in dict.fromkeys(p.resolve() for p in roots):
        for path in sorted(root.rglob("*")):
            if (path.suffix.lower() not in SOURCE or path.name=="update-project.json" or
                    any(k.lower() in EXCLUDE for k in path.relative_to(root).parts) or
                    not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root)):
                continue
            if path not in seen:
                seen.add(path)
                yield path


def tokens(changes,previous,project,watch,loader):
    """Keep separate reasons for exact literals and low-specificity name matches."""
    index=defaultdict(set)
    def bind(s,kind,name,asset=""):
        if s:
            index[str(s).casefold()].add((kind,name,asset))
    for row in changes.get("assets",()):
        path=Path(row["asset"])
        for term in (row["asset"],path.name,path.stem):
            if len(term)>=4:
                bind(term,"asset" if term==row["asset"] else "asset name",row["asset"],row["asset"])
    for row in changes.get("fields",()):
        path=".".join(map(str,row["path"]))
        if path and len(path.split(".")[-1])>=4 and not any(isinstance(k,int) for k in row["path"]):
            bind(path.split(".")[-1],"field name",path,row["asset"])
        elif path:
            bind(path,"field path",path,row["asset"])
    for key in ("build","revision","sha256","pack_sha256"):
        bind((previous or {}).get(key),"build selector",key)
    for name,addr in watch.items():
        symbol=name.split("/")[-1].split(" ")[0]
        bind(symbol,"watch",name)
        if "." in symbol:
            bind(symbol.rsplit(".",1)[-1],"watch",name)
        bind(hex(int(addr,0) if isinstance(addr,str) else addr),"old site",name)
    for dep in project.get("dependencies",[]):
        for key in ("symbol","count","capacity","field","asset"):
            if dep.get(key):
                bind(dep[key],"dependency",dep["id"],dep.get("asset",""))
    for claim in loader.get("catalog_options",[]):
        for symbol in claim.get("changes",[]):
            bind(symbol,"loader API",symbol)
    return index


def references(roots,terms,warnings):
    """Line-based leads. Preserve comment evidence without treating it as executable."""
    for path in files(roots):
        try:
            if path.stat().st_size>4<<20:
                warnings.append(f"Source over 4 MiB skipped: {path}")
                continue
            lines=path.read_text(encoding="utf-8-sig",errors="replace").splitlines()
        except OSError as exc:
            warnings.append(str(exc))
            continue
        suffix=path.suffix.lower()
        comment=("--" if suffix in {".lua",".luau"} else "#" if suffix in {".toml",".py",".ps1",".yaml",".yml"}
                 else ";" if suffix==".asm" else "//")
        block=False
        for n,line in enumerate(lines,1):
            plain,_,tail=line.partition(comment)
            if block or "/*" in plain:
                before,_,after=plain.partition("/*") if not block else ("","",plain)
                middle,end,rest=after.partition("*/")
                plain,tail,block=before+" "+rest,middle+" "+tail,not end
            seen=set()
            for text,mode in ((plain,"code"),(tail,"comment")):
                for literal in re.findall(r"[\w./\\-]+",text.casefold()):
                    word=literal.replace("\\","/").strip(".")
                    variants={word,word.rsplit("/",1)[-1],*word.split(".")}
                    if "." in word:
                        variants.add(word.split(".",1)[-1])
                    if re.fullmatch(r"0x[0-9a-f]+[ul]*",word):
                        variants.add(hex(int(word.rstrip("ul"),16)))
                    for key in sorted(variants & terms.keys(),key=lambda k:(-len(k),k)):
                        for kind,name,asset in sorted(terms[key]):
                            if (name,asset) in seen:
                                continue
                            seen.add((name,asset))
                            role=mode
                            if mode=="code":
                                if re.search(r"\b(write\w*|set\w*)\s*\(",text,re.I) or re.search(re.escape(key)+r"\s*=(?!=)",text,re.I):
                                    role="possible write"
                                elif re.search(r"\b(read\w*|get\w*)\s*\(",text,re.I):
                                    role="possible read"
                            yield dict(file=str(path),line=n,token=key,match=kind,subject=name,
                                       asset=asset,role=role,confidence="literal" if kind in
                                       ("dependency","build selector","asset","old site") else "name lead")


def inspect_sources(changes,roots,previous,project,watch,loader,warnings):
    roots=list(dict.fromkeys(roots))
    if not roots:
        return {}
    terms=tokens(changes,previous,project,watch,loader)
    changes["source"]=list(references(roots,terms,warnings))
    return fingerprints(roots)


def fingerprints(roots):
    return {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files(roots) if p.stat().st_size<=4<<20}
