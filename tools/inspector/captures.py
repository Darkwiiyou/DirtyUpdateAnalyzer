"""Validate F8 evidence separately from static compatibility."""
from datetime import datetime
import csv
import math
import re
import struct
import zipfile

from game_files import capture, digest, log_identity, member


def control_evidence(state, avatar, slots):
    """Require agreement between the avatar and its named machine records."""
    selected = {avatar.get("walker"), avatar.get("active_machine")}
    records = {}
    slot = None
    for line in state.splitlines():
        if line.startswith("["):
            match = re.fullmatch(r"\[machine (\d+) ([\w.-]+)\]", line)
            slot = match[1] if match and match[1] in selected else None
            if slot is not None:
                records[slot] = {"name": match[2]}
        elif slot is not None:
            key, _, value = line.partition(" ")
            if key in ("class", "seated", "stowed", "drivable", "owner", "position", "velocity", "yaw"):
                records[slot][key] = value.strip()
    walker_id, active_id = avatar.get("walker"), avatar.get("active_machine")
    walker, active = records.get(walker_id, {}), records.get(active_id, {})
    verdict = "unconfirmed"
    if (walker.get("class") == "walker" and active and slots.get(active_id) == active["name"]
            and avatar.get("seat") == active["name"] and active.get("seated") == "1"
            and active.get("stowed") == "0"):
        if walker_id == active_id and avatar.get("state") == "on_foot" and avatar.get("riding") == "-1":
            verdict = "on_foot"
        elif (walker_id != active_id and avatar.get("state") == "seated" and
              active.get("drivable") == "1" and walker.get("stowed") == "1" and walker.get("seated") == "0"):
            verdict = "seated"
    return {"scenario": verdict, "walker": walker_id, "active": active_id, "records": records}


def walker_trace(raw, avatar, control):
    """The last blackbox sample has a local index, not the world tick."""
    if control["scenario"] != "on_foot":
        return {"status": "inapplicable or unconfirmed control"}
    sample = None
    for sample in csv.DictReader(raw.splitlines(), delimiter="\t"):
        pass
    if not sample:
        return {"status": "missing"}
    record = control["records"][control["walker"]]
    try:
        errors = {}
        for key, axes in (("position", ("x","y","z")), ("velocity", ("vx","vy","vz"))):
            av = tuple(float(v) for v in avatar[key].split())
            machine = tuple(float(v) for v in record[key].split())
            if len(av) != 3 or len(machine) != 3:
                raise ValueError("Expected three components")
            if not all(math.isfinite(v) for v in (*av,*machine,*(float(sample[c]) for c in axes))):
                raise ValueError("Nonfinite vector")
            errors[key] = max(max(abs(a - m), abs(a - float(sample[c])))
                              for a,m,c in zip(av,machine,axes))
        heading = math.degrees(float(sample["heading"]))
        def angle_error(x):
            return abs((x + 180) % 360 - 180)
        errors["heading_deg"] = max(angle_error(heading-float(record["yaw"])),
                                    angle_error(heading+float(avatar["facing"])+180))
        if not all(math.isfinite(x) for x in errors.values()):
            raise ValueError("Invalid measurement")
        passed = errors["position"] <= 0.0006 and errors["velocity"] <= 0.0006 and errors["heading_deg"] <= 0.011
        return {"status": "agree" if passed else "disagree", "sample_index": int(sample["tick"]),
                "max_errors": errors}
    except (TypeError, ValueError, KeyError):
        return {"status": "missing or invalid measurement"}


def ground_probes(log, tick):
    # A later F8 log includes earlier marks, sometimes on another site.
    pending, completed, result = [], [], []
    for line in log.splitlines():
        match = re.match(r"ground probe \(dump\): block \((\d+), (\d+)\) slot (\d+): surface at its centre mirror ([-.\d]+), direct ([-.\d]+) \((\d+) of 1024 cells differ\), gather ([-.\d]+) \((\d+) differ\)", line)
        if match:
            x,z,slot,mirror,direct,diff,gather,gdiff = match.groups()
            pending.append({"block": [int(x),int(z)], "slot": int(slot), "direct_m":float(direct),
                            "render_paths_agree": float(mirror)==float(direct)==float(gather) and int(diff)==int(gdiff)==0})
        elif line.startswith("mark: step groundProbe "):
            completed, pending = pending, []
        elif line.startswith("state -> "):
            if re.search(rf"_t{tick}[/\\]state\.txt\s*$",line):
                result = completed
            pending, completed = [], []
    return result


def overlay(z):
    if "ground.overlay" not in z.namelist():
        return None
    with z.open("ground.overlay") as f:
        head=f.read(109)
        if len(head)!=109 or head[:8]!=b"DIGOVRLY" or struct.unpack_from("<I",head,8)[0]!=36:
            return None
        count,=struct.unpack_from("<I",head,105)
        if not 0<count<=256:
            return None
        names=[]
        for _ in range(count):
            length=f.read(1)
            if not length or not length[0]:
                return None
            raw=f.read(length[0])
            if len(raw)!=length[0] or not re.fullmatch(rb"[a-zA-Z0-9_.-]+",raw):
                return None
            names.append(raw.decode("ascii"))
        return names if len(set(names))==len(names) else None


def read_mark(path):
    with zipfile.ZipFile(path) as z:
        ident=log_identity(z)
        m=capture(z,ident)
        with z.open("dirttown.log") as log:
            run=re.search(rb"run\.(\d{8}-\d{6})\.(\d+)\.log",log.read(32768))
        runtime=member(z,"runtime.txt") if "runtime.txt" in z.namelist() else ""
        wall=re.search(r"\butc (\S+Z)",runtime)
        uptime=re.search(r"(?m)^uptime_s ([\d.]+)",runtime)
        state=member(z,"state.txt") if "state.txt" in z.namelist() else ""
        site=re.search(r"(?m)^site ([^\r\n]+)",state)
        m.update(file=path.name,sha256=digest(path),pid=int(run[2]) if run else None,
                 run=run[0].decode() if run else None,site=re.split(r"[/\\]",site[1])[-1] if site else None,
                 epoch=datetime.fromisoformat(wall[1]).timestamp() if wall else None,
                 uptime_s=float(uptime[1]) if uptime else None,
                 tick=int(m["world"]["tick"]) if "tick" in m["world"] else None,
                 grid=[int(x) for x in m["world"].get("map","").split()],materials=overlay(z))
        m["capture_checks"]={}
        checks=m["capture_checks"]
        a=m["observations"].get("avatar",{})
        control=control_evidence(state, a, m["machine_slots"])
        checks["control"]=control
        net=m["observations"].get("net",{})
        player=m["world"].get("player")
        records=control["records"]
        checks["local_player"]={"world":player,"network":net.get("player"),"hosting":net.get("hosting"),
                                "walker_owner":records.get(control["walker"],{}).get("owner"),
                                "active_owner":records.get(control["active"],{}).get("owner")}
        checks["walker_trace"]=walker_trace(member(z,"blackbox.txt"),a,control) if "blackbox.txt" in z.namelist() else {"status":"missing"}
        checks["ground_probes"]=ground_probes(member(z,"dirttown.log"), m["tick"])
        cam=m["observations"].get("camera",{})
        checks["active_machine_name"]=m["machine_slots"].get(a.get("active_machine"))
        checks["occupied_count_agrees"]=(len(m["machine_slots"])==int(m["world"]["machines"])
                                         if "machines" in m["world"] else None)
        checks["material_names_agree"]=(set(m["materials"])==set(m["material_volume_keys"])
                                         if m["materials"] and m["material_volume_keys"] else None)
        checks["camera_direction_max_error"]=None
        if all(k in cam for k in ("yaw_deg","pitch_deg","forward")):
            y,p=map(math.radians,(float(cam["yaw_deg"]),float(cam["pitch_deg"])))
            fwd=list(map(float,cam["forward"].split()))
            if len(fwd)==3:
                expected=(math.sin(y)*math.cos(p),math.sin(p),-math.cos(y)*math.cos(p))
                checks["camera_direction_max_error"]=max(abs(v-w) for v,w in zip(expected,fwd))
        return m


def dependency_checks(marks, seat_changes):
    evidence = {}
    def record(key, tick, values, remaining):
        row = evidence.setdefault(key, {"scope":"game-exported observations", "native_verified":False,
                                        "observations":[], "remaining":remaining})
        row["observations"].append({"tick":tick, **values})
    for m in marks:
        c=m.get("capture_checks",{})
        p=c.get("local_player",{})
        control=c.get("control",{})
        net=m["observations"].get("net",{})
        if control.get("scenario") in ("on_foot","seated") and p.get("world") is not None:
            record("local_player",m["tick"],p,"Identify the native local-player field and replay it for both player indices.")
            record("controlled",m["tick"],{"walker":control["walker"],"active":control["active"],"state":control["scenario"]},
                   "Read the active slot independently in the same state.")
        if net.get("active")=="1" and net.get("hosting") in ("1","0"):
            record("guest",m["tick"],{"hosting":net["hosting"],"players":net.get("players"),"player":net.get("player")},
                   "Validate authority lifetime for the native host/guest fields.")
        trace=c.get("walker_trace",{})
        if trace.get("max_errors"):
            record("walker.control",m["tick"],trace,"Independently identify native walker pose and heading and compare with the F8 sample.")
        err=c.get("camera_direction_max_error")
        if err is not None:
            record("camera.frame",m["tick"],{"direction_max_error":err,"state":control.get("scenario")},
                   "Compare an independent eye/forward/FOV reading on the same frame.")
    for change in seat_changes:
        record("w_seat",change["ticks"][-1],change,"Identify and validate the native fallback seat field. The exported riding value alone does not identify the driver.")
    return evidence


def validate(marks,game):
    accepted,excluded=[],[]
    for m in marks:
        ident=m["identity"]
        if not game["build"] or ident.get("build")!=game["build"] or (game["revision"] and ident.get("revision")!=game["revision"]):
            excluded.append({"file":m["file"],"reason":"Steam build or embedded revision unmatched"})
        else:
            accepted.append(m)
    accepted.sort(key=lambda m:(m["epoch"] or 0,m["tick"] or 0))
    transitions=[]
    seat_transitions=[]
    runs={}
    for m in accepted:
        old=runs.get(m["run"])
        if (old and m["run"] and old["site"] and m["site"]==old["site"]
                and old["world"].get("site_version")==m["world"].get("site_version")
                and old["tick"] is not None and m["tick"] is not None and m["tick"]>old["tick"]):
            prev=old.get("capture_checks",{}).get("control",{})
            curr=m.get("capture_checks",{}).get("control",{})
            if ({prev.get("scenario"),curr.get("scenario")}=={"on_foot","seated"} and
                    prev.get("walker") is not None and prev["walker"]==curr.get("walker") and
                    old["world"].get("player") is not None and old["world"]["player"]==m["world"].get("player")):
                seat_transitions.append({"site":m["site"],"ticks":[old["tick"],m["tick"]],
                                         "player":m["world"]["player"],"walker":curr["walker"],
                                         "states":[prev["scenario"],curr["scenario"]],
                                         "active_slots":[prev["active"],curr["active"]]})
        if old and m["run"] and m["site"] and old["site"] and (m["site"],m["world"].get("site_version"))!=(old["site"],old["world"].get("site_version")):
            moves={}
            if old["materials"] and m["materials"]:
                for name in sorted(set(old["materials"])|set(m["materials"])):
                    a=old["materials"].index(name) if name in old["materials"] else None
                    b=m["materials"].index(name) if name in m["materials"] else None
                    if a!=b:
                        moves[name]=[a,b]
            transitions.append({"from":old["site"],"to":m["site"],"ticks":[old["tick"],m["tick"]],
                                "material_changes":moves,"material_order_available":bool(old["materials"] and m["materials"])})
        if m["run"]:
            runs[m["run"]]=m
    foot,seat=[],[]
    for m in accepted:
        scenario=m.get("capture_checks",{}).get("control",{}).get("scenario")
        if scenario=="on_foot":
            foot.append(m["tick"])
        elif scenario=="seated":
            seat.append(m["tick"])
    return {"captures":accepted,"excluded":excluded,"transitions":transitions,"seat_transitions":seat_transitions,
            "dependency_checks":dependency_checks(accepted,seat_transitions),"capture_scenarios":{
            "on_foot":foot,"seated":seat,"site_change":[p["ticks"] for p in transitions]},
            "independent_live_read":{"available":False,"site":"unverified","player":"unverified",
                                     "seat":"unverified","camera":"unverified",
                                     "reason":"No supported live telemetry provider for these four readings is bundled. F8 consistency and optional dump replay are offline evidence."}}
