"""Build a review queue. Human decisions are local annotations, never runtime proof."""
from collections import Counter,defaultdict
import hashlib
import os
from pathlib import Path
import tempfile

from game_files import digest
import project_inputs
from query_store import encode,section
import update_scan as scan


def fingerprint(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def share(summary):
    allowed=("assets","fields","models","scripts","shaders","functions","operands","watch","overrides","source")
    def numeric(value):
        return value if type(value)==int and 0<=value<10**10 else None
    def build(data):
        value=str((data or {}).get("build",""))
        return value if value.isascii() and value.isdigit() and len(value)<=10 else None
    return dict(baseline=build(summary["baseline"]),target=build(summary["target"]),
                counts={k:numeric(summary["counts"].get(k)) for k in allowed},
                warnings=len(summary["warnings"]),verification="unverified")


def coverage(args,summary,evidence,current):
    def stage(expected,count):
        return "skipped" if not expected else "read" if len(expected)==count else "partial" if count else "unavailable"
    scopes=dict(pack="read" if current["pack"] else "unavailable",
                executable="skipped" if args.assets_only else "read" if current["image"] else "unavailable",
                captures=stage(args.capture,summary["captures"]),logs=stage(args.log,len(evidence["logs"])),
                dumps=stage(args.dump,len(evidence["dumps"])),
                loader_lookup="skipped" if not args.check_loader else "read" if summary["loader"].get("latest") else "unavailable")
    if any(log["revision"]=="mismatch" for log in evidence["logs"]):
        scopes["logs"]="conflict"
    if evidence["session"]["excluded"]:
        scopes["captures"]="excluded or partial"
    if current["warnings"] and scopes["pack"]=="read":
        scopes["inventory_warnings"]=len(current["warnings"])
    counts=summary["counts"]
    return dict(inputs=scopes,inventory="full" if summary["complete"] else "assets only"
                if args.assets_only and not current["warnings"] else "partial",
                comparison="skipped" if not summary["baseline"] else "hashes only" if summary["comparison"]=="bundled hashes"
                else "full" if "functions" in counts and "assets" in counts else "assets only" if "assets" in counts
                else "code only" if "functions" in counts else "unavailable",
                verification="unverified")


def build(summary,changes,graph,project):
    rows=[]
    by_key=defaultdict(list)
    for i,row in enumerate(changes.get("source",[])):
        by_key[row["subject"]].append(dict(row,evidence_id=f"source/{i}"))
    uses={dep.get("watch",dep["id"]):dep for dep in project.get("dependencies",[])}
    def add(feature,kind,severity,reason,check,evidence,sites=(),**extra):
        def priority(r):
            path=Path(r["file"])
            version=(summary.get("baseline") or {}).get("build")
            return (r["role"]=="comment",path.suffix in (".h",".hpp") and str(version) not in path.name,
                    r["role"] not in ("possible read","possible write"),r["file"],r["line"])
        sites=sorted(sites,key=priority)
        rows.append(dict(id=fingerprint([feature,kind,evidence])[:12],feature=feature,kind=kind,
                         severity=severity,reason=reason,check=check,evidence_id=evidence,
                         sources=sites[:6],source_count=len(sites),**extra))
    for i,warning in enumerate(summary["warnings"]):
        add("inputs","input","blocker",warning,"Resolve the warning or document which conclusions are unavailable.",f"warning/{i}")
    if not summary["baseline"]:
        add("baseline","comparison","blocker","Inventory only","Compare against the last working game or full scan.","summary/comparison")
    elif summary["comparison"]=="bundled hashes":
        add("baseline","comparison","review","Hash-only baseline","Supply a full previous scan before reviewing code or override values.","summary/comparison")
    loader=summary["loader"]
    if project.get("loader") or loader["installed"]:
        claimed=loader["installed_claim"]
        supported=claimed["support"]!="unknown" and "mismatch" not in (loader.get("sdk_check"),loader.get("version_check"))
        add("loader","loader","review" if supported else "blocker",
            loader["identity"]+" / "+claimed["support"],
            "Check the installed DLL digest, supported build and SDK. Test startup, a loaded site and multiplayer separately.",
            "loader/0",loader=claimed)
    watched=set()
    for i,row in enumerate(changes.get("watch",[])):
        name=row["name"]
        watched.add(name)
        dep=uses.get(name,{})
        sites=list(by_key[name])
        if dep.get("id") and dep["id"]!=name:
            sites+=by_key[dep["id"]]
        problems=[]
        if dep.get("width") and dep["width"]!=row.get("width"):
            problems.append("expected width missing or changed")
        if dep.get("stride"):
            before=row.get("previous_access",{}).get("stride_candidates",[])
            after=row.get("current_access",{}).get("stride_candidates",[])
            if dep["stride"] in before and dep["stride"] not in after:
                problems.append("declared stride disappeared near this access")
            elif dep["stride"] not in after:
                problems.append("declared stride needs independent confirmation")
        if dep.get("arguments") and row.get("current_abi"):
            registers={"rcx":1,"rdx":2,"r8":3,"r9":4,"xmm0":1,"xmm1":2,"xmm2":3,"xmm3":4}
            if any(registers[r]>len(dep["arguments"]) for r in row["current_abi"]["entry_reads"]):
                problems.append("observed register beyond declared parameter list")
        if row.get("abi_evidence")=="entry inputs changed":
            problems.append("entry inputs changed")
        if row.get("layout_changes"):
            problems.append("inspect "+", ".join(row["layout_changes"]))
        missing=row["status"] in ("unresolved","possible inlining","value only")
        if dep.get("kind")=="routine" and row["status"]=="interior lead":
            problems.append("interior address is not a routine entry")
        add(dep.get("id",name),"native","blocker" if missing or problems else "review",
            row.get("reason",row["status"]),row["check"],f"watch/{i}",sites,
            observation=row,contract=dep,conflicts=problems,confidence="unresolved" if missing else "candidate")
    for name,dep in uses.items():
        if name in watched:
            continue
        sites=by_key[dep["id"]]
        native=dep["kind"] in ("routine","operand","array")
        fields=[f"fields/{i}" for i,d in enumerate(changes.get("fields",[]))
                if (not dep.get("asset") or dep["asset"]==d["asset"]) and
                dep.get("field") and dep["field"]==".".join(map(str,d["path"]))]
        add(dep["id"],"dependency","blocker" if native or not any(s["role"]!="comment" for s in sites) else "review",
            "Missing native watch" if native else "Declared dependency",
            dep.get("test","Trace the declaration to its consumers and exercise the affected operation."),
            "dependency/"+dep["id"],sites,contract=dep,field_changes=fields,
            values=[changes["fields"][int(s.split("/")[-1])] for s in fields[:3]])
    for i,row in enumerate(changes.get("overrides",[])):
        add(row["asset"],"override","review",row["review"],"Reapply intended edits to the new default and rescan the package.",
            f"overrides/{i}",observation=row)
    for key in ("conflicts","duplicate_ids"):
        for i,name in enumerate(graph[key]):
            add(name,key,"review","Multiple providers","Confirm the intended provider and actual load order.",f"{key}/{i}")
    for subject,sites in by_key.items():
        if subject in watched or any(dep["id"]==subject for dep in uses.values()):
            continue
        if all(s["role"]=="comment" for s in sites):
            continue
        add(subject,"source","review","Literal match. Inspect the actual reader.",
            "Check build selection, owners and consumers. Retest the affected operation.",sites[0]["evidence_id"],sites)
    rows.sort(key=lambda r:(r["severity"]!="blocker",r["kind"],r["feature"]))
    for i,row in enumerate(rows,1):
        row["number"]=i
    return rows


def save(folder,summary,tasks,fingerprints,roots):
    scan.write(folder/"tasks.json",dict(schema="dirttown.tasks/1",report=summary["report_id"],tasks=tasks,
               sources=fingerprints,roots=list(map(str,roots))))


def progress(folder,summary):
    file=folder/"progress.json"
    state=scan.load(file) if file.exists() else dict(schema="dirttown.progress/1",report=summary["report_id"],records={})
    if state.get("report")!=summary["report_id"]:
        raise ValueError("Progress belongs to a different report")
    return state


def review(folder,args):
    summary=scan.load(folder/"summary.json")
    data=scan.load(folder/"tasks.json")
    state=progress(folder,summary)
    if summary["report_id"]!=data["report"]:
        raise ValueError("Task list belongs to a different report")
    records=state["records"]
    context=dict(report=summary["report_id"],target=summary["target"],baseline=summary["baseline"],
                 project=summary["project"],coverage=summary["coverage"])
    if args.command=="status":
        yield dict(context,sections=summary["sections"],warnings=summary["warnings"],watch=summary["watch_status"],
                   decisions=Counter(records.get(t["id"],{}).get("outcome","open") for t in data["tasks"]))
        return
    if args.command=="verify":
        inputs=project_inputs.fingerprints([Path(p) for p in data["roots"]])
        changed=sorted(k for k in inputs.keys()|data["sources"].keys() if inputs.get(k)!=data["sources"].get(k))
    for t in data["tasks"]:
        key=t["id"]
        if args.task and args.task not in (key,str(t["number"])):
            continue
        record=records.get(key,{})
        if args.command=="next" and record.get("outcome") in ("deferred","reviewed"):
            continue
        if args.command=="verify":
            if args.outcome and not args.offset:
                if not args.note or not args.note.strip():
                    raise ValueError("Supply --note describing the decision and evidence")
                if args.outcome=="reviewed" and (changed or t["severity"]=="blocker"):
                    raise ValueError("A changed source or blocker requires a rescan or explicit deferral")
                record=dict(outcome=args.outcome,note=args.note,
                            evidence_sha256=digest(args.evidence) if args.evidence else None)
                records[key]=record
                with tempfile.NamedTemporaryFile(dir=folder,delete=False,mode="w",encoding="utf8") as f:
                    f.write(encode(state))
                os.replace(f.name,folder/"progress.json")
            context.update(source_edits=changed,rescan_required=bool(changed))
        yield dict(context,task=t,decision=record or {"outcome":"open"})
        return
    if args.task:
        raise ValueError("Unknown task ID or number")
    yield dict(context,queue="no open tasks",deferred=sum(r["outcome"]=="deferred" for r in records.values()),
               verification="unverified")


def history(folder,query):
    for path in sorted(folder.glob("scan-*/summary.json")):
        s=scan.load(path)
        if "watch" not in s.get("counts",{}):
            continue
        for row in section(path.parent,"watch"):
            if not query or query.casefold() in row["name"].casefold():
                yield dict(report=path.parent.name,baseline=s["baseline"],target=s["target"],
                           observation=row,project=s.get("project"))


def score(folder,truth):
    s=scan.load(folder/"summary.json")
    expected=scan.load(truth)
    if (expected.get("schema")!="dirttown.truth/1" or expected["baseline"]!=(s["baseline"] or {}).get("sha256")
            or expected["target"]!=s["target"]["sha256"]):
        raise ValueError("Benchmark needs the exact baseline and target hashes")
    sites=expected["sites"]
    counts=defaultdict(Counter)
    actual={r["name"]:r for r in section(folder,"watch")}
    for key,site in sites.items():
        row=actual.get(key,{})
        field=site.get("value") is not None
        group="routine" if not field else "unchanged" if site.get("old")==site["value"] else "changed"
        if not row:
            status="missing"
        elif row["previous"]!=site["previous"]:
            raise ValueError("Watch and reference previous address differ for "+key)
        elif row.get("target"):
            status="exact" if row["target"]==site["target"] and (not field or
                    (row.get("new"),row.get("width"))==(site["value"],site["width"])) else "different"
        elif row.get("new") is not None:
            status="value only" if row["new"]==site.get("value") else "different value"
        else:
            status="unresolved"
        counts[group][status]+=1
    yield dict(counts=counts,unscored=len(actual.keys()-sites.keys()),basis="static profile agreement")
