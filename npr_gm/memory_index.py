"""R6-M3: private SQLite derived index. No canonical writes or model access.

A trusted host supplies already verified original receipt anchors and reviewed
projection records. This module checks continuity, not authenticity of Git.
One campaign per database. Rebuild on divergent original history.
"""
from dataclasses import dataclass,asdict
from contextlib import contextmanager
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from .memory_projection import Snapshot,Memory,Fact,Evidence,need,ident,number
from .episode_memory import EpisodeMemory,Event,Delivery,RelationChange,id_tuple

SHA=re.compile(r"[0-9a-f]{40}")
GENESIS="0"*40
SCHEMA=1
TYPES={"fact":Fact,"evidence":Evidence,"event":Event,"delivery":Delivery,"relation":RelationChange}
TUPLES={"evidence":("supersedes",),"delivery":("subjects","topics")}
MAX_BATCH=4096

@dataclass(frozen=True)
class Anchor:
    revision:int
    minute:int
    blob:str
    def __post_init__(self):
        need(number(self.revision) and number(self.minute) and isinstance(self.blob,str)
             and SHA.fullmatch(self.blob) is not None,"invalid_index_anchor")
        need((self.revision==0)==(self.blob==GENESIS),"invalid_index_anchor")

def canonical(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)

def digest(x):
    return hashlib.sha256(canonical(x).encode("utf-8")).hexdigest()

def unpack(kind,raw):
    v=json.loads(raw)
    for k in TUPLES.get(kind,()):v[k]=tuple(v[k])
    return TYPES[kind](**v)

def encode_record(record):
    kind=next((k for k,t in TYPES.items() if type(record) is t),None)
    need(kind is not None,"invalid_index_record")
    return kind,asdict(record)

DDL=(
 "CREATE TABLE meta (campaign TEXT NOT NULL, schema_version INTEGER NOT NULL)",
 "CREATE TABLE receipts (revision INTEGER PRIMARY KEY, minute INTEGER NOT NULL, blob TEXT UNIQUE NOT NULL, predecessor TEXT NOT NULL, payload_hash TEXT NOT NULL)",
 "CREATE TABLE records (id TEXT PRIMARY KEY, kind TEXT NOT NULL, revision INTEGER NOT NULL REFERENCES receipts(revision), actor TEXT NOT NULL, stamp INTEGER NOT NULL, raw TEXT NOT NULL)",
 "CREATE INDEX actor_time ON records(kind,actor,stamp,revision)",
 "CREATE TABLE tags (record_id TEXT NOT NULL REFERENCES records(id), family TEXT NOT NULL, tag TEXT NOT NULL, PRIMARY KEY(record_id,family,tag))",
 "CREATE INDEX tag_lookup ON tags(family,tag,record_id)"
)

class MemoryIndex:
    def __init__(self,path,campaign):
        p=Path(path).resolve()
        need("private_data" in p.parts[:-1] and p.suffix==".sqlite" and ident(campaign),"private_index_path_required")
        p.parent.mkdir(parents=True,exist_ok=True)
        self._db=sqlite3.connect(p,timeout=10,isolation_level=None)
        self._campaign=campaign
        try:
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.execute("PRAGMA synchronous=FULL")
            with self._transaction(write=True):
                tables=self._db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                if not tables:
                    for sql in DDL:self._db.execute(sql)
                    self._db.execute("INSERT INTO meta VALUES (?,?)",(campaign,SCHEMA))
                need(self._db.execute("SELECT campaign,schema_version FROM meta").fetchall()==[(campaign,SCHEMA)],"index_schema_or_campaign_mismatch")
                self._verify()
        except BaseException:
            self._db.close();raise
    def close(self):
        self._db.close()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
    @contextmanager
    def _transaction(self,*,write=False):
        self._db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield
            self._db.execute("COMMIT")
        except BaseException:
            self._db.execute("ROLLBACK");raise
    def _head(self):
        row=self._db.execute("SELECT revision,minute,blob FROM receipts ORDER BY revision DESC LIMIT 1").fetchone()
        return Anchor(*row) if row else Anchor(0,0,GENESIS)
    def head(self):
        return self._head()
    def _check_anchor(self,anchor):
        need(isinstance(anchor,Anchor) and anchor==self._head(),"index_anchor_mismatch")
    def _payload(self,revision):
        return [(kind,json.loads(raw)) for kind,raw in self._db.execute("SELECT kind,raw FROM records WHERE revision=? ORDER BY id",(revision,))]
    def _verify(self):
        need(self._db.execute("PRAGMA quick_check").fetchall()==[("ok",)],"index_integrity_failure")
        need(not self._db.execute("PRAGMA foreign_key_check").fetchall(),"index_reference_failure")
        prev=Anchor(0,0,GENESIS)
        for rev,minute,blob,pred,h in self._db.execute("SELECT revision,minute,blob,predecessor,payload_hash FROM receipts ORDER BY revision"):
            anchor=Anchor(rev,minute,blob)
            need(rev==prev.revision+1 and minute>=prev.minute and pred==prev.blob,"index_receipt_chain_mismatch")
            need(h==digest({"anchor":asdict(anchor),"predecessor":pred,"records":self._payload(rev)}),"index_payload_mismatch")
            prev=anchor
        # Validate secondary index fields against the same immutable payload.
        expected=set()
        records=[]
        for rid,kind,rev,actor,stamp,raw in self._db.execute("SELECT id,kind,revision,actor,stamp,raw FROM records"):
            r=unpack(kind,raw)
            need((rid,rev,actor,stamp)==self._columns(kind,r),"index_metadata_mismatch")
            records.append(r)
            expected.update(self._tags(kind,r))
        need(expected==set(self._db.execute("SELECT record_id,family,tag FROM tags")),"index_tags_mismatch")
        self._validate(records)
    @staticmethod
    def _columns(kind,r):
        return (r.id,r.revision,
                r.actor if kind in {"evidence","relation"} else r.recipient if kind=="delivery" else "",
                r.delivered if kind in {"evidence","delivery"} else r.occurred if kind=="event" else r.effective)
    @staticmethod
    def _tags(kind,r):
        if kind=="delivery":return [(r.id,f,t) for f,ts in (("subject",r.subjects),("topic",r.topics)) for t in ts]
        if kind=="evidence":return [(r.id,"topic",r.key)]
        if kind=="fact":return [(r.id,"key",r.key)]
        if kind=="relation":return [(r.id,"target",r.target)]
        return []
    @staticmethod
    def _validate(records):
        need(len({r.id for r in records})==len(records),"duplicate_index_record")
        return (Memory([r for r in records if type(r) is Fact],[r for r in records if type(r) is Evidence]),
                EpisodeMemory([r for r in records if type(r) is Event],[r for r in records if type(r) is Delivery],
                              [r for r in records if type(r) is RelationChange]))
    def _all(self):
        return [unpack(k,r) for k,r in self._db.execute("SELECT kind,raw FROM records ORDER BY revision,id")]
    def append(self,anchor,predecessor,records):
        """One reviewed receipt batch, atomic and idempotent on exact replay.

        Empty batch permitted (e.g. accepted OOC revision), no future records.
        Caller must first verify the original TURN/commit and review projections.
        """
        need(isinstance(anchor,Anchor) and anchor.revision>0 and isinstance(predecessor,str)
             and SHA.fullmatch(predecessor) is not None,"invalid_index_receipt")
        records=tuple(records)
        need(len(records)<=MAX_BATCH,"index_batch_limit")
        encoded=[]
        for r in records:
            kind,obj=encode_record(r)
            rid,rev,actor,stamp=self._columns(kind,r)
            need(rev==anchor.revision and number(stamp) and stamp<=anchor.minute,"record_outside_receipt")
            encoded.append((kind,obj))
        encoded.sort(key=lambda x:x[1]["id"])
        h=digest({"anchor":asdict(anchor),"predecessor":predecessor,"records":encoded})
        with self._transaction(write=True):
            prev=self._head()
            existing=self._db.execute("SELECT minute,blob,predecessor,payload_hash FROM receipts WHERE revision=?",(anchor.revision,)).fetchone()
            if existing is not None:
                need(existing==(anchor.minute,anchor.blob,predecessor,h),"index_receipt_conflict")
                return "already_indexed"
            need(anchor.revision==prev.revision+1 and predecessor==prev.blob and anchor.minute>=prev.minute,"index_receipt_chain_mismatch")
            self._validate(self._all()+list(records))
            self._db.execute("INSERT INTO receipts VALUES (?,?,?,?,?)",(anchor.revision,anchor.minute,anchor.blob,predecessor,h))
            for r in records:
                k,obj=encode_record(r);rid,rev,actor,stamp=self._columns(k,r)
                self._db.execute("INSERT INTO records VALUES (?,?,?,?,?,?)",(rid,k,rev,actor,stamp,canonical(obj)))
                self._db.executemany("INSERT INTO tags VALUES (?,?,?)",self._tags(k,r))
        return "indexed"
    def projection(self,anchor,snapshot):
        """Full host-only as-of projection, never a prompt. Reuse existing validators."""
        need(isinstance(snapshot,Snapshot),"invalid_snapshot")
        with self._transaction():
            self._check_anchor(anchor)
            need(snapshot.revision<=anchor.revision and snapshot.minute<=anchor.minute,"index_snapshot_outside_anchor")
            # Full prefix needed for supersession and relationship dependencies.
            records=[unpack(k,r) for k,r in self._db.execute("SELECT kind,raw FROM records WHERE revision<=? ORDER BY revision,id",(snapshot.revision,))]
            return self._validate(records)
    def find_deliveries(self,anchor,snapshot,*,actor,allowed,topics=(),subjects=(),required=(),limit=32):
        """Host-side exact tag index. Does not itself issue a grant or return text."""
        need(isinstance(snapshot,Snapshot) and ident(actor) and all(id_tuple(x) for x in (allowed,topics,subjects,required))
             and set(required)<=set(allowed) and type(limit) is int and 1<=limit<=64,"invalid_index_query")
        need(len(required)<=limit,"mandatory_index_budget")
        with self._transaction():
            self._check_anchor(anchor)
            need(snapshot.revision<=anchor.revision and snapshot.minute<=anchor.minute,"index_snapshot_outside_anchor")
            # SQL uses bound parameters; allowed IDs are intersected before ranking.
            available=set(allowed);matches={}
            for family,values in (("topic",topics),("subject",subjects)):
                for value in values:
                    sql="SELECT r.id,r.stamp,r.revision FROM tags t JOIN records r ON r.id=t.record_id WHERE t.family=? AND t.tag=? AND r.kind='delivery' AND r.actor=? AND r.stamp<=? AND r.revision<=?"
                    for rid,stamp,rev in self._db.execute(sql,(family,value,actor,snapshot.minute,snapshot.revision)):
                        if rid in available:
                            matches[rid]=(matches.get(rid,(0,stamp,rev))[0]+1,stamp,rev)
            for rid in required:
                row=self._db.execute("SELECT 1 FROM records WHERE id=? AND kind='delivery' AND actor=? AND stamp<=? AND revision<=?",(rid,actor,snapshot.minute,snapshot.revision)).fetchone()
                need(row is not None,"mandatory_index_unavailable")
            ranked=sorted((rid for rid in matches if rid not in required),key=lambda rid:(-matches[rid][0],-matches[rid][1],-matches[rid][2],rid))
            return tuple(sorted(required))+tuple(ranked[:limit-len(required)])
