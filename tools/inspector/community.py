"""Dirt Town Update Analyzer — offline game and mod inspection."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import struct
import sys
import tempfile

HERE = Path(__file__).resolve().parent
FROZEN = getattr(sys,"frozen",False)
if not FROZEN:
    sys.path.insert(0,str(HERE.parent))

from asset_graph import search
import instruction_alignment as alignment
import executable_map
from game_files import DEFAULT_GAME
import reference_data
import update_scan as scan

VERSION = "1.3.1"
DATA = Path(sys._MEIPASS) if FROZEN else HERE
APP_DIR = Path(sys.executable).parent if FROZEN else HERE.parents[1]
DEFAULT_OUT = APP_DIR/"Reports"


def locate(value):
    if value:
        game = value.resolve()
        if game.is_file() and game.name.lower() not in ("dirttown.exe","data.pack"):
            raise ValueError("Choose a game folder, dirttown.exe or data.pack")
        return game.parent if game.is_file() else game
    candidates = [Path.cwd(),Path(sys.executable).parent,DEFAULT_GAME]
    libraries = [DEFAULT_GAME.parents[1]/"libraryfolders.vdf"]
    if os.name=="nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r"Software\Valve\Steam") as h:
                steam = Path(winreg.QueryValueEx(h,"SteamPath")[0])
                libraries.append(steam/"steamapps/libraryfolders.vdf")
                candidates.append(steam/"steamapps/common/Dirt Town")
        except OSError:
            pass
    for path in libraries:
        if path.is_file():
            candidates.extend(Path(s.replace("\\\\","\\"))/"steamapps/common/Dirt Town"
                              for s in re.findall(r'"path"\s*"([^"]+)"',path.read_text(encoding="utf8")))
    for candidate in candidates:
        if (candidate/"dirttown.exe").is_file():
            return candidate.resolve()
    raise ValueError("Game not found. Drop the game folder on the launcher or specify --game.")


def validate_output(out,protected):
    out = out.resolve()
    if any(out.is_relative_to(p.resolve()) for p in protected if p):
        raise ValueError("Save reports outside the game, mod, save and baseline folders.")
    if out.exists() and not out.is_dir():
        raise ValueError("Choose a folder to save reports.")
    return out


def destination(out,protected):
    out = validate_output(out,protected)
    out.mkdir(parents=True,exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=datetime.now(timezone.utc).strftime("scan-%Y%m%dT%H%M%S%fZ-"),dir=out))


def dashboard(folder,summary,changes,index,evidence,current):
    views = {k:v for k,v in changes.items() if v}
    if current["pack"]:
        views["inventory"] = [dict(asset=k,**v) for k,v in current["pack"]["files"].items()]
        views["mesh inventory"] = [dict(asset=k,**v) for k,v in current["pack"]["meshes"].items()]
    if current["image"]:
        views["PE sections"] = [dict(section=k,**v) for k,v in current["image"]["sections"].items()]
        views["API inventory"] = [dict(name=k,rva=v) for k,v in current["image"]["symbols"].items()]
        views["string inventory"] = [dict(text=k,rvas=v) for k,v in current["image"]["strings"].items()]
    views["references"] = index["edges"]
    views["providers"] = [dict(id=k,**v) for k,defs in index["nodes"].items() for v in defs]
    for key in ("conflicts","duplicate_ids"):
        if index[key]:
            views[key] = [dict(id=k,providers=v) for k,v in index[key].items()]
    if index["missing"]:
        views["unresolved references"] = index["missing"]
    views["build details"] = [summary]
    if evidence["logs"] or evidence["dumps"] or evidence["session"]["captures"] or evidence["session"]["excluded"]:
        views["session evidence"] = [evidence]
    template = (DATA/"report.html").read_text(encoding="utf8")
    payload = json.dumps(dict(summary=summary,views=views),ensure_ascii=True,separators=(",",":"),
                         allow_nan=False,default=str).replace("<","\\u003c")
    (folder/"report.html").write_text(template.replace("__PAYLOAD__",payload),encoding="utf8")


def choose_baseline(args,ident):
    """Resolve the comparison once for both the desktop review and the scan."""
    if args.inventory:
        return None,None,"inventory only"
    path = args.baseline or scan.history(args.out.resolve(),ident)
    if path:
        return path,None,"explicit" if args.baseline else "previous different scan"
    bundled = DATA/"compact.json.gz" if FROZEN else HERE.parents[1]/"build/compact.json.gz"
    if ident["build"] and bundled.exists():
        earlier = [x for x in scan.load(bundled) if int(x["identity"]["build"])<int(ident["build"])]
        if earlier:
            return None,max(earlier,key=lambda x:int(x["identity"]["build"])),"bundled hashes"
    return None,None,"inventory only"


def run(args,review=None):
    requests = None
    if args.watch:
        requests = scan.load(args.watch)
        if (not isinstance(requests,dict) or not isinstance(requests.get("addresses"),dict)
                or not requests["addresses"] or not re.fullmatch("[0-9a-fA-F]{64}",str(requests.get("sha256","")))):
            raise ValueError("--watch requires a baseline sha256 and a nonempty addresses object")
        if args.assets_only or not args.baseline:
            raise ValueError("--watch requires an explicit full --baseline and executable analysis")
    game = locate(args.game)
    mods = [m.resolve() for m in args.mod]
    if args.installed_mods:
        mods.extend(p for p in sorted((game/"mods").glob("*")) if p.is_dir())
    if any(not m.is_dir() for m in mods):
        raise ValueError("Each --mod must be an existing folder.")
    protected = [game,DEFAULT_GAME,*mods,Path(os.environ.get("APPDATA",Path.home()))/"Dirt Town"]
    if args.baseline:
        protected.append(args.baseline if args.baseline.is_dir() else args.baseline.parent)
    validate_output(args.out,protected)
    print("Reading game fingerprints",flush=True)
    current = None if review else scan.snapshot(game,args.build_id,args.assets_only)
    ident = scan.fingerprint(game,args.build_id) if review else current["identity"]
    path,ref,mode = choose_baseline(args,ident)
    base = previous_game = None
    previous = ref["identity"] if ref else None
    warnings = []
    if path:
        print("Reading previous build",flush=True)
        if review and path.is_dir() and any((path/f).is_file() for f in ("data.pack","dirttown.exe")):
            previous_game = path
            previous = scan.fingerprint(path)
        else:
            base = scan.prior(path,args.assets_only)
            previous = base["identity"]
    loader = scan.inspect_loader(game,ident,args.check_loader,warnings)
    if review:
        if requests and (requests["sha256"].lower()!=previous.get("sha256") or (base and not base["image"])):
            raise ValueError("Watch list requires the matching full previous executable.")
        review(dict(game=str(game),target=ident,baseline=previous,comparison=mode,
                    source=str(path.resolve()) if path else None,loader=loader,warnings=warnings,
                    mods=len(mods),partial=bool(base and not base["image"])))
        current = scan.snapshot(game,args.build_id,args.assets_only,expected=ident)
        if previous_game:
            base = scan.snapshot(previous_game,fast=args.assets_only,expected=previous)
    folder = destination(args.out,protected)
    scan.write(folder/scan.SNAPSHOT,current)
    warnings.extend(current["warnings"])
    if base:
        warnings.extend("Baseline: "+w for w in base["warnings"])
        if not args.assets_only and not base["image"]:
            warnings.append("Baseline executable data unavailable. Use a full previous scan for code comparisons.")
    print("Comparing with",previous.get("build") if previous else "no baseline",mode,flush=True)
    if requests and (not base or not base["image"] or not current["image"]
                     or requests["sha256"].lower()!=previous.get("sha256")):
        raise ValueError("Watch list does not match the previous executable or full image unavailable")
    if base and base["image"] and not any("instructions" in row for row in base["image"]["functions"].values()):
        warnings.append("Legacy baseline lacks instruction positions. Rescan the previous game for full recovery.")
    changes,index = scan.compare(base,current,mods)
    if requests:
        results = list(alignment.watch(base["image"],current["image"],changes,requests["addresses"]))
        changes = {"watch":results,**changes}
    if ref:
        changes = reference_data.compare_reference(ref,current,index,mods)
    warnings.extend(index["warnings"])
    print("Checking optional evidence",flush=True)
    evidence = scan.evidence(args,game,ident,warnings)
    methods = Counter(r["method"] for r in changes.get("functions",[]))
    summary = dict(version=VERSION,target=ident,baseline=previous,comparison=mode,
                   watch_status=Counter(r["status"] for r in changes.get("watch",[])),
                   baseline_path=str(path.resolve()) if path else None,
                   complete=bool(current["image"] and current["pack"] and not current["warnings"]),
                   counts={k:len(v) for k,v in changes.items()},methods=methods,
                   assets=len((current["pack"] or {}).get("files",{})),
                   routines=len((current["image"] or {}).get("functions",{})),
                   conflicts=len(index["conflicts"]),duplicate_ids=len(index["duplicate_ids"]),
                   unresolved_links=len(index["missing"]),mods=len(index["mods"]),
                   captures=len(evidence["session"]["captures"]),loader=loader,warnings=warnings)
    print("Writing report",flush=True)
    scan.write(folder/"changes.json",changes)
    scan.write(folder/"index.json",index)
    scan.write(folder/"evidence.json",evidence)
    dashboard(folder,summary,changes,index,evidence,current)
    scan.write(folder/"summary.json",summary)
    print(json.dumps(summary["counts"]))
    for warning in warnings[:8]:
        print("Warning:",warning)
    print("Open",folder/"report.html")
    print(folder)
    if args.open:
        os.startfile(folder/"report.html")
    return folder


def rows(args):
    folder = args.index
    if args.command=="search":
        yield from search(scan.load(folder/"index.json"),args.query)
    elif args.command=="brief":
        changes = scan.load(folder/"changes.json")
        if args.kind and args.kind not in changes:
            raise ValueError("Available sections: "+", ".join(changes))
        for section,group in changes.items():
            if not args.kind or args.kind==section:
                for row in group:
                    if not args.query or args.query.casefold() in json.dumps(row,ensure_ascii=False).casefold():
                        yield dict(section=section,**row)
    elif args.command=="timeline":
        for file in sorted(folder.glob("scan-*/summary.json")):
            summary = scan.load(file)
            yield dict(report=file.parent.name,build=summary["target"]["build"],
                       sha256=summary["target"]["sha256"],comparison=summary["comparison"],counts=summary["counts"])
    else:
        snap = scan.load(folder/scan.SNAPSHOT)
        if args.command=="config":
            from asset_graph import leaves
            for name,data in (snap["pack"] or {}).get("configs",{}).items():
                for path,value in leaves(data):
                    if args.query.casefold() in (name+" "+str(path)+" "+str(value)).casefold():
                        yield dict(asset=name,path=path,value=value)
        elif args.command=="routine":
            at = int(args.rva,0)
            funcs = (snap["image"] or {}).get("functions",{})
            for addr,row in funcs.items():
                if int(addr,16)<=at<int(addr,16)+row["size"]:
                    yield dict(rva=addr,size=row["size"],sha256=row["sha256"],calls=row["calls"],refs=row["refs"],
                               callers=[a for a,v in funcs.items() if addr in v["calls"]])
                    for _,site,kind,width,value in executable_map.operands(row):
                        yield dict(rva=site,kind=alignment.KINDS[kind],width=width,value=hex(value))
                    return
            raise ValueError("No unwind function at that target RVA")


def main(argv=None,review=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version",action="version",version=VERSION)
    commands = parser.add_subparsers(dest="command",required=True)
    p = commands.add_parser("update",help="Inventory the game and compare with a previous build")
    p.add_argument("--game",type=Path,help="Dirt Town folder or executable. Defaults to Steam discovery.")
    p.add_argument("--out",type=Path,default=DEFAULT_OUT,help="Reports folder (default: Reports beside the analyzer)")
    p.add_argument("--build-id",help="Steam build for an unrecognized extracted copy")
    base = p.add_mutually_exclusive_group()
    base.add_argument("--baseline",type=Path,help="Previous game, scan folder, or snapshot.json.gz")
    base.add_argument("--inventory",action="store_true",help="Skip comparisons")
    p.add_argument("--watch",type=Path,help="JSON baseline sha256 and named previous RVAs. Requires --baseline.")
    p.add_argument("--assets-only",action="store_true",help="Skip x64 analysis")
    p.add_argument("--installed-mods",action="store_true",help="Include game/mods folders")
    for option in ("mod","capture","log","dump"):
        p.add_argument("--"+option,type=Path,action="append",default=[],help="Optional local input, repeatable")
    p.add_argument("--check-loader",action="store_true",help="Look up the latest loader release on GitHub")
    p.add_argument("--open",action="store_true",help="Open the offline HTML report")
    for name,helptext in (("brief","Page through change evidence"),("search","Search definitions and links"),
                          ("config","Find target config fields"),("routine","Trace a target RVA, calls and operands"),
                          ("timeline","List saved comparisons in a Reports root")):
        q = commands.add_parser(name,help=helptext)
        q.add_argument("--index",type=Path,required=name!="timeline",default=DEFAULT_OUT)
        q.add_argument("--limit",type=int,default=8)
        q.add_argument("--offset",type=int,default=0)
        if name=="brief":
            q.add_argument("--kind")
            q.add_argument("--query")
        elif name!="timeline":
            q.add_argument("rva" if name=="routine" else "query")
    args = parser.parse_args(argv)
    if args.command=="update":
        return run(args,review)
    from itertools import islice
    if args.offset<0 or not 1<=args.limit<=500:
        raise ValueError("Use a nonnegative offset and a limit of 1 to 500")
    page = list(islice(rows(args),args.offset,args.offset+args.limit+1))
    print(json.dumps(dict(rows=page[:args.limit],next_offset=args.offset+args.limit if len(page)>args.limit else None)))


def desktop_io():
    """Only the GUI owns this pipe. Keep normal console input and encoding unchanged."""
    import _thread
    import threading
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    proceed = threading.Event()
    cancelled = threading.Event()
    def listen():
        try:
            # Avoid holding Python's buffered stdin lock at interpreter shutdown.
            line = bytearray()
            while len(line)<32:
                part = os.read(sys.stdin.fileno(),1)
                if not part:
                    break
                line.extend(part)
                if part==b"\n":
                    if line.strip()!=b"run":
                        break
                    proceed.set()
                    line.clear()
        except OSError:
            pass
        cancelled.set()
        _thread.interrupt_main()
        proceed.set()

    threading.Thread(target=listen,daemon=True).start()
    def review(data):
        print("REVIEW "+json.dumps(data),flush=True)
        proceed.wait()
        if cancelled.is_set():
            raise KeyboardInterrupt
    return review


if __name__=="__main__":
    try:
        argv = sys.argv[1:]
        desktop = os.environ.pop("DIRT_ANALYZER_DESKTOP",None)
        review = desktop_io() if desktop in ("1","2") else None
        if (FROZEN and not argv and Path(sys.executable).name.lower()=="dirttownupdateanalyzer.exe"
                and (APP_DIR/"DirtyUpdateAnalyzer.exe").is_file()):
            os.startfile(APP_DIR/"DirtyUpdateAnalyzer.exe")
            sys.exit(0)
        if not argv:
            argv = ["update","--open"]
        elif argv[0] not in ("update","brief","search","routine","config","timeline") and (Path(argv[0]).is_dir() or argv[0].lower().endswith("dirttown.exe")):
            argv = ["update","--open","--game",*argv]
        main(argv,review if desktop=="2" else None)
    except KeyboardInterrupt:
        sys.exit(130)
    except (ValueError,KeyError,OSError,TypeError,struct.error,EOFError) as exc:
        sys.exit(f"Update Analyzer: {exc}")

