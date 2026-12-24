"""Turn two consecutive, game-only comparisons into standalone public HTML examples."""
import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
# Include only the evidence a reader needs to follow a change. Never copy an
# existing dashboard, watch list, executable strings or whole snapshot.
COLUMNS = {
    "fields": "asset path change old new",
    "assets": "asset change old new old_bytes new_bytes",
    "models": "asset path change old new",
    "impact": "side asset consumer via provider file",
    "sections": "name change old new",
    "symbols": "name change old new",
    "functions": "previous target method moved old_size size",
    "operands": "previous_function function previous_operand operand kind previous_width width old new method alignment support possible_owner member owner_operand access",
    "patterns": "kind old new count functions",
    "unpaired": "rva size",
}
IDENTITY = ("build","revision","sha256","pack_sha256")


def identity(info):
    fields = {key:info[key] for key in IDENTITY}
    if not re.fullmatch(r"[0-9]+",str(fields["build"])) or not all(
            re.fullmatch("[0-9a-f]{64}",str(fields[k])) for k in ("sha256","pack_sha256")):
        raise ValueError("Expected identified game builds with executable and pack hashes")
    return fields


def public_data(summary,changes):
    if (not summary.get("complete") or summary["comparison"]!="explicit" or summary["warnings"]
            or summary["mods"] or summary["captures"] or summary.get("watch_status")
            or any(changes.get(k) for k in ("watch","source","overrides"))):
        raise ValueError("Use a full, clean, explicit game comparison without mods or watches")
    if any(r["provider"]!="game" for r in changes.get("impact",[])):
        raise ValueError("Unexpected mod provider")
    public = {k:summary[k] for k in ("version","assets","routines","mods","conflicts","captures","warnings")}
    public.update(baseline=identity(summary["baseline"]),target=identity(summary["target"]),
                  comparison="a historical game-only scan")
    views = {}
    for name,columns in COLUMNS.items():
        keys = columns.split()
        if changes.get(name):
            views[name] = [{k:r[k] for k in keys if k in r} for r in changes[name]]
    public["counts"] = {name:len(views.get(name,[])) for name in COLUMNS}
    public["other_change_counts"] = {k:len(changes.get(k,[])) for k in ("translations","strings","scripts","shaders")}
    views["build details"] = [public]
    return dict(summary=public,views=views)


def render(data,template):
    payload = json.dumps(data,ensure_ascii=True,separators=(",",":"),allow_nan=False).replace("<","\\u003c")
    if re.search(r'(?i)[a-z]:[\\/]|\\\\|file:|/users/|/home/|appdata|dirtylib|dirtytools',payload):
        raise ValueError("Unexpected local or project-specific reference in public data")
    return (template.replace("Dirt Town &nbsp; / &nbsp; Update Analyzer",
                             "Dirt Town &nbsp; / &nbsp; Example report &nbsp; / &nbsp; Staging 4")
            .replace("set('note',note);","set('note',note+' Search Fields for air_lean_back_dps2. "
                     "This example omits raw game text, local paths and session data.');")
            .replace("__PAYLOAD__",payload))


def generate(folders):
    template = (ROOT/"tools/inspector/report.html").read_text(encoding="utf8")
    previous = None
    reports = {}
    for folder in folders:
        summary = json.loads((folder/"summary.json").read_text(encoding="utf8"))
        changes = json.loads((folder/"changes.json").read_text(encoding="utf8"))
        data = public_data(summary,changes)
        baseline,target = (data["summary"][k] for k in ("baseline","target"))
        if previous and previous!=baseline:
            raise ValueError("The middle build must match across both comparisons")
        if int(target["build"])<=int(baseline["build"]):
            raise ValueError("Choose comparisons in chronological order")
        previous = target
        name = f'staging4-{baseline["build"]}-to-{target["build"]}.html'
        reports[name] = render(data,template)
        del data,changes
    out = ROOT/"ExampleReports"
    out.mkdir(exist_ok=True)
    for name,html in reports.items():
        (out/name).write_text(html,encoding="utf8")
        print(out/name)


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folders",nargs=2,type=Path,help="Older then newer scan folder")
    generate(cli.parse_args().folders)
