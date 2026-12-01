import json
from pathlib import Path
import tempfile
import unittest
import zipfile
import npr_mobile as m

class AdapterTests(unittest.TestCase):
    def test_extract_and_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with zipfile.ZipFile(root/"ok.zip","w") as z:
                z.writestr("root/a/b","abc")
            m.extract(root/"ok.zip",root/"ok")
            self.assertEqual((root/"ok/a/b").read_text(),"abc")
            with zipfile.ZipFile(root/"bad.zip","w") as z:
                z.writestr("root/../escape","bad")
            with self.assertRaises(ValueError): m.extract(root/"bad.zip",root/"bad")
            self.assertFalse((root/"escape").exists())

    def test_anchor_and_candidate(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"recovery";p.mkdir()
            t={"schema":"npr-turn/2","id":"s01.text.001"}
            m.atomic(p/"TURN.json",t)
            n={"schema":"npr-next/1","cursor":t["id"],"next_id":"s01.text.002","turn_file":m.blob((p/"TURN.json").read_bytes()),"fold_errors":[]}
            m.atomic(p/"NEXT.json",n)
            self.assertEqual(m.anchor(p.parent)[0],n)
            candidate=json.dumps({"at":"0001-01-01T00:00:00","place":"test","gm":"scene","line":"line","d":{"scene":{"present":[]}}})
            turn,used=m.make_turn(n,"action",candidate,True)
            self.assertEqual(turn["review"]["predecessor"],n["cursor"])
            self.assertEqual(turn["id"],n["next_id"])
            self.assertEqual(turn["player"],"action")
            self.assertEqual(turn["chat"],"new")
            with self.assertRaises(ValueError):
                m.make_turn(n,"action",json.dumps(dict(json.loads(candidate),id="fake")),False)
            n["fold_errors"]=["broken"]
            m.atomic(p/"NEXT.json",n)
            with self.assertRaises(ValueError):m.anchor(p.parent)

    def test_storage_restored_on_error(self):
        class Fake:
            def _history(self,*a):return [1]
            def _head(self,*a):return "git"
        h=Fake()
        with self.assertRaises(RuntimeError):
            with m.local_storage(h):
                self.assertEqual(h._history(),[])
                self.assertEqual(h._head(),"")
                raise RuntimeError()
        self.assertEqual(h._history(),[1])
        self.assertEqual(h._head(),"git")


    def test_real_transaction_boundary_with_fake_engine(self):
        from unittest.mock import patch
        class Hot:
            def _history(self,*a): return []
            def _head(self,*a): return ""
            def _read_state(self,state):
                return {"cursor":{"id":m.load(state/"recovery/HOT.json")["cursor"]}},None
            def fold(self,state):
                t=m.load(state/"recovery/TURN.json")
                if t["gm"]=="FAIL": return {"applied":[],"errors":["test"]}
                n={"schema":"npr-next/1","cursor":t["id"],"next_id":"s01.text.003","fold_errors":[],
                   "turn_file":m.blob((state/"recovery/TURN.json").read_bytes())}
                m.atomic(state/"recovery/NEXT.json",n)
                m.atomic(state/"recovery/HOT.json",{"cursor":t["id"]})
                return {"applied":[t["id"]],"errors":[]}
        class Preflight:
            def inspect(self,*a,**k):return {"mechanical_ok":True,"errors":[],"review":[]}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);generation="00000000-0000-0000-0000-000000000001"
            state=root/"states"/generation;rec=state/"recovery";rec.mkdir(parents=True)
            (root/"code").mkdir()
            t={"schema":"npr-turn/2","id":"s01.text.001","gm":"old"}
            m.atomic(rec/"TURN.json",t)
            m.atomic(rec/"HOT.json",{"cursor":t["id"]})
            m.atomic(rec/"NEXT.json",{"schema":"npr-next/1","cursor":t["id"],"next_id":"s01.text.002","fold_errors":[],"turn_file":m.blob((rec/"TURN.json").read_bytes())})
            m.atomic(root/"current.json",{"generation":generation,"cursor":t["id"],"local_turns":0})
            candidate={"at":"0001-01-01T00:00:00","place":"place","gm":"FAIL","line":"line","d":{"scene":{"present":[]}}}
            with patch.object(m,"engines",return_value=(Hot(),Preflight())):
                with self.assertRaises(ValueError):m.commit(root,t["id"],"action",json.dumps(candidate))
                self.assertEqual(m.load(root/"current.json")["generation"],generation)
                self.assertEqual(len(list((root/"states").iterdir())),1)
                candidate["gm"]="accepted"
                out=json.loads(m.commit(root,t["id"],"action",json.dumps(candidate)))
                self.assertEqual(out["cursor"],"s01.text.002")
                self.assertEqual(out["last_reply"],"accepted")
                self.assertEqual(m.load(rec/"TURN.json"),t)
                with self.assertRaises(ValueError):m.commit(root,t["id"],"action",json.dumps(candidate))
                m.export_state(root,root/"backup.zip")
                with zipfile.ZipFile(root/"backup.zip") as z:
                    self.assertIn("state/recovery/TURN.json",z.namelist())
                    self.assertEqual(json.loads(z.read("state/recovery/TURN.json"))["gm"],"accepted")

if __name__=="__main__":unittest.main()
