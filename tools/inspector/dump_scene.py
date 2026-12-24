"""Read Dirt Town's scene evidence from an existing Windows minidump."""
from bisect import bisect_right
import mmap
import math
from pathlib import PureWindowsPath
import re
import struct
import uuid


VALLEY_PROFILE = ("8c925a20d58b20dcbc3f771c275141bb1bd112b61261dfa49f98cb25d0f28d42",
                  34504704, 1796672552)


def compare_ground(probes, fields, ground, first, width, height, blocks):
    rows = []
    for probe in probes:
        bx, bz = probe["block"]
        x,z = 32*bx+16, 32*bz+16
        row = {"block": [bx,bz], "f8_direct_m": probe["direct_m"], "status":"inconclusive"}
        rows.append(row)
        if (not probe["render_paths_agree"] or not (0 <= x < width and 0 <= z < height)
                or probe["slot"] != bz*blocks+bx):
            row["reason"] = "F8 grid or rendering paths disagree"
            continue
        try:
            edits, = fields("Q",ground+0x708)
            count, = fields("I",edits+4*probe["slot"])
            if count:
                row["reason"] = "Edited block requires an effective-column comparison"
                continue
            column = first+32*(z*width+x)
            surface = fields("f",column)[0]+sum(fields("4f",column+16))
            if not math.isfinite(surface):
                raise ValueError("Nonfinite column")
            error = abs(surface-probe["direct_m"])
            row.update(base_surface_m=surface, error_m=error, status="agree" if error <= 0.00051 else "disagree")
        except (ValueError,struct.error):
            row["reason"] = "Terrain data absent or invalid in snapshot"
    return rows


def read_dump(path, game, marks):
    with path.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        def unpack(fmt, pos):
            return struct.unpack_from("<" + fmt, data, pos)

        magic, _, n, directory, _, captured = unpack("4sIIIII", 0)
        if magic != b"MDMP" or n > 4096 or directory + n * 12 > len(data):
            raise ValueError("Invalid Windows dump directory")
        streams = {}
        for i in range(n):
            kind, size, pos = unpack("III", directory + i * 12)
            if pos + size > len(data):
                raise ValueError("Truncated dump stream")
            streams[kind] = (pos, size)
        out = {"file": path.name, "bytes": len(data), "captured_epoch": captured, "pid": None,
               "process_start_epoch": None, "module": None, "paired_ticks": [], "scenes": []}
        if 15 in streams and streams[15][1] >= 16:
            _, flags, pid, started = unpack("4I", streams[15][0])
            out.update(pid=pid if flags & 1 else None, process_start_epoch=started if flags & 2 else None)
        if 4 in streams:
            pos, size = streams[4]
            count, = unpack("I", pos)
            if count * 108 + 4 > size:
                raise ValueError("Truncated module list")
            for index in range(count):
                row = pos + 4 + 108 * index
                image, _, stamp, name_pos = unpack("4I", row + 8)
                size_name, = unpack("I", name_pos)
                if size_name > 65536 or name_pos + 4 + size_name > len(data):
                    raise ValueError("Invalid module name")
                name = data[name_pos+4:name_pos+4+size_name].decode("utf-16-le")
                if PureWindowsPath(name).name.lower() != "dirttown.exe":
                    continue
                out["module"] = {"image_bytes": image, "timestamp": stamp}
                cv_size, cv = unpack("II", row + 76)
                if 24 <= cv_size <= 65536 and cv + cv_size <= len(data) and data[cv:cv+4] == b"RSDS":
                    out["module"]["pdb"] = {
                        "guid": str(uuid.UUID(bytes_le=data[cv+4:cv+20])), "age": unpack("I", cv+20)[0],
                        "name": PureWindowsPath(data[cv+24:cv+cv_size].split(b"\0")[0].decode(errors="replace")).name}
                break
        module = out["module"]
        if not module or any(module[k] != game["pe"][k] for k in ("image_bytes", "timestamp")):
            out["status"] = "Different or unidentified game image"
            return out
        # Build match alone does not relate two play sessions. F8 uptime uses
        # launch-relative seconds and its wall clock is recorded to one second.
        paired = [m for m in marks if out["pid"] and m["pid"] == out["pid"]
                  and m["epoch"] is not None and out["process_start_epoch"] is not None
                  and m["uptime_s"] is not None and m["epoch"] <= captured + 1
                  and abs(m["epoch"] - m["uptime_s"] - out["process_start_epoch"]) < 10]
        out["paired_ticks"] = [m["tick"] for m in paired]
        if not paired:
            out["status"] = "No preceding F8 mark matched this build, PID and process start time"
            return out
        if (game["sha256"], module["image_bytes"], module["timestamp"]) != VALLEY_PROFILE:
            out["status"] = "Paired. No validated scene layout for this executable"
            return out
        if 9 not in streams or 3 not in streams:
            out["status"] = "Paired. Dump lacks the memory or thread records for the scene check"
            return out
        pos, size = streams[9]
        count, payload = unpack("QQ", pos)
        if count * 16 + 16 > size:
            raise ValueError("Invalid memory directory")
        ranges = []
        for i in range(count):
            base, length = unpack("QQ", pos + 16 + 16*i)
            ranges.append((base, base + length, payload))
            payload += length
        if payload > len(data):
            raise ValueError("Incomplete memory payload")
        ranges.sort()
        starts = [r[0] for r in ranges]

        def local_bytes(at, length):
            i = bisect_right(starts, at) - 1
            if i < 0 or at + length > ranges[i][1]:
                raise ValueError("Scene record missing")
            off = ranges[i][2] + at - starts[i]
            return data[off:off+length]

        def fields(fmt, at):
            return struct.unpack("<" + fmt, local_bytes(at, struct.calcsize("<" + fmt)))

        threads, size = streams[3]
        count, = unpack("I", threads)
        if count*48+4 > size:
            raise ValueError("Invalid thread list")
        for m in paired:
            grid = m["grid"]
            if len(grid) != 4 or not (0 < grid[2] <= 16384 and 0 < grid[3] <= 16384):
                continue
            token = struct.pack("<4i", *grid)
            scenes = set()
            for i in range(count):
                base, length, pos = unpack("QII", threads + 4 + 48*i + 24)
                if length > 64*1024*1024:
                    continue
                try:
                    stack = local_bytes(base,length)
                except ValueError:
                    if not pos or pos + length > len(data):
                        continue
                    stack = data[pos:pos+length]
                hit = stack.find(token)
                while hit >= 0:
                    scene = base + hit - 0x2b98
                    hit = stack.find(token, hit+1)
                    if scene % 32 or scene in scenes:
                        continue
                    try:
                        w, h, blocks = fields("III", scene + 0x396c)
                        cell_m, = fields("f", scene + 0x397c)
                        first, last = fields("QQ", scene + 0x38d0 + 0xe8)
                        if (w,h,blocks) != (grid[2],grid[3],(grid[2]+31)//32) or cell_m != .25 or last-first != w*h*32:
                            continue
                        a,b,c = fields("QQQ", scene + 0x15290)
                        if not a or not a <= b <= c or (b-a)%8 or (b-a)//8 > 1024:
                            continue
                        roster = {}
                        for slot in range((b-a)//8):
                            machine, = fields("Q", a+8*slot)
                            if machine:
                                ptr, n = fields("QQ", machine+8)
                                if not 0 < n <= 128:
                                    raise ValueError("Invalid name length")
                                tag = local_bytes(ptr,n).decode("ascii")
                                if not re.fullmatch(r"[\w.-]+", tag):
                                    raise ValueError("Invalid machine name")
                                roster[str(slot)] = tag
                        if not roster or roster != m["machine_slots"]:
                            continue
                        avatar = m["observations"].get("avatar", {})
                        scenes.add(scene)
                        probes = compare_ground(m["capture_checks"]["ground_probes"],fields,scene+0x38d0,first,w,h,blocks)
                        out["scenes"].append({"tick": m["tick"], "site": m["site"], "slots": (b-a)//8,
                                              "seconds_after_f8": captured-m["epoch"], "base_surface_checks":probes,
                                              "occupied": len(roster), "cell_m": cell_m, "base_columns": w*h,
                                              "active_machine_from_f8": roster.get(avatar.get("active_machine")),
                                              "world_bounds_m": [grid[0]*cell_m,grid[1]*cell_m,
                                                                 (grid[0]+w)*cell_m,(grid[1]+h)*cell_m]})
                    except (ValueError, struct.error):
                        continue
            if len(scenes)>1:
                out["scenes"] = [s for s in out["scenes"] if s["tick"] != m["tick"]]
                out.setdefault("ambiguous_ticks", []).append(m["tick"])
        out["status"] = ("Grid, base-column count and complete occupied roster corroborated"
                         if out["scenes"] else "Paired. No unique scene agreed with the capture")
        return out
