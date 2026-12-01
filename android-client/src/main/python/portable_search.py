"""Local hybrid retrieval over the original NPR journal, with exact source links."""
from array import array
from contextlib import closing
import json
from math import fsum
from pathlib import Path
import re
import sqlite3

from npr_mobile import (E5_REVISION, memory_encoder, semantic_folder, verified_model)


SCHEMA = """
CREATE TABLE IF NOT EXISTS indexed(seq INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS vectors(seq INTEGER NOT NULL, offset INTEGER NOT NULL,
    vector BLOB NOT NULL, PRIMARY KEY(seq, offset));
"""


def passages(text):
    for start in range(0, len(text), 760):
        yield start, text[start:start+900]


def cache_path(root):
    return Path(root) / ("memory-" + E5_REVISION[:8] + "-v2.sqlite")


def review_inputs(con, ids=None):
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='local_review_inputs' AND type='table'").fetchone():
        return {}
    sql = "SELECT id,player_text FROM local_review_inputs"
    if ids is not None:
        if not ids:
            return {}
        sql += " WHERE id IN (" + ",".join("?" for _ in ids) + ")"
    return {row["id"]: row["player_text"] for row in con.execute(sql, ids or ())}


def index_count(root):
    path = cache_path(root)
    if not path.is_file():
        return 0
    try:
        with closing(sqlite3.connect(path)) as con:
            return con.execute("SELECT count(*) FROM indexed").fetchone()[0]
    except sqlite3.DatabaseError:
        return 0


def synchronize(root, game, compaction, encoder, *, per_pass=10, complete=False):
    path = cache_path(root)
    with closing(sqlite3.connect(path)) as cache:
        cache.executescript(SCHEMA)
        last = cache.execute("SELECT COALESCE(max(seq), 0) FROM indexed").fetchone()[0]
        while True:
            with game.connection() as con:
                rows = con.execute("SELECT * FROM journal WHERE seq>? ORDER BY seq LIMIT ?", (last, per_pass)).fetchall()
                if not rows:
                    break
                original = [compaction.recover(con, row) for row in rows]
                review_ids = [row["id"] for row in original if row["id"].startswith("ooc.")]
                reviews = review_inputs(con, review_ids) if review_ids else {}
            parts = [(row["seq"], offset, fragment) for row in original
                     for offset, fragment in passages((reviews.get(row["id"], row["player_input"]) + "\n" + row["body"]).strip())]
            vectors = []
            for i in range(0, len(parts), 12):
                batch = parts[i:i+12]
                encoded = encoder(["passage: " + item[2] for item in batch])
                vectors.extend((item[0], item[1], array("f", v).tobytes()) for item, v in zip(batch, encoded, strict=True))
            with cache:
                cache.executemany("INSERT INTO vectors VALUES (?, ?, ?)", vectors)
                cache.executemany("INSERT INTO indexed VALUES (?)", [(row["seq"],) for row in rows])
            last = rows[-1]["seq"]
            if not complete:
                break
        return cache.execute("SELECT count(*) FROM indexed").fetchone()[0]


def superseded(game, seq):
    with game.connection() as con:
        return bool(con.execute("""
            SELECT 1 FROM memory m JOIN memory later ON later.key=m.key AND later.seq>m.seq
            WHERE m.seq=? UNION ALL SELECT 1 FROM journal_corrections WHERE source=? LIMIT 1
        """, (seq, seq)).fetchone())


def find(root, game, compaction, query, *, audience, limit=8):
    matches = {}
    with game.connection() as con:
        visibility = {row["seq"]: (row["kind"], row["id"]) for row in con.execute(
            "SELECT seq,kind,id FROM journal" + (" WHERE visibility='player_known'" if audience == "player" else ""))}
        reviews = review_inputs(con)
    by_ref = {value: key for key, value in visibility.items()}
    try:
        lexical = game.search(query, audience=audience, mode="any", limit=24)
    except ValueError:
        lexical = []
    for rank, match in enumerate(lexical, 1):
        key = by_ref.get((match["kind"], match["id"]))
        if key is not None:
            matches[key] = [1 / (60 + rank), 0]
    terms = set(re.findall(r"\w+", query.casefold()))
    reviewed = [(len(terms.intersection(re.findall(r"\w+", player.casefold()))), by_ref.get(("event", ident)))
                for ident, player in reviews.items()]
    reviewed = sorted(((score, seq) for score, seq in reviewed if score and seq is not None), reverse=True)
    for rank, (_, seq) in enumerate(reviewed[:24], 1):
        matches.setdefault(seq, [1 / (60 + rank), 0])
    semantic_on = False
    if verified_model(semantic_folder(root)) and visibility:
        try:
            encoder = memory_encoder(root)
            synchronize(root, game, compaction, encoder)
            query_vector = encoder(["query: " + query])[0]
            dense = {}
            with closing(sqlite3.connect(cache_path(root))) as cache:
                for seq, position, data in cache.execute("SELECT seq,offset,vector FROM vectors"):
                    if seq not in visibility:
                        continue
                    vector = array("f")
                    vector.frombytes(data)
                    score = fsum(a*b for a, b in zip(vector, query_vector, strict=True))
                    if seq not in dense or score > dense[seq][0]:
                        dense[seq] = (score, position)
            for rank, (key, (score, offset)) in enumerate(sorted(dense.items(), key=lambda p: -p[1][0])[:24], 1):
                hit = matches.setdefault(key, [0, offset])
                hit[0] += 1 / (60 + rank)
                hit[1] = offset
            semantic_on = True
        except (ValueError, OSError, sqlite3.Error, RuntimeError):
            # The journal remains readable if a derived index or model is unavailable.
            pass
    result = []
    for seq, (_, offset) in sorted(matches.items(), key=lambda row: (-row[1][0], -row[0]))[:limit]:
        kind, ident = visibility[seq]
        source = game.entry(kind, ident, audience=audience)
        raw = (reviews.get(ident, source.get("player_input", "")) + "\n" + source["text"]).strip()
        if not offset:
            spot = raw.casefold().find(query.casefold())
            if spot >= 240:
                offset = spot - 120
        result.append({"ref": f"{kind}:{ident}", "source": f"Сессия {source['session']} · {ident}",
                       "at": source["at"], "text": raw[offset:offset+640], "superseded": superseded(game, seq)})
    return result, "Смысл и слова" if semantic_on else "По словам"
