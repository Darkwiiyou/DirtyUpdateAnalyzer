"""Build the portable edition from an explicit public input list."""
from pathlib import Path
import argparse
import hashlib
from importlib.metadata import distribution
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
SRC = ROOT/"tools/inspector"
PUBLIC = ("community.py","update_scan.py","game_assets.py","game_image.py",
          "watch_evidence.py","builds.json","build_evidence.py","project_inputs.py","practice.py","query_store.py","review_tasks.py",
          "executable_map.py","instruction_alignment.py","reference_data.py","packreader.py","asset_graph.py",
          "captures.py","dump_scene.py","report.html","LICENSE-MasterKnack.txt")
NAME = "DirtTownUpdateAnalyzer"
VERSION = "1.4.1"
DESKTOP = "DirtyUpdateAnalyzer.exe"
SCHEMAS = tuple("schemas/"+name+".schema.json" for name in
                "project catalog report tasks page truth watch progress error scan".split())
GUIDES = ("AGENTS.md","WORKFLOW.md",*SCHEMAS)
EXAMPLES = ("ExampleReports/staging4-27535554-to-27601761.html",
            "ExampleReports/staging4-27601761-to-27634278.html")


def make_zip(path,files):
    with zipfile.ZipFile(path,"w",zipfile.ZIP_DEFLATED) as z:
        for name,file in sorted(files.items()):
            z.write(file,name)
    hashval = hashlib.sha256(path.read_bytes()).hexdigest()
    print(path,hashval)


def inputs():
    files = {"tools/inspector/"+k:SRC/k for k in PUBLIC}
    # The development workspace scopes this license to the community edition.
    scoped = ROOT/"LICENSE-DirtyUpdateAnalyzer.txt"
    files["LICENSE"] = scoped if scoped.is_file() else ROOT/"LICENSE"
    files["THIRD_PARTY_NOTICES.txt"] = ROOT/"THIRD_PARTY_NOTICES.txt"
    for name in ("tools/game_files.py","build_community.py","make_examples.py","COMMUNITY.md","tests/test_community.py","Scan.cmd",
                 "desktop/Main.xaml","desktop/Desktop.cs","desktop/Guide.cs","tests/DesktopTest.cs",
                 "requirements-build.txt","requirements-test.txt","tests/check_packages.py","tests/test_workflow.py",*GUIDES):
        files[name] = ROOT/name
    if (ROOT/"PUBLIC_AGENTS.md").exists():
        files["AGENTS.md"]=ROOT/"PUBLIC_AGENTS.md"
    refs = ROOT/"build/compact.json.gz"
    if refs.exists():
        files["build/compact.json.gz"] = refs
    for name in EXAMPLES:
        files[name] = ROOT/name
    return files


def package(root,files,payload):
    # Both the app and the standalone HTML reports distribute analyzer code.
    shared = {name:files[name] for name in ("LICENSE",*EXAMPLES)}
    make_zip(root/f"{NAME}-{VERSION}-reports.zip",shared)
    make_zip(root/f"{NAME}-{VERSION}-win64.zip",
             {**payload,**shared,"THIRD_PARTY_NOTICES.txt":files["THIRD_PARTY_NOTICES.txt"]})
    make_zip(root/f"{NAME}-{VERSION}-source.zip",files)


def desktop(src, output, test=False):
    framework = Path(os.environ["WINDIR"])/"Microsoft.NET/Framework64/v4.0.30319"
    wpf = framework/"WPF"
    refs = [wpf/(lib+".dll") for lib in ("WindowsBase","PresentationCore","PresentationFramework")]
    version = output/"AssemblyInfo.cs"
    version.write_text(f'[assembly: System.Reflection.AssemblyVersion("{VERSION}.0")]\n'
                       '[assembly: System.Reflection.AssemblyProduct("DirtyUpdateAnalyzer")]\n')
    files = [src/"desktop/Desktop.cs",src/"desktop/Guide.cs",version]
    if test:
        files.append(src/"tests/DesktopTest.cs")
    target = output/("DesktopTest.exe" if test else DESKTOP)
    subprocess.run([framework/"csc.exe","/nologo","/optimize+","/platform:x64","/codepage:65001",
                    "/target:exe" if test else "/target:winexe","/main:DesktopTest" if test else "/main:Desktop",
                    "/out:"+str(target),"/resource:"+str(src/"desktop/Main.xaml")+",Main.xaml",
                    "/r:System.Xaml.dll","/r:System.Windows.Forms.dll","/r:System.Web.Extensions.dll",
                    *["/r:"+str(p) for p in refs],*files],check=True)
    return target


def sign(files, thumbprint, timestamp, tool):
    """Select an existing CurrentUser/My certificate. Do not package a failed signature."""
    for file in files:
        subprocess.run([tool,"sign","/sha1",thumbprint,"/fd","SHA256",
                        "/tr",timestamp,"/td","SHA256",file],check=True)
        subprocess.run([tool,"verify","/pa","/tw",file],check=True)


def build(signing=None):
    import iced_x86
    from PyInstaller.archive.readers import CArchiveReader
    root = ROOT/"build/community"
    root.mkdir(parents=True,exist_ok=True)
    src = Path(tempfile.mkdtemp(dir=root,prefix="source-"))
    files = inputs()
    for name,path in files.items():
        (src/name).parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(path,src/name)
    output = root/"portable"
    output.mkdir(exist_ok=True)
    gui = desktop(src,output)
    data = ["tools/inspector/report.html","tools/inspector/builds.json","tools/inspector/LICENSE-MasterKnack.txt"]
    if "build/compact.json.gz" in files:
        data.append("build/compact.json.gz")
    options = [s for f in data for s in ("--add-data",str(src/f)+os.pathsep+".")]
    subprocess.run([sys.executable,"-m","PyInstaller","--onefile","--noupx","--clean","--noconfirm",
                    "--name",NAME,"--log-level","WARN","--paths",str(src/"tools"),
                    "--distpath",str(output),"--specpath",str(src),"--workpath",str(src/"build/obj"),
                    *options,str(src/"tools/inspector/community.py")],cwd=src,check=True)
    exe = output/(NAME+".exe")
    archive = CArchiveReader(str(exe))
    names = list(archive.toc)+list(archive.open_embedded_archive("PYZ.pyz").toc)
    (root/"modules.txt").write_text("\n".join(sorted(names)))
    unexpected = set(names) & ({f.stem for f in SRC.glob("*.py")} - {Path(k).stem for k in PUBLIC})
    if unexpected or any(n.endswith(("catalog.json","baseline.json")) for n in names):
        raise ValueError("Unexpected modules: "+str(unexpected))
    d = distribution("iced-x86")
    license_iced = d.locate_file(next(p for p in d.files if "LICENSE" in str(p)))
    license_python = next(Path(sys.base_prefix)/name for name in ("LICENSE_PYTHON.txt","LICENSE.txt","LICENSE")
                          if (Path(sys.base_prefix)/name).exists())
    payload = {exe.name:exe,gui.name:gui,"Scan.cmd":src/"Scan.cmd","README.md":src/"COMMUNITY.md",
               **{name:src/name for name in GUIDES},"builds.json":src/"tools/inspector/builds.json",
               "LICENSE-iced-x86.txt":license_iced,"LICENSE-Python.txt":license_python,
               "LICENSE-MasterKnack.txt":src/"tools/inspector/LICENSE-MasterKnack.txt"}
    if signing:
        sign((gui,exe),*signing)
    package(root,{k:src/k for k in files},payload)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sign",metavar="THUMBPRINT",help="Code-signing certificate in CurrentUser/My")
    parser.add_argument("--timestamp",help="RFC 3161 timestamp service URL for signed builds")
    parser.add_argument("--signtool",default="signtool.exe",help="Windows SDK SignTool path")
    args=parser.parse_args()
    if bool(args.sign)!=bool(args.timestamp):
        parser.error("Supply --sign and --timestamp together")
    build((args.sign,args.timestamp,args.signtool) if args.sign else None)

