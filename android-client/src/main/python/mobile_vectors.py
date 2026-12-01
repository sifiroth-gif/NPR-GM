"""Portable reader for the original Bleach project's derived SQLite vectors."""
from array import array
import json
from math import fsum, isfinite

from npr_mobile import require


class BleachIndex:
    def __init__(self, path, encoder, engine, expected_history):
        self.encoder = encoder
        self.db = engine.context.readonly(path)
        self.words = engine.hybrid.legacy
        try:
            self.meta = {key: json.loads(value) for key, value in self.db.execute("SELECT key,value FROM cache_meta")}
            require(self.meta.get("format") == engine.hybrid.FORMAT and self.meta.get("history_sha256") == expected_history
                    and self.meta.get("encoder_sha256") == encoder.fingerprint, "bleach_index_revision")
        except BaseException:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def search(self, query, *, limit=9, act=None, session=None, subjects=(), actor=None, at=None):
        require(1 <= limit <= 30, "recall_limit")
        q = self.encoder.encode([query], query=True)[0]
        scores = {}
        sql = "SELECT id,annotation,embedding FROM passages WHERE 1=1"
        args = []
        for field, value in (("act", act), ("session", session)):
            if value is not None:
                sql += f" AND {field}=?"
                args.append(value)
        for row in self.db.execute(sql, args):
            info = json.loads(row["annotation"])
            if info["canonical_status"] != "accepted" or info["superseded_by"]:
                continue
            if subjects and not set(subjects) <= set(info["subjects"]):
                continue
            if actor is not None:
                # Actor-scoped queries need masking before similarity. The Android GM
                # uses the original actor knowledge projection for personal facts.
                continue
            if at is not None and (info["event_time"] is None or info["event_time"] > at):
                continue
            embedding = array("f")
            embedding.frombytes(row["embedding"])
            require(len(embedding) == self.encoder.dimensions, "bleach_index_vector")
            score = fsum(a*b for a,b in zip(q, embedding))
            require(isfinite(score), "bleach_index_vector")
            scores[row["id"]] = score
        dense = sorted(scores, key=lambda row: (-scores[row],row))[:60]
        words = list(dict.fromkeys(self.words.stem(word) for word in self.words.tokens(query) if len(word)>1))[:12]
        lexical = []
        if words and scores:
            fts = " OR ".join('"'+word.replace('"','')+'"*' for word in words)
            for row in self.db.execute("SELECT rowid FROM recall_fts WHERE recall_fts MATCH ? ORDER BY bm25(recall_fts),rowid", (fts,)):
                if row[0] in scores:
                    lexical.append(row[0])
                    if len(lexical) == 60:
                        break
        fusion = {}
        for ordered in (dense, lexical):
            for rank, ident in enumerate(ordered, 1):
                fusion[ident] = fusion.get(ident, 0) + 1/(60+rank)
        candidates = sorted(fusion, key=lambda ident: (-fusion[ident],ident))[:60]
        if not candidates:
            return {"audience":"GM_ONLY", "method":"fts5_e5_rrf", "evidence":[]}
        marks = ",".join("?" for _ in candidates)
        rows = {r["id"]:r for r in self.db.execute(f"SELECT * FROM passages WHERE id IN ({marks})", candidates)}

        def rank(ident):
            text = self.words.tokens(rows[ident]["text"])
            coverage = len(set(words) & {self.words.stem(word) for word in text}) / max(1,len(words))
            return 0.55*scores[ident]+7.5*fusion[ident]+0.20*coverage

        found = []
        seen = set()
        for ident in sorted(candidates,key=lambda value: (-rank(value),-fusion[value],value)):
            r=rows[ident]
            if r["stable_id"] in seen or not r["text"].strip():
                continue
            seen.add(r["stable_id"])
            found.append({"reference": {"stable_id":r["stable_id"],"act":r["act"],"session":r["session"],
                        "document":r["document"],"source_sha256":r["source_sha256"],"line_range":[r["start_line"],r["end_line"]]},
                        "chunk_sha256":r["chunk_sha256"],"char_range":json.loads(r["char_range"]),"excerpt":r["text"],
                        "candidate_only":True,"claim_confirmed":False,"canonical_status":"accepted","superseded_by":[],
                        "awareness":"GM_candidate_not_NPC_knowledge"})
            if len(found)==limit:
                break
        return {"audience":"GM_ONLY", "method":"fts5_e5_rrf", "evidence":found}
