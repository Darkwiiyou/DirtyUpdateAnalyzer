"""Game-free checks for the public CLI, evidence and package contract."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools/inspector"),str(ROOT/"tools")]
import build_evidence as builds
import community
import executable_map
import game_assets
import practice
import project_inputs
import query_store
import review_tasks
import update_scan as scan
import watch_evidence
from iced_x86 import Decoder


class Workflow(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.exercise=self.root/"exercise"
        self.command=practice.create(self.exercise)["command"]

    def invoke(self,*argv):
        result=io.StringIO()
        with redirect_stdout(result),redirect_stderr(io.StringIO()):
            community.main(list(map(str,argv)))
        return json.loads(result.getvalue())

    def run_scan(self,*extra):
        return Path(self.invoke(*self.command,*extra)["report"])

    def test_practice(self):
        report=self.run_scan()
        fields=self.invoke("brief","--index",report,"--kind","fields")["rows"]
        self.assertEqual((fields[0]["old"],fields[0]["new"]),(1,2))
        overrides=self.invoke("brief","--index",report,"--kind","overrides")["rows"]
        self.assertEqual(overrides[0]["review"],"Carries previous default")
        sources=self.invoke("brief","--index",report,"--kind","source","--query","reader.lua")["rows"]
        self.assertTrue(any(r["subject"]=="steering" and r["line"]==1 for r in sources))
        history=self.invoke("history","--index",self.exercise/"history")["rows"]
        self.assertEqual(history[0]["observation"]["status"],"unresolved")
        self.assertEqual(self.invoke("status","--index",report)["rows"][0]["coverage"]["comparison"],"assets only")

    def test_decisions_and_stale_inputs(self):
        report=self.run_scan()
        first=self.invoke("next","--index",report)["rows"][0]["task"]
        tid=first["id"]
        self.assertEqual(self.invoke("explain","--index",report,"--task",first["number"])["rows"][0]["task"],first)
        self.invoke("verify","--index",report,"--task",tid,"--outcome","reviewed","--note","Checked both values")
        second=self.invoke("next","--index",report)["rows"][0]["task"]
        self.assertNotEqual(tid,second["id"])
        (self.exercise/"project/src/reader.lua").write_text("changed")
        check=self.invoke("verify","--index",report,"--task",tid)["rows"][0]
        self.assertTrue(check["rescan_required"])
        with self.assertRaisesRegex(ValueError,"rescan"):
            self.invoke("verify","--index",report,"--task",tid,"--outcome","reviewed","--note","edited")
        fresh=self.run_scan()
        self.assertNotEqual(scan.load(report/"summary.json")["report_id"],scan.load(fresh/"summary.json")["report_id"])
        self.assertFalse((fresh/"progress.json").exists())

    def test_missing_capture_and_redaction(self):
        r=self.run_scan("--capture",self.root/"account-name.zip")
        info=scan.load(r/"summary.json")
        self.assertEqual(info["coverage"]["inputs"]["captures"],"unavailable")
        first=self.invoke("next","--index",r)["rows"][0]["task"]
        self.assertEqual(first["severity"],"blocker")
        with self.assertRaisesRegex(ValueError,"deferral"):
            self.invoke("verify","--index",r,"--task",1,"--outcome","reviewed","--note","wrong")
        self.invoke("verify","--index",r,"--task",1,"--outcome","deferred","--note","Missing input")
        info["counts"]["secret"]="personal"
        shared=json.dumps(review_tasks.share(info))
        for word in ("account-name","secret","personal",self.root.name,"reader.lua"):
            self.assertNotIn(word,shared)

    def test_bounded_pages(self):
        data=[dict(id="hub",uses=[dict(i=i,label="a"*60) for i in range(1100)],used_by=[{"to":1}])]
        args=SimpleNamespace(limit=2,offset=0,max_bytes=8192)
        found=[]
        incoming=[]
        while True:
            result=query_store.page(iter(data),args)
            self.assertLessEqual(len(query_store.encode(result))+2,args.max_bytes)
            for row in result["rows"]:
                found.extend(row.get("uses",[]))
                incoming.extend(row.get("used_by",[]))
            if result["next_offset"] is None:
                break
            self.assertGreater(result["next_offset"],args.offset)
            args.offset=result["next_offset"]
        self.assertEqual(found,data[0]["uses"])
        self.assertEqual(incoming,data[0]["used_by"])

    def test_fragments(self):
        value=dict(description="界"+'"\n'*4000)
        pieces=list(query_store.pieces(value,850))
        self.assertTrue(all(len(query_store.encode(p))<=850 for p in pieces))
        self.assertEqual(json.loads("".join(p["fragment"] for p in pieces)),value)

    def test_empty_section_and_machine_errors(self):
        report=self.run_scan()
        self.assertEqual(self.invoke("brief","--index",report,"--kind","conflicts")["rows"],[])
        out=io.StringIO()
        with redirect_stdout(out),self.assertRaises(SystemExit):
            community.cli(["brief","--index",str(report),"--kind","watch","--json"])
        self.assertEqual(json.loads(out.getvalue())["schema"],"dirttown.error/1")

    def test_source_and_conflicts(self):
        roots=[]
        for name in ("a","b"):
            root=self.root/name
            roots.append(root)
            (root/"src").mkdir(parents=True)
            (root/"Install.cmd").write_text("example")
        self.assertEqual(project_inputs.split_inputs(roots,[]),([],roots))
        for path in roots:
            (path/"override").mkdir()
            (path/"override/t.toml").write_text("value=1")
        mods,_=project_inputs.split_inputs(roots,[])
        graph=game_assets.graph(dict(files={},meshes={}),mods)
        self.assertEqual(list(graph["conflicts"]),["asset:t.toml"])

    def test_comment_match_and_sdk(self):
        source=self.exercise/"project/src"
        (source/"reader.lua").write_text("-- require oldrev12\nlocal rate=loader.stats()\n")
        terms=project_inputs.tokens({},dict(revision="oldrev12"),{}, {},
                                    dict(catalog_options=[dict(changes=["loader.stats"])]))
        hits=list(project_inputs.references([source],terms,[]))
        self.assertEqual([(r["match"],r["role"]) for r in hits],[("build selector","comment"),("loader API","code")])

    def test_equivalent_source_roots(self):
        source=self.exercise/"project/src"
        # Exercise an alternate spelling even when Windows short names are disabled.
        alias=source/".."/"src"
        reader=(source/"reader.lua").resolve()
        self.assertEqual(list(project_inputs.files([alias])),[reader])
        self.assertEqual(list(project_inputs.files([source,alias])),[reader])
        self.assertEqual(project_inputs.fingerprints([alias]),project_inputs.fingerprints([source]))

    def test_build_pins_and_log_conflict(self):
        pins,releases=builds.catalog(ROOT/"tools/inspector")
        ident=dict(next(iter(pins.values())),steam={"build":"1"})
        warnings=[]
        builds.apply_identity(ident,pins,warnings)
        self.assertEqual(ident["pin"],"matched")
        self.assertTrue(warnings)
        found=builds.log_identity("game: Dirt Town 0.2.0 d92831bb5c11, Steam branch staging5, Steam build 27700264",ident)
        self.assertEqual(found["revision"],"mismatch")
        ident["pack_sha256"]="d"*64
        builds.apply_identity(ident,pins,[])
        self.assertEqual(ident["pin"],"pack mismatch")

    def test_loader_inheritance(self):
        pins,releases=builds.catalog(ROOT/"tools/inspector")
        loader=dict(installed=True,version="4.1.6",sha256="a"*64,latest="v4.1.8")
        warnings=[]
        builds.loader_evidence(loader,releases,dict(build="27700264"),dict(sdk="5"),warnings)
        self.assertEqual(loader["release_claim"]["from_version"],"4.1.7")
        self.assertEqual(loader["identity"],"unrecognized DLL")
        self.assertEqual(loader["installed_claim"]["support"],"unknown")
        self.assertEqual(loader["sdk_check"],"unknown")
        self.assertTrue(warnings)
        with self.assertRaises(ValueError):
            list(builds.chain({"a":{"inherits":"b"},"b":{"inherits":"a"}},"a"))

    def test_branch_filter(self):
        for i,branch in enumerate(["staging5","public"]):
            folder=self.root/f"scan-{i}"
            folder.mkdir()
            scan.write(folder/"summary.json",dict(complete=True,target=dict(build="5",steam={"branch":branch},sha256="b",pack_sha256="p")))
            (folder/scan.SNAPSHOT).touch()
        self.assertEqual(scan.history(self.root,dict(branch="staging5"),True).name,"scan-0")
        self.assertIsNone(scan.history(self.root,dict(branch="missing"),True))

    def test_callers_must_agree_in_both_directions(self):
        def routine(*calls):
            return dict(calls=list(calls),size=50)
        a={str(i):routine("old") for i in range(10)}
        b={str(i):routine("new") for i in range(10)}
        pairs={k:dict(target=k) for k in a}
        a["old"],b["new"]=routine(),routine()
        executable_map.caller_consensus(a,b,pairs)
        self.assertEqual(pairs.pop("old")["target"],"new")
        for i in range(3):
            a[str(i)]["calls"]=[]
        executable_map.caller_consensus(a,b,pairs)
        self.assertNotIn("old",pairs)

    def test_abi_and_missing_range(self):
        conv=watch_evidence.Convention()
        for ins in Decoder(64,bytes.fromhex("48 8b 41 18 48 03 c2 c3")):
            conv.observe(ins)
        self.assertEqual(conv.result()["entry_reads"],["rcx","rdx"])
        image=dict(functions={})
        result=list(watch_evidence.describe(image,image,dict(functions=[],operands=[]),{"outside":33}))
        self.assertIn("Outside",result[0]["reason"])

    def test_schema_contracts(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest("Install requirements-test.txt for JSON Schema checks")
        def validate(name,data):
            contract=scan.load(ROOT/"schemas"/(name+".schema.json"))
            jsonschema.Draft202012Validator.check_schema(contract)
            jsonschema.validate(data,contract)
        for path in (ROOT/"schemas").glob("*.json"):
            jsonschema.Draft202012Validator.check_schema(scan.load(path))
        r=self.run_scan()
        validate("project",scan.load(self.exercise/"project/update-project.json"))
        validate("catalog",scan.load(ROOT/"tools/inspector/builds.json"))
        validate("report",scan.load(r/"summary.json"))
        validate("tasks",scan.load(r/"tasks.json"))
        validate("page",self.invoke("status","--index",r))
        self.invoke("verify","--index",r,"--task",1,"--outcome","deferred","--note","test")
        validate("progress",scan.load(r/"progress.json"))
