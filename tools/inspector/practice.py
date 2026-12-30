"""Build a synthetic two-pack exercise. Contains no game or mod data."""
from pathlib import Path
import struct
from packreader import encode
from update_scan import write


def create(folder):
    folder=folder.resolve()
    folder.mkdir(parents=True,exist_ok=False)
    asset="machines/practice_rig.toml"
    for name,rate in (("previous",1),("current",2)):
        payload=f"[controls]\nsteering_response = {rate}\nbrake = 3\n".encode()
        index=(struct.pack("<IH",1,len(asset))+asset.encode()
               +struct.pack("<BQQQ",0,24,len(payload),len(payload)))
        body=struct.pack("<IQQ",1,24+len(payload),len(index))+payload+index
        (folder/name).mkdir()
        (folder/name/"data.pack").write_bytes(b"DIGP"+encode(body,4))
    project=folder/"project"
    (project/"src").mkdir(parents=True)
    override=project/"mod"/"override"/asset
    override.parent.mkdir(parents=True)
    override.write_text("[controls]\nsteering_response = 1\nbrake = 5\n")
    (project/"src"/"reader.lua").write_text("local rate = tuning.controls.steering_response\n")
    write(project/"update-project.json",{
        "schema":"dirttown.project/1","name":"Practice rig","revision":"tutorial-1",
        "sources":["src"],"mods":["mod"],"catalog":"practice-catalog.json",
        "dependencies":[dict(id="steering",kind="field",symbol="steering_response",
                             asset=asset,field="controls.steering_response",units="factor",
                             test="Keep brake at 5, restore the new steering default and rescan.") ]})
    write(project/"practice-catalog.json",dict(schema="dirttown.catalog/1",
          loaders={"example":{"dll_sha256":"e"*64,"sdk":"demo","builds":["101"],"source":"synthetic example"}}))
    # A separate, explicitly simulated saved report demonstrates a blocked watch.
    simulated=folder/"history"/"scan-synthetic"
    simulated.mkdir(parents=True)
    write(simulated/"summary.json",dict(baseline=dict(sha256="a"*64,build="100"),
          target=dict(sha256="b"*64,build="101"),counts={"watch":1},comparison="synthetic"))
    write(simulated/"changes.json",dict(watch=[dict(name="practice",previous="0x10",status="unresolved",
                                     reason="Synthetic example. Two equally supported candidates.")]))
    write(folder/"expected.json",dict(fields=1,overrides=1,source="reader.lua",review="Carries previous default",
          before=1,after=2,history="unresolved"))
    return dict(folder=str(folder),expected="expected.json",
                command=["update","--assets-only","--game",str(folder/"current"),
                         "--baseline",str(folder/"previous"),"--project",str(project),"--out",str(folder/"scans"),"--json"])
