"""Exercise the packaged files in a temporary folder. No Dirt Town installation needed."""
import hashlib
import os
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
        "win64": common | {build.DESKTOP, build.NAME + ".exe", "Scan.cmd", "README.md",
                           "THIRD_PARTY_NOTICES.txt", "LICENSE-iced-x86.txt",
                           "LICENSE-Python.txt", "LICENSE-MasterKnack.txt"},
    }
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for kind, names in expected.items():
            path = output / f"{build.NAME}-{build.VERSION}-{kind}.zip"
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if path.with_suffix(".zip.sha256").read_text().split() != [digest, path.name]:
                raise ValueError(f"Checksum mismatch for {path.name}")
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
        if (windows / build.DESKTOP).read_bytes() != (output / "portable" / build.DESKTOP).read_bytes():
            raise ValueError("Packaged desktop executable differs from the build")
        test = build.desktop(source, windows, test=True)
        subprocess.run([test], cwd=root, check=True, timeout=120)


if __name__ == "__main__":
    check()
