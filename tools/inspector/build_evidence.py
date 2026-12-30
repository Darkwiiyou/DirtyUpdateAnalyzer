"""Offline build pins and named loader claims. A match never establishes gameplay."""
import json
import re
from pathlib import Path


def catalog(data, extra=None):
    result = json.loads((data/"builds.json").read_text(encoding="utf8")) if (data/"builds.json").exists() else {}
    builds, releases = {}, {}
    for item in [result]+([json.loads(extra.read_text(encoding="utf-8-sig"))] if extra else []):
        if item and item.get("schema") != "dirttown.catalog/1":
            raise ValueError("Expected dirttown.catalog/1")
        for row in item.get("builds", []):
            pair = row["sha256"], row["pack_sha256"]
            if not all(re.fullmatch("[a-f0-9]{64}", v) for v in pair) or not (
                    row["build"].isdigit() and re.fullmatch("[a-f0-9]{12}",row["revision"]) and row["branch"]):
                raise ValueError("Invalid catalog build or fingerprint")
            if pair in builds and builds[pair] != row:
                raise ValueError("Conflicting build pins for one game pair")
            builds[pair] = row
        for version, release in item.get("loaders",{}).items():
            if version in releases and releases[version]!=release:
                raise ValueError("Conflicting loader catalog entry "+version)
            if not re.fullmatch("[a-f0-9]{64}",release["dll_sha256"]) or not release["source"]:
                raise ValueError("A loader needs a DLL digest and claim source")
            releases[version] = release
    for key in releases:
        list(chain(releases,key))
    return builds, releases


def apply_identity(ident, builds, warnings):
    pair = tuple(ident.get(k) for k in ("sha256","pack_sha256"))
    pin = builds.get(pair)
    steam = ident.get("steam") or {}
    if pin:
        if any(ident.get(k) and ident[k]!=pin[k] for k in ("build","revision")):
            warnings.append("Declared game identity disagrees with the pinned file pair.")
        ident.update(build=pin["build"],revision=pin["revision"],branch=pin["branch"],pin="matched")
    else:
        mismatch = any(pair[0]==key[0] for key in builds)
        if ident.get("steam") or mismatch or "revision" in ident:
            ident.update(pin="pack mismatch" if mismatch else "unknown",branch=steam.get("branch"))
        if mismatch:
            warnings.append("Known executable without its pinned pack. Verify this installation.")
    if any(steam.get(k) and ident.get(k) and steam[k]!=ident[k] for k in ("build","branch")):
        warnings.append("Steam and file identity disagree. Check both fingerprints before porting.")


def chain(releases, version):
    seen=set()
    while version:
        if version in seen or version not in releases:
            raise ValueError("Invalid loader inheritance at "+str(version))
        seen.add(version)
        yield version, releases[version]
        version = releases[version].get("inherits")


def support(releases, version, ident):
    claim = dict(version=version,support="unknown")
    if version in releases:
        claim.update(sdk=releases[version].get("sdk"),changes=releases[version].get("changes",[]),
                     reported_tests=releases[version].get("tests",{}))
        for v,row in chain(releases,version):
            if ident.get("build") in row.get("builds",[]):
                claim.update(support="declared" if v==version else "inherited",from_version=v,source=row["source"])
                break
    return claim


def loader_evidence(loader, releases, ident, requirements, warnings):
    sha = loader.get("sha256")
    version = next((k for k,v in releases.items() if v["dll_sha256"]==sha),None)
    marker = loader.get("version")
    loader.update(identity="absent" if not loader["installed"] else
                  "catalog DLL" if version else "unrecognized DLL", matched_version=version,
                  installed_claim=support(releases,version,ident),
                  runtime={key:"unverified" for key in ("startup","loaded_site","multiplayer")})
    if marker and version!=marker:
        warnings.append("Loader version marker is not confirmed by the DLL digest. Preserve local variants.")
    latest = loader.get("latest","").lstrip("v")
    if latest:
        loader["release_claim"]=support(releases,latest,ident)
        # GitHub reports archive digests, never use those for a DLL comparison.
        if loader.get("mentions") and loader["release_claim"]["support"]=="unknown":
            loader["release_claim"].update(support="notes mention only",source=loader["release"])
    loader["catalog_options"]=[support(releases,v,ident) for v in releases
                               if support(releases,v,ident)["support"]!="unknown"]
    if requirements:
        sdk=loader["installed_claim"].get("sdk")
        loader.update(required=requirements,
                      sdk_check="unknown" if not sdk or not requirements.get("sdk") else
                      "matches declaration" if requirements["sdk"]==sdk else "mismatch",
                      version_check="unknown" if not version or not requirements.get("versions") else
                      "allowed" if version in requirements["versions"] else "mismatch")
    if version and loader["installed_claim"]["support"]=="unknown":
        warnings.append("Installed loader has no recorded support for this build. Check its release and test it.")
    if loader.get("sdk_check")=="mismatch" or loader.get("version_check")=="mismatch":
        warnings.append("Installed loader differs from the project requirements.")


def log_identity(text, ident):
    revisions=sorted(set(re.findall(r"Dirt Town [\d.]+ [(]?([a-f0-9]{12})\b",text)))
    builds=sorted(set(re.findall(r"Steam build (\d+)\b",text,re.I)))
    branches=sorted(set(re.findall(r"Steam branch ([\w.-]+)",text,re.I)))
    observations = dict(revision=revisions,build=builds,branch=branches)
    conflicts = [key for key,values in observations.items()
                 if values and ident.get(key) and values!=[ident[key]]]
    status = ("mismatch" if conflicts else "same revision" if ident.get("revision") and revisions else "unknown")
    return dict(observed=observations,conflicts=conflicts,revision=status)
