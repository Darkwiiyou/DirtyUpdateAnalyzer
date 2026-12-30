"""Exercise the packaged files in a temporary folder. No Dirt Town installation needed."""
import os
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build_community as build


def check():
    tag = os.getenv("GITHUB_REF", "")
    if tag.startswith("refs/tags/") and tag != "refs/tags/v" + build.VERSION:
        raise ValueError("Tag does not match the community build version")

    output = ROOT / "build/community"
    common = {"LICENSE", *build.EXAMPLES}
    expected = {
        "source": set(build.inputs()),
        "reports": common,
        "win64": common | {build.DESKTOP, build.NAME + ".exe", "Scan.cmd", "README.md", *build.GUIDES, "builds.json",
                           "THIRD_PARTY_NOTICES.txt", "LICENSE-iced-x86.txt",
                           "LICENSE-Python.txt", "LICENSE-MasterKnack.txt"},
    }
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for kind, names in expected.items():
            path = output / f"{build.NAME}-{build.VERSION}-{kind}.zip"
            with zipfile.ZipFile(path) as archive:
                if sorted(archive.namelist()) != sorted(names) or archive.testzip():
                    raise ValueError(f"Unexpected or damaged files in {path.name}")
                if kind != "reports":
                    archive.extractall(root / kind)
            print(f"Verified {path.name}", flush=True)

        source = root / "source"
        windows = root / "win64"
        subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"],
                       cwd=source, check=True)
        scanner = windows / (build.NAME + ".exe")
        version = subprocess.check_output([scanner, "--version"], cwd=root, text=True).strip()
        if version != build.VERSION:
            raise ValueError(f"Unexpected scanner version {version}")
        def invoke(*args):
            data=subprocess.check_output([scanner,*args],cwd=root,timeout=60)
            if len(data)>8192:
                raise ValueError("CLI page exceeded its budget")
            return json.loads(data)
        example=invoke("practice","--out",root/"trial")
        report=invoke(*example["command"])["report"]
        result=invoke("brief","--index",report,"--kind","overrides")
        if result["rows"][0]["review"]!="Carries previous default":
            raise ValueError("Lost the stale setting")
        task=invoke("next","--index",report)["rows"][0]["task"]
        invoke("verify","--index",report,"--task",task["id"],"--outcome","deferred","--note","Exercise")
        if invoke("next","--index",report)["rows"][0]["task"]["id"]==task["id"]:
            raise ValueError("Decision did not persist")
        print("PASS packaged project, override, query budget and resume")
        if (windows / build.DESKTOP).read_bytes() != (output / "portable" / build.DESKTOP).read_bytes():
            raise ValueError("Packaged desktop executable differs from the build")
        test = build.desktop(source, windows, test=True)
        subprocess.run([test], cwd=root, check=True, timeout=120)


if __name__ == "__main__":
    check()
