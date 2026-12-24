"""Shared game and session file readers."""
import os
import re
import hashlib
import struct
from pathlib import Path
import json

DEFAULT_GAME = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Steam/steamapps/common/Dirt Town"
WORLD_KEYS = {"tick", "map", "blocks", "machines", "grains_alive", "season", "wetness",
              "site_version", "ground_stamp", "save_stamp", "net_active", "player"}
OBSERVATIONS = {"avatar": {"state", "active_machine", "walker", "position", "velocity", "facing", "riding", "seat"},
                "net": {"active", "hosting", "player", "players"},
                "camera": {"mode", "eye", "forward", "yaw_deg", "pitch_deg", "fov_deg"},
                "grains": {"alive", "moving", "sleeping", "mirror_alive"}}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def steam_identity(game):
    manifest = game.parent.parent / "appmanifest_5275590.acf"
    if not manifest.is_file():
        return {}
    pairs = dict(re.findall(r'^\s*"([^"]+)"\s+"([^"]*)"\s*$', manifest.read_text(encoding="utf-8"), re.M))
    if pairs.get("appid") != "5275590" or pairs.get("installdir", "").casefold() != game.name.casefold():
        return {}
    return {"build": pairs.get("buildid"), "branch": pairs.get("BetaKey", "public")}


def pe_identity(path):
    with path.open("rb") as f:
        if f.read(2) != b"MZ":
            raise ValueError("The game executable has no DOS header")
        f.seek(60)
        f.seek(struct.unpack("<I", f.read(4))[0])
        if f.read(4) != b"PE\0\0":
            raise ValueError("Invalid game executable header")
        header = f.read(84)
        return {"machine": struct.unpack_from("<H", header)[0],
                "timestamp": struct.unpack_from("<I", header, 4)[0],
                "image_bytes": struct.unpack_from("<I", header, 20 + 56)[0]}


def dump_identity(path, pe):
    # Read only the minidump directory and module metadata, including in full dumps.
    with path.open("rb") as f:
        def read_at(pos, size):
            f.seek(pos)
            data = f.read(size)
            if len(data) != size:
                raise ValueError("Truncated minidump")
            return data

        magic, _, count, directory = struct.unpack("<4sIII", read_at(0, 16))
        if magic != b"MDMP" or count > 4096:
            raise ValueError("Invalid minidump header")
        for kind, size, pos in struct.iter_unpack("<III", read_at(directory, count * 12)):
            if kind != 4:
                continue
            modules, = struct.unpack("<I", read_at(pos, 4))
            if modules > 65536 or 4 + modules * 108 > size:
                raise ValueError("Invalid minidump module list")
            for index in range(modules):
                image_bytes, _, timestamp, name = struct.unpack("<IIII", read_at(pos + 12 + index * 108, 16))
                length, = struct.unpack("<I", read_at(name, 4))
                if length > 65536 or length % 2:
                    raise ValueError("Invalid minidump module name")
                if Path(read_at(name + 4, length).decode("utf-16-le")).name.casefold() == "dirttown.exe":
                    return {"image_bytes": image_bytes, "timestamp": timestamp,
                            "matches_pe_metadata": (image_bytes, timestamp) == (pe["image_bytes"], pe["timestamp"])}
    return {"matches_pe_metadata": None}


def log_identity(z):
    if "dirttown.log" not in z.namelist():
        return {}
    with z.open("dirttown.log") as f:
        head = f.read(32768).decode(errors="replace")
    build = re.search(r"steam: [^\n]*\bapp 5275590,.*?\bbuild (\d+), branch ([\w.-]+)", head)
    revision = re.search(r"Dirt Town [\d.]+ \(([0-9a-f]+)\)", head)
    return {"build": build[1] if build else None, "branch": build[2] if build else None,
            "revision": revision[1] if revision else None}


def member(z, name, limit=32 * 1024 * 1024):
    if z.getinfo(name).file_size > limit:
        raise ValueError(f"{name} exceeds the supported observation size")
    return z.read(name).decode("utf-8-sig", errors="replace")


def capture(z, identity):
    result = {"identity": identity, "world": {}, "machine_slots": {}, "sections": [], "observations": {},
              "material_volume_keys": None, "columns": {}, "missing": []}
    for name in ("state.txt", "metrics.json", "grains.csv", "ceilings.csv", "bodies.csv"):
        if name not in z.namelist():
            result["missing"].append(name)
            continue
        if name.endswith(".csv"):
            with z.open(name) as f:
                result["columns"][name] = f.readline(8192).decode("utf-8-sig").strip().split(",")
        elif name == "metrics.json":
            metrics = json.loads(member(z, name))
            if isinstance(metrics, dict) and isinstance(metrics.get("volumes"), dict):
                result["material_volume_keys"] = sorted(metrics["volumes"])
        else:
            section = ""
            for line in member(z, name).splitlines():
                if line.startswith("[") and line.endswith("]"):
                    section = line[1:-1]
                    machine = re.fullmatch(r"machine (\d+) ([\w.-]+)", section)
                    if machine:
                        result["machine_slots"][machine[1]] = machine[2]
                    elif section not in result["sections"]:
                        result["sections"].append(section)
                elif section == "world":
                    key, _, value = line.partition(" ")
                    if key in WORLD_KEYS:
                        # Staging4 appends the roster breakdown to the count.
                        if key == "machines":
                            counts = re.fullmatch(r"(\d+) drivable (\d+) implements (\d+) walker_slots (\d+)", value.strip())
                            if counts:
                                result["world"].update(zip(("machines", "drivable", "implements", "walker_slots"), counts.groups()))
                                continue
                        result["world"][key] = value.strip()
                elif section in OBSERVATIONS:
                    key, _, value = line.partition(" ")
                    if key in OBSERVATIONS[section]:
                        result["observations"].setdefault(section, {})[key] = value.strip()
    return result
