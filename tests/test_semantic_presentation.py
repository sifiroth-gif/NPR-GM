import json
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from npr_gm.memory_index import MemoryIndex,Anchor,GENESIS
from npr_gm.memory_projection import Snapshot,ProjectionError,Evidence,Fact
from npr_gm.episode_memory import Event,Delivery
from npr_gm.context_assembly import Grants,Budget
from npr_gm.epistemic_context import build_epistemic
from npr_gm.semantic_presentation import fallback,record_review,reviewed_presentation,Finding,DIMENSIONS

class SemanticPresentationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.db=MemoryIndex(Path(tmp.name)/"private_data"/"mem.sqlite","demo")
        self.addCleanup(self.db.close)
        self.anchor=Anchor(1,10,"a"*40)
        def e(i,k,v,kind="report",actor="player"):
            return Evidence(i,actor,k,v,kind,10,1,"fixture","letter")
        self.db.append(self.anchor,GENESIS,[
            Fact("truth","door","CANON_SECRET",10,1,"fixture"),
            e("a","door","Дверь открыта"),e("b","door","Дверь заперта"),
            e("c","lamp",'Погасшая лампа с надписью "Вход"',"observation"),
            e("d","path","Вероятно, путь на север","inference"),
            e("e","cargo","Слух о шерсти"),e("f","cargo","WITHHELD"),
            e("g","cargo","NPC_SECRET","observation","npc"),
            Event("event",8,1,"INTERNAL","fixture"),
            Delivery("hist","event","player",10,1,"letter","Вчера обещали вернуть ключ","report",("clerk",),("door",)),
            Delivery("private","event","npc",10,1,"letter","PRIVATE","report",("clerk",),("door",))])
        self.topics=("door","lamp","path","cargo")
        self.labels={"door":"Дверь","lamp":"Лампа","path":"Путь","cargo":"Груз"}
        self.grants=Grants(("a","b","c","d","e","g"),(),("hist","private"),(),self.topics)
        self.count=lambda m:sum(len(x["content"]) for x in m)//3+1
        self.bound=self.build()
    def build(self,**kw):
        args=dict(player_id="player",grants=self.grants,budget=Budget(4096,512),
                  count=self.count,scene="Сцена",request="Заявка",topics=self.topics)
        return build_epistemic(self.db,self.anchor,Snapshot(1,10),**(args|kw))
    def args(self,**kw):
        return dict(current_anchor=self.anchor,player_id="player",grants=self.grants,
                    count=self.count,max_tokens=384,topics=self.topics)|kw
    def raw(self,**kw):
        return json.dumps({"schema":"npr-gm-epistemic-candidate/1","facts_used":["a","b","c","d"],
            "episodes_used":[],"scene_draft":"Голос за дверью стих."}|kw,ensure_ascii=False)
    def findings(self,verdict="pass"):
        return tuple(Finding(d,verdict,"Explicit fixture judgment, not human review") for d in DIMENSIONS)
    def review(self,raw=None,**kw):
        args=dict(reviewer="reviewer",generator="model",findings=self.findings())
        return record_review(self.db,self.bound,raw or self.raw(),**(args|kw),**self.args())
    def release(self,r,raw=None,**kw):
        return reviewed_presentation(self.db,self.bound,raw or self.raw(),
            review=r,**(dict(authorized_reviewer="reviewer",generator="model")|kw),**self.args())
    def test_fallback_attributed_conflict_inference_unknown(self):
        r=fallback(self.db,self.bound,public_labels=self.labels,**self.args())
        for s in ("сведения расходятся","Дверь открыта","Дверь заперта",
                  "Зафиксированное наблюдение","Зафиксированный вывод","недостаточно"):
            self.assertIn(s,r.text)
        for s in ("CANON_SECRET","WITHHELD","NPC_SECRET","PRIVATE","INTERNAL","Слух о шерсти","Вчера обещали"):
            self.assertNotIn(s,r.text)
        self.assertIn(json.dumps('Погасшая лампа с надписью "Вход"',ensure_ascii=False),r.text)
        self.assertFalse(r.committed);self.assertEqual(self.db.head(),self.anchor)
    def test_fallback_historical_only_explicit(self):
        r=fallback(self.db,self.bound,public_labels=self.labels,episode_ids=("hist",),**self.args())
        self.assertIn("Воспоминание о сообщении",r.text)
        self.assertIn("Вчера обещали вернуть ключ",r.text)
    def test_fallback_mandatory_episode(self):
        g=replace(self.grants,required_episodes=("hist",))
        b=self.build(grants=g)
        r=fallback(self.db,b,public_labels=self.labels,**self.args(grants=g))
        self.assertIn("Воспоминание о сообщении",r.text)
    def test_fallback_private_episode_rejected(self):
        for ids in (("private",),("absent",),("hist","hist")):
            with self.assertRaisesRegex(ProjectionError,"fallback_episode_unavailable"):
                fallback(self.db,self.bound,public_labels=self.labels,episode_ids=ids,**self.args())
    def test_fallback_label_validation(self):
        for labels in ({},{"door":"x"},self.labels|{"cargo":"x\ny"}):
            with self.assertRaisesRegex(ProjectionError,"invalid_public_labels"):
                fallback(self.db,self.bound,public_labels=labels,**self.args())
    def test_exact_reviewed_text(self):
        raw=self.raw(scene_draft="  Точный текст.\n")
        r=self.release(self.review(raw),raw)
        self.assertEqual(r.text,"  Точный текст.\n")
        self.assertFalse(r.committed);self.assertEqual(self.db.head(),self.anchor)
    def test_no_self_review(self):
        with self.assertRaisesRegex(ProjectionError,"reviewer_independence_required"):
            self.review(reviewer="model")
    def test_review_authority(self):
        with self.assertRaisesRegex(ProjectionError,"reviewer_not_authorized"):
            self.release(self.review(),authorized_reviewer="other")
    def test_review_no_fail_or_uncertain(self):
        for verdict in ("fail","uncertain"):
            r=self.review(findings=self.findings(verdict))
            with self.assertRaisesRegex(ProjectionError,"semantic_review_not_passed"):
                self.release(r)
    def test_all_dimensions_unique(self):
        f=self.findings()
        for bad in (f[:-1],f[:-1]+(f[0],),f[:-1]+(Finding(DIMENSIONS[-1],"pass",""),)):
            with self.assertRaisesRegex(ProjectionError,"invalid_semantic_findings"):
                self.review(findings=bad)
    def test_changed_text_invalidates_review(self):
        with self.assertRaisesRegex(ProjectionError,"semantic_review_binding_changed"):
            self.release(self.review(),self.raw(scene_draft="Другой текст."))
    def test_changed_episode_selection_invalidates_review(self):
        with self.assertRaisesRegex(ProjectionError,"semantic_review_binding_changed"):
            self.release(self.review(),self.raw(episodes_used=["hist"]))
    def test_changed_prompt_invalidates_review(self):
        r=self.review();b=self.build(request="Другая заявка")
        with self.assertRaisesRegex(ProjectionError,"semantic_review_binding_changed"):
            reviewed_presentation(self.db,b,self.raw(),review=r,authorized_reviewer="reviewer",
                generator="model",**self.args())
    def test_stale_review_and_fallback(self):
        r=self.review()
        self.db.append(Anchor(2,20,"b"*40),self.anchor.blob,[])
        with self.assertRaisesRegex(ProjectionError,"stale_bound_context"):
            self.release(r)
        with self.assertRaisesRegex(ProjectionError,"stale_bound_context"):
            fallback(self.db,self.bound,public_labels=self.labels,**self.args())
    def test_bad_structural_draft_cannot_be_reviewed(self):
        with self.assertRaisesRegex(ProjectionError,"epistemic_candidate_facts"):
            self.review(self.raw(facts_used=["a"]))
