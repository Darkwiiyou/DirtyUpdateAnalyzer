import json
import io
from contextlib import redirect_stdout
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch
import subprocess

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tools/inspector"),str(ROOT/"tools"),str(ROOT)]
import build_community
import make_examples
import community
import executable_map as binary
import instruction_alignment as alignment
import game_assets as assets
import update_scan as scan
from reference_data import reduce_snapshot, compare_reference


def function(key,shape):
    return dict(size=15,sha256=key,shape=shape,prefix=list(range(12)),calls=[],refs=[],fields="")


class CommunityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_portable_defaults(self):
        self.assertEqual(community.DEFAULT_OUT,ROOT/"Reports")
        self.assertEqual(community.VERSION,build_community.VERSION)
        self.assertIn("desktop/Main.xaml",build_community.inputs())

    def test_package_licenses(self):
        files=build_community.inputs()
        notice=files["LICENSE"].read_bytes()
        self.assertTrue(notice.startswith(b"MIT License"))
        self.assertIn(b"Darkwiiyou",notice)
        reader="tools/inspector/LICENSE-MasterKnack.txt"
        self.assertIn(b"MasterKnack",files[reader].read_bytes())
        notices="THIRD_PARTY_NOTICES.txt"
        for key in (b"Julian Seward",b"OpenSSL",b"libmpdec",b"Apache License",b"PyInstaller"):
            self.assertIn(key,files[notices].read_bytes())
        # Stand in for the large example reports so the test needs no game data.
        sample=self.root/"sample.html"
        sample.write_text("sample",encoding="utf8")
        inputs={"LICENSE":files["LICENSE"],reader:files[reader],notices:files[notices],
                **{name:sample for name in build_community.EXAMPLES}}
        with redirect_stdout(io.StringIO()):
            build_community.package(self.root,inputs,{"LICENSE-MasterKnack.txt":files[reader]})
        self.assertEqual(list(self.root.glob("*.sha256")),[])
        for kind in ("source","win64","reports"):
            with zipfile.ZipFile(next(self.root.glob(f"*-{kind}.zip"))) as archive:
                self.assertEqual(archive.read("LICENSE"),notice)
                if kind!="reports":
                    self.assertEqual(archive.read(notices),files[notices].read_bytes())
                    self.assertEqual(archive.read(reader if kind=="source" else "LICENSE-MasterKnack.txt"),
                                     files[reader].read_bytes())

    def test_public_examples(self):
        build = dict(build="123",revision="rev",sha256="0"*64,pack_sha256="1"*64,steam={"account":"private"})
        summary = dict(version="1",complete=True,comparison="explicit",target=build,baseline=build,
                       assets=1,routines=0,mods=0,captures=0,conflicts=0,warnings=[],baseline_path="private")
        changes = dict(fields=[dict(asset="machine.toml",path=["rate"],old=1,new=2,extra="private")],
                       strings=[dict(text="private")],functions=[dict(previous="0x100",refs_added=["private"])])
        data = make_examples.public_data(summary,changes)
        self.assertNotIn("private",json.dumps(data))
        self.assertEqual(data["views"]["fields"][0]["new"],2)
        with self.assertRaises(ValueError):
            make_examples.public_data(summary,dict(changes,watch=[dict(name="private")]))
        with self.assertRaises(ValueError):
            make_examples.render(dict(path="C:/Users/private"),"__PAYLOAD__")

    @patch("build_community.subprocess.run")
    def test_sign_both(self,run):
        files=[build_community.DESKTOP,build_community.NAME+".exe"]
        build_community.sign(files,"thumb","timestamp","signtool")
        self.assertEqual(run.call_count,4)
        for file,sign,verify in zip(files,run.call_args_list[::2],run.call_args_list[1::2]):
            self.assertEqual(sign.args[0],["signtool","sign","/sha1","thumb","/fd","SHA256",
                                           "/tr","timestamp","/td","SHA256",file])
            self.assertEqual(verify.args[0],["signtool","verify","/pa","/tw",file])
            self.assertTrue(sign.kwargs["check"] and verify.kwargs["check"])
        run.side_effect=[None,subprocess.CalledProcessError(2,"verify")]
        with self.assertRaises(subprocess.CalledProcessError):
            build_community.sign(files,"thumb","timestamp","signtool")

    def test_ambiguous(self):
        x = function("a","one")
        rows,_ = binary.relocate(dict(functions={"0x1":x}),dict(functions={"0x2":x,"0x3":x}))
        self.assertEqual(rows[0]["method"],"unresolved")

    def test_caller_support(self):
        old = {"0x1":function("x","a"),"0x2":function("y","b"),"0x3":function("z","c")}
        new = {"0x4":function("x","a"),"0x5":function("y","b"),"0x6":function("n","d")}
        old["0x3"]["prefix"] = new["0x6"]["prefix"] = list(range(8))
        for f in ("0x1","0x2"):
            old[f]["calls"] = ["0x3"]
        for f in ("0x4","0x5"):
            new[f]["calls"] = ["0x6"]
        rows,_ = binary.relocate(dict(functions=old),dict(functions=new))
        self.assertEqual(rows[-1]["method"],"caller lead")
        new["0x5"]["calls"] = []
        rows,_ = binary.relocate(dict(functions=old),dict(functions=new))
        self.assertEqual(rows[-1]["method"],"unresolved")

    def test_field(self):
        a,b = function("a","one"),function("b","one")
        for n,f in enumerate((a,b)):
            f["fields"] = struct.pack("<8sIcBI",b"12345678",11+n,b"d",4,n+100).hex()
        rows,fields = binary.relocate(dict(functions={"0x1":a}),dict(functions={"0x2":b}))
        self.assertEqual(rows[0]["method"],"opcode sequence")
        self.assertEqual(fields[0]["new"],"0x65")
        b["fields"] *= 2
        self.assertFalse(list(binary.field_changes("a","b",a,b,"context")))

    def test_anchor_insertions(self):
        for position in (0,10,50,89):
            old = tuple(range(90))
            new = old[:position]+(200,201)+old[position:]
            matches = alignment.align(old,new)
            self.assertEqual([j for i,(j,_) in sorted(matches.items()) if old[i]!=new[j]],[])
            self.assertGreaterEqual(len(matches),88)

    def test_labeled_repeats(self):
        def routine(ids):
            return tuple(k for i in ids for k in (1,(2,str(i)),3,4))
        old = routine(range(90))
        new = routine([*range(40),130,*range(40,90)])
        self.assertEqual(alignment.align(old,new)[172][0],176)

    def test_interior(self):
        def body(widths):
            row = function("a","x")
            row["size"] = sum(widths)
            row["instructions"] = (struct.pack("<16H",*range(16))+bytes(widths)).hex()
            return row
        left = {"functions":{"0x100":body([2]*16)}}
        right = {"functions":{"0x200":body([3]*16)}}
        changes = dict(operands=[],functions=[dict(previous="0x100",target="0x200")])
        rows = list(alignment.watch(left,right,changes,{"start":"0x100","inside":"0x110","mid":"0x111"}))
        self.assertEqual(rows[1]["target"],"0x218")
        self.assertEqual(rows[2]["status"],"unresolved")

    def test_width_change(self):
        def body(start,width,val):
            row = function("a","one")
            lengths = [6]*16
            lengths[8] = width+2
            row.update(size=sum(lengths),instructions=(struct.pack("<16H",*range(16))+bytes(lengths)).hex(),
                       fields=struct.pack("<8sIcBI",b"abcdefgh",start+50,b"d",width,val).hex())
            return row
        left,right = body(256,4,900),body(512,1,24)
        rows = list(binary.field_changes("0x100","0x200",left,right,"opcode sequence"))
        self.assertEqual([(r["previous_width"],r["width"],r["new"]) for r in rows],[(4,1,"0x18")])

    def test_owner_and_stack(self):
        from iced_x86 import Decoder
        decoder = Decoder(64,bytes.fromhex("48 8b 84 24 00 02 00 00"))
        self.assertEqual(binary.field(decoder.decode(),decoder)[0],"stack")
        decoder = Decoder(64,bytes.fromhex("48 8b 85 00 02 00 00"))
        self.assertEqual(binary.field(decoder.decode(),decoder)[0],"base-pointer")
        with self.assertRaises(ValueError):
            alignment.decode(dict(instructions="010000",size=1))

    def test_legacy(self):
        row = function("test","shape")
        img = {"functions":{"0x10":row}}
        changes = dict(functions=[dict(previous="0x10",target="0x10")],operands=[])
        result = list(alignment.watch(img,img,changes,{"offset":17}))
        self.assertEqual(result[0]["status"],"unresolved")

    def test_watch_requires_explicit_baseline(self):
        f = self.root/"watch.json"
        scan.write(f,dict(sha256="0"*64,addresses=dict(label="0x10")))
        with self.assertRaisesRegex(ValueError,"explicit"):
            community.main(["update","--watch",str(f)])

    def test_lang(self):
        entries = [{"en":x,"to":x} for x in "xyz"]
        diff = list(assets.config_delta("lang/de.toml",{"text":entries},{"text":entries[1:]}))
        self.assertEqual(len(diff),1)
        self.assertEqual(diff[0]["path"],["text","x"])

    def test_reorder(self):
        x = [dict(id="a",price=1),dict(id="b",price=2)]
        self.assertEqual([d["change"] for d in assets.fields(x,x[::-1])],["membership/order"])
        self.assertEqual(list(assets.fields(True,1))[0]["change"],"type")

    def test_mesh(self):
        data = struct.pack("<4s5I",b"DIGM",3,1,0,0,0)+b"truck".ljust(64,b"\0")
        self.assertEqual(assets.mesh(data,len(data))["nodes"][0]["name"],"truck")
        with self.assertRaises(ValueError):
            assets.mesh(data[:30],len(data))

    def test_impact(self):
        p = self.root/"override"
        p.mkdir()
        (p/"t.toml").write_text("x=1\ny=55")
        old = dict(files={"t.toml":{}},meshes={},configs={"t.toml":{"x":1,"y":2}})
        new = dict(old,configs={"t.toml":{"x":2,"y":3}})
        g = assets.graph(new,[self.root])
        rows = list(assets.override_review(old,new,g,[dict(asset="t.toml")]))
        self.assertEqual([r["review"] for r in rows],["Carries previous default","Divergent edit"])
        self.assertTrue(list(assets.impact(g,[dict(asset="t.toml")])))

    def test_history(self):
        identity = dict(sha256="x",pack_sha256="y")
        for i in range(3):
            d = self.root/f"scan-{i}"
            d.mkdir()
            scan.write(d/"summary.json",dict(target=identity if i==1 else dict(sha256="old",pack_sha256="z"),complete=i!=2))
            (d/scan.SNAPSHOT).touch()
        self.assertEqual(scan.history(self.root,identity).name,"scan-0")

    def review(self,*options):
        class StopReview(Exception):
            pass
        seen=[]
        def pause(data):
            seen.append(data)
            raise StopReview
        game=self.root/"game"
        game.mkdir(exist_ok=True)
        (game/"data.pack").write_bytes(b"current")
        with self.assertRaises(StopReview),redirect_stdout(io.StringIO()):
            community.main(["update","--game",str(game),"--out",str(self.root/"reports"),*options],pause)
        self.assertEqual(len(seen),1)
        return seen[0]

    @patch("urllib.request.urlopen")
    def test_review_inventory_offline(self,request):
        info=self.review("--inventory","--build-id","123")
        request.assert_not_called()
        self.assertEqual(info["target"]["build"],"123")
        self.assertIsNone(info["baseline"])
        self.assertFalse(info["loader"]["installed"])
        self.assertFalse((self.root/"reports").exists())

    def test_review_bundled(self):
        with patch.object(community,"FROZEN",True),patch.object(community,"DATA",self.root):
            scan.write(self.root/"compact.json.gz",[dict(identity=dict(build=str(n))) for n in (20,40,30)])
            info=self.review("--build-id","40")
            self.assertEqual(info["baseline"]["build"],"30")
            self.assertEqual(info["comparison"],"bundled hashes")
            self.assertEqual(self.review("--build-id","15")["comparison"],"inventory only")

    def test_review_history_and_explicit(self):
        previous=dict(sha256="abc",pack_sha256="xyz",build="50")
        path=self.root/"reports/scan-1"
        path.mkdir(parents=True)
        scan.write(path/"summary.json",dict(complete=True,target=previous))
        scan.write(path/scan.SNAPSHOT,dict(schema=scan.FORMAT,identity=previous,image={"functions":{}}))
        auto=self.review()
        self.assertEqual(auto["baseline"],previous)
        self.assertEqual(auto["comparison"],"previous different scan")
        explicit=self.review("--baseline",str(path/scan.SNAPSHOT))
        self.assertEqual(explicit["comparison"],"explicit")
        self.assertEqual(explicit["baseline"],previous)
        self.assertIsNone(self.review("--inventory")["baseline"])

    def test_review_changed_game(self):
        game=self.root/"old"
        game.mkdir()
        (game/"data.pack").write_bytes(b"initial")
        result=self.review("--baseline",str(game))
        (game/"data.pack").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"changed after review"):
            scan.snapshot(game,expected=result["baseline"])

    @patch("urllib.request.urlopen")
    def test_review_loader_metadata(self,request):
        game=self.root/"game"
        game.mkdir()
        (game/"version.dll").write_bytes(b"DT-MOD-LOADER-VERSION=4.1.2;")
        request.return_value=io.BytesIO(json.dumps(dict(body="For build 130",tag_name="v4.1.3",
                                                  html_url="https://example.org",assets=[])).encode())
        info=self.review("--inventory","--build-id","130","--check-loader")
        self.assertEqual(info["loader"]["version"],"4.1.2")
        self.assertEqual(info["loader"]["latest"],"v4.1.3")
        self.assertEqual(info["loader"]["mentions"],["130"])
        request.assert_called_once()
        request.side_effect=OSError("offline")
        failed=self.review("--inventory","--check-loader")
        self.assertIn("offline",failed["warnings"][0])
        self.assertEqual(failed["loader"]["version"],"4.1.2")

    def test_private_inputs_untouched(self):
        with self.assertRaises(ValueError):
            community.destination(self.root/"game"/"out",[self.root/"game"])
        self.assertFalse((self.root/"game").exists())

    def test_bundle(self):
        data = dict(identity=dict(build="123",revision="rev",sha256="x",pack_sha256="p"),
                    image=dict(functions={"0x1":function("a","one")}),
                    pack=dict(files={"t.toml":dict(sha256="z")},configs={"t.toml":dict(x="secret")},
                              shaders={},meshes={}))
        ref = reduce_snapshot(data)
        self.assertNotIn("secret",str(ref))
        data["pack"]["configs"]["t.toml"]["x"] = 12
        result = compare_reference(ref,data,assets.graph(data["pack"],[]),[])
        self.assertEqual(result["fields"][0]["new"],12)

    def test_escape(self):
        community.dashboard(self.root,dict(),dict(assets=[dict(asset="</script><script>unsafe")]),
                            dict(edges=[],nodes={},conflicts={},duplicate_ids={},missing=[]),
                            dict(logs=[],dumps=[],session=dict(captures=[],excluded=[])),dict(image=None,pack=None))
        self.assertNotIn("</script><script>unsafe",(self.root/"report.html").read_text(encoding="utf8"))


if __name__=="__main__":
    unittest.main()

