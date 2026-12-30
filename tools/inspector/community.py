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
from contextlib import redirect_stdout
import sqlite3

HERE = Path(__file__).resolve().parent
FROZEN = getattr(sys,"frozen",False)
if not FROZEN:
    sys.path.insert(0,str(HERE.parent))

from asset_graph import search
import instruction_alignment as alignment
import build_evidence
import project_inputs
import query_store
import review_tasks
import watch_evidence
import executable_map
from game_files import DEFAULT_GAME
import reference_data
import update_scan as scan

VERSION = "1.4.1"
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


def dashboard(folder,summary,changes,index,evidence,current,tasks=None):
    views = {k:v for k,v in changes.items() if v}
    if tasks:
        views={"review tasks":tasks,**views}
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
    path = args.baseline or scan.history(args.out.resolve(),ident,args.same_branch,args.builds)
    if path:
        return path,None,"accepted" if args.accepted else "explicit" if args.baseline else "previous different scan"
    bundled = DATA/"compact.json.gz" if FROZEN else HERE.parents[1]/"build/compact.json.gz"
    if ident["build"] and bundled.exists():
        earlier = [x for x in scan.load(bundled) if int(x["identity"]["build"])<int(ident["build"])]
        if args.same_branch:
            for item in earlier:
                build_evidence.apply_identity(item["identity"],args.builds,[])
            earlier=[x for x in earlier if ident.get("branch") and x["identity"]["branch"]==ident["branch"]]
        if earlier:
            return None,max(earlier,key=lambda x:int(x["identity"]["build"])),"bundled hashes"
    return None,None,"inventory only"


def run(args,review=None):
    project=project_inputs.read_project(args)
    args.builds,releases=build_evidence.catalog(DATA,args.catalog)
    if args.accepted:
        args.baseline=args.accepted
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
    mods,sources=project_inputs.split_inputs(mods,args.source)
    if any(not p.is_dir() for p in sources):
        raise ValueError("Each source must be an existing directory")
    protected = [game,DEFAULT_GAME,*mods,*sources,Path(os.environ.get("APPDATA",Path.home()))/"Dirt Town"]
    if args.baseline:
        protected.append(args.baseline if args.baseline.is_dir() else args.baseline.parent)
    validate_output(args.out,protected)
    print("Reading game fingerprints",flush=True)
    current = None if review else scan.snapshot(game,args.build_id,args.assets_only)
    ident = scan.fingerprint(game,args.build_id) if review else current["identity"]
    expected=ident.copy()
    warnings = []
    build_evidence.apply_identity(ident,args.builds,warnings)
    path,ref,mode = choose_baseline(args,ident)
    base = previous_game = None
    previous = ref["identity"] if ref else None
    if path:
        print("Reading previous build",flush=True)
        if review and path.is_dir() and any((path/f).is_file() for f in ("data.pack","dirttown.exe")):
            previous_game = path
            previous = scan.fingerprint(path)
        else:
            base = scan.prior(path,args.assets_only)
            previous = base["identity"]
    if previous:
        expected_previous=previous.copy()
        build_evidence.apply_identity(previous,args.builds,warnings)
        if args.same_branch and (not ident.get("branch") or previous.get("branch")!=ident.get("branch")):
            raise ValueError("A same-branch comparison requires two matching known branches")
        if ident.get("branch") and previous.get("branch") and previous["branch"]!=ident["branch"]:
            warnings.append("Cross-branch comparison. Confirm the selected baseline is intentional.")
    loader = scan.inspect_loader(game,ident,args.check_loader,warnings)
    build_evidence.loader_evidence(loader,releases,ident,project.get("loader"),warnings)
    if review:
        if requests and (requests["sha256"].lower()!=previous.get("sha256") or (base and not base["image"])):
            raise ValueError("Watch list requires the matching full previous executable.")
        review(dict(game=str(game),target=ident,baseline=previous,comparison=mode,
                    source=str(path.resolve()) if path else None,loader=loader,warnings=warnings,
                    mods=len(mods),partial=bool(base and not base["image"])))
        current = scan.snapshot(game,args.build_id,args.assets_only,expected=expected)
        current["identity"]=ident
        if previous_game:
            base = scan.snapshot(previous_game,fast=args.assets_only,expected=expected_previous)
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
    if (base and base["pack"] and current["pack"] and
            bool(base["pack"].get("shaders"))!=bool(current["pack"].get("shaders"))):
        warnings.append("Loose shader files available on one side only. Compare complete game folders.")
    if requests:
        results = list(watch_evidence.describe(base["image"],current["image"],changes,requests["addresses"]))
        changes = {"watch":results,**changes}
    if ref:
        changes = reference_data.compare_reference(ref,current,index,mods)
    warnings.extend(index["warnings"])
    roots=list(dict.fromkeys(sources+mods))
    fingerprints=project_inputs.inspect_sources(changes,roots,previous,project,
        requests["addresses"] if requests else {},loader,warnings)
    print("Checking optional evidence",flush=True)
    evidence = scan.evidence(args,game,ident,warnings)
    methods = Counter(r["method"] for r in changes.get("functions",[]))
    summary = dict(schema="dirttown.report/1",version=VERSION,target=ident,baseline=previous,comparison=mode,
                   project=dict(name=project.get("name"),revision=project.get("revision"),
                                source_sha256=review_tasks.fingerprint(fingerprints),
                                manifest_sha256=project.get("manifest_sha256")),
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
    summary["coverage"]=review_tasks.coverage(args,summary,evidence,current)
    tasks=review_tasks.build(summary,changes,index,project)
    summary["report_id"]=review_tasks.fingerprint([summary,tasks])
    folder = destination(args.out,protected)
    scan.write(folder/scan.SNAPSHOT,current)
    review_tasks.save(folder,summary,tasks,fingerprints,roots)
    summary["sections"]=query_store.index(folder,changes,index,evidence,tasks,loader)
    scan.write(folder/"changes.json",changes)
    scan.write(folder/"index.json",index)
    scan.write(folder/"evidence.json",evidence)
    dashboard(folder,summary,changes,index,evidence,current,tasks)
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
        for row in query_store.section(folder,args.kind):
            if query_store.matches(row,args):
                yield row
    elif args.command in ("next","explain","verify","status"):
        yield from review_tasks.review(folder,args)
    elif args.command=="history":
        yield from review_tasks.history(folder,args.query)
    elif args.command=="benchmark":
        yield from review_tasks.score(folder,args.truth)
    elif args.command=="share":
        yield review_tasks.share(scan.load(folder/"summary.json"))
    elif args.command=="timeline":
        for file in sorted(folder.glob("scan-*/summary.json")):
            summary = scan.load(file)
            yield dict(report=file.parent.name,build=summary["target"]["build"],baseline=summary["baseline"],
                       target=summary["target"],coverage=summary.get("coverage"),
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


class Parser(argparse.ArgumentParser):
    def error(self,message):
        raise ValueError(message)


def main(argv=None,review=None):
    parser = Parser(description=__doc__)
    parser.add_argument("--version",action="version",version=VERSION)
    commands = parser.add_subparsers(dest="command",required=True)
    p = commands.add_parser("update",help="Inventory the game and compare with a previous build")
    p.add_argument("--game",type=Path,help="Dirt Town folder or executable. Defaults to Steam discovery.")
    p.add_argument("--out",type=Path,default=DEFAULT_OUT,help="Reports folder (default: Reports beside the analyzer)")
    p.add_argument("--build-id",help="Steam build for an unrecognized extracted copy")
    base = p.add_mutually_exclusive_group()
    base.add_argument("--baseline",type=Path,help="Previous game, scan folder, or snapshot.json.gz")
    base.add_argument("--accepted",type=Path,help="Explicit last accepted game or snapshot")
    p.add_argument("--same-branch",action="store_true",help="Require a known matching baseline branch")
    p.add_argument("--project",type=Path,help="Source root or update-project.json manifest")
    p.add_argument("--catalog",type=Path,help="Offline game pins and loader claims")
    p.add_argument("--source",type=Path,action="append",default=[],help="Source-only folder, repeatable")
    p.add_argument("--json",action="store_true",help="Print just the result as JSON, progress on stderr")
    base.add_argument("--inventory",action="store_true",help="Skip comparisons")
    p.add_argument("--watch",type=Path,help="JSON baseline sha256 and named previous RVAs. Requires --baseline.")
    p.add_argument("--assets-only",action="store_true",help="Skip x64 analysis")
    p.add_argument("--installed-mods",action="store_true",help="Include game/mods folders")
    for option in ("mod","capture","log","dump"):
        p.add_argument("--"+option,type=Path,action="append",default=[],help="Optional local input, repeatable")
    p.add_argument("--check-loader",action="store_true",help="Look up the latest loader release on GitHub")
    p.add_argument("--open",action="store_true",help="Open the offline HTML report")
    practice=commands.add_parser("practice",help="Create a game-free update exercise in a new folder")
    practice.add_argument("--out",type=Path,required=True)
    for name,helptext in (("brief","Page through change evidence"),("search","Search definitions and links"),
                          ("next","First open task for a saved scan"),("explain","Inspect a task by ID or number"),
                          ("verify","Check for edits and optionally record a review decision"),
                          ("status","Coverage, sections, warnings and review progress"),
                          ("history","Compare watched sites across saved reports"),
                          ("benchmark","Score watch results against an independent profile"),
                          ("share","Redacted counts only, without paths, logs or source"),
                          ("config","Find target config fields"),("routine","Trace a target RVA, calls and operands"),
                          ("timeline","List saved comparisons in a Reports root")):
        q = commands.add_parser(name,help=helptext)
        q.add_argument("--index",type=Path,required=name not in ("timeline","history","next","status","explain","verify"))
        q.add_argument("--limit",type=int,default=8)
        q.add_argument("--offset","--cursor",type=int,default=0)
        q.add_argument("--max-bytes",type=int,default=8192)
        q.add_argument("--json",action="store_true",help="Use JSON errors too")
        if name=="brief":
            q.add_argument("--kind",help="Section name from status, e.g. tasks, source, watch, fields, logs or conflicts")
            q.add_argument("--query")
            for key in ("status","severity","role","asset","method","feature"):
                q.add_argument("--"+key)
        elif name in ("next","verify","explain","status"):
            q.add_argument("--task",required=name in ("verify","explain"))
            if name=="verify":
                q.add_argument("--outcome",choices=("deferred","reviewed","failed","open"))
                q.add_argument("--note")
                q.add_argument("--evidence",type=Path)
        elif name=="history":
            q.add_argument("--query")
        elif name=="benchmark":
            q.add_argument("--truth",type=Path,required=True)
        elif name in ("search","routine","config"):
            q.add_argument("rva" if name=="routine" else "query")
    args = parser.parse_args(argv)
    if args.command=="practice":
        from practice import create
        print(query_store.encode(create(args.out)))
        return
    if args.command=="update":
        if args.json:
            with redirect_stdout(sys.stderr):
                result=run(args,review)
            print(query_store.encode(dict(schema="dirttown.scan/1",report=str(result))))
            return result
        return run(args,review)
    if not args.index:
        args.index=DEFAULT_OUT
        if args.command not in ("timeline","history"):
            reports=sorted(DEFAULT_OUT.glob("scan-*/tasks.json"))
            if len(reports)!=1:
                raise ValueError("Specify --index with one report directory. Use timeline to list reports.")
            args.index=reports[0].parent
    print(query_store.encode(query_store.page(rows(args),args)))


def cli(argv,review=None):
    try:
        return main(argv,review)
    except (ValueError,KeyError,OSError,TypeError,struct.error,EOFError,sqlite3.Error,AttributeError,IndexError) as exc:
        if "--json" in argv:
            print(query_store.encode(dict(schema="dirttown.error/1",error=type(exc).__name__,message=str(exc)[:500])))
            raise SystemExit(2)
        raise SystemExit(f"Update Analyzer: {exc}")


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
        elif argv[0] not in ("update","brief","search","routine","config","timeline","status","next","verify","explain","share","history","practice","benchmark") and (Path(argv[0]).is_dir() or argv[0].lower().endswith("dirttown.exe")):
            argv = ["update","--open","--game",*argv]
        cli(argv,review if desktop=="2" else None)
    except KeyboardInterrupt:
        sys.exit(130)
    except (ValueError,KeyError,OSError,TypeError,struct.error,EOFError) as exc:
        sys.exit(f"Update Analyzer: {exc}")

