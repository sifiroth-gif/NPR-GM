"""Android transport for the private Bleach campaign and its original engine."""
from array import array
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timedelta
import hashlib
import importlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
from types import SimpleNamespace
import uuid

from mobile_storage import restore, write_backup
from mobile_vectors import BleachIndex
from npr_mobile import (atomic, digest_file, exclusive, extract, ident, install_memory,
                        load, memory_encoder, require, safe_text, semantic_folder, verified_model)


def encoded(data):
    return json.dumps(data, ensure_ascii=False)


def engine(code):
    code = Path(code).resolve()
    entry = sys.modules.get("game_state_restore")
    if entry is not None and Path(entry.__file__).resolve().parent != code:
        previous = Path(entry.__file__).resolve().parent
        for name, module in tuple(sys.modules.items()):
            filename = getattr(module, "__file__", "")
            if filename and Path(filename).is_relative_to(previous):
                del sys.modules[name]
        if str(previous) in sys.path:
            sys.path.remove(str(previous))
    if str(code) not in sys.path:
        sys.path.insert(0, str(code))
    result = SimpleNamespace()
    for key, name in (("restore", "game_state_restore"), ("startup", "game_state_startup"),
                      ("checkpoint", "session_checkpoint"), ("world", "world_autonomy"),
                      ("gate", "gm_scene_gate"), ("guard", "gm_turn_guard"),
                      ("world_gate", "gm_world_preflight"), ("recall", "gm_scene_recall"),
                      ("hybrid", "gm_hybrid_recall"), ("rng", "rng_transaction"),
                      ("contours", "session_contours"), ("gateway", "gm_session_checkpoint_gateway"),
                      ("context", "gm_context")):
        module = importlib.import_module(name)
        require(Path(module.__file__).resolve().is_relative_to(code), "engine_origin")
        setattr(result, key, module)
    return result


def files(code, state):
    index = state/"source/INDEX.json"
    info = load(index)
    work = state/"restored/working"
    session = info["working_session"]
    require(re.fullmatch(r"III:S[1-9][0-9]{0,3}", session), "bleach_session")
    prefix = session.replace(":", "_")
    pub = state/"restored/published"
    original_manifest = code/"manifests/ACTIVE_BASELINE.json"
    manifest = original_manifest if info["accepted_head"] == "III:S43" else pub/"ACTIVE_BASELINE.json"
    return SimpleNamespace(index=index, session=session, head=pub/"HEAD.sqlite", history=pub/"HISTORY.sqlite",
                           original_manifest=original_manifest, manifest=manifest,
                           journal=work/(prefix+"_WORKING_JOURNAL.md"),
                           checkpoint=work/(prefix+"_SESSION_CHECKPOINT.json"),
                           runtime=work/(prefix+"_WORLD_RUNTIME.json"), notes=work/(prefix+"_NOTES.json"),
                           review=work/(prefix+"_EXPERIENCE_REVIEW.json"), local=state/"mobile")


def read_current(root):
    root = Path(root)
    info = load(root/"current.json")
    state = root/"states"/ident(info["generation"])
    name = info.get("code_dir", "code")
    if name != "code":
        require(name.startswith("code-"), "engine_missing")
        ident(name.removeprefix("code-"))
    code = root/name
    p = files(code, state)
    en = engine(code)
    current = en.checkpoint.continuation(p.journal, p.checkpoint, p.runtime)
    require(not current.get("prepared_response"), "bleach_pending_publication")
    return root, info, code, state, en, p, current


def init(root, snapshots):
    root, snapshots = Path(root), Path(snapshots)
    with exclusive(root):
        if (root/"current.json").is_file():
            return status(root)
        source = load(snapshots/"current.json")
        require(source.get("coherent") is True, "snapshot_unready")
        origin = snapshots/ident(source["snapshot_dir"])
        key = str(uuid.uuid4())
        state = root/"states"/key
        state.mkdir(parents=True)
        code = root/"code"
        if code.exists():
            shutil.rmtree(code)
        try:
            extract(origin/"main.zip", code)
            extract(origin/"state.zip", state/"source")
            extract(origin/"rng.zip", state/"rng-source")
            en = engine(code)
            p = files(code, state)
            en.restore.restore(state/"source", state/"restored", p.original_manifest)
            verified = en.startup.startup(state/"restored", p.index, p.original_manifest)
            require(not verified["publication_pending"], "bleach_pending_publication")
            p.local.mkdir()
            original_rng = state/"rng-source/rng_journal.json"
            if original_rng.stat().st_size:
                journal = en.rng.unpack(original_rng.read_bytes())
                require(all(t["state"] in ("committed", "retired") for t in journal["transactions"].values()),
                        "bleach_pending_rng")
                shutil.copyfile(original_rng, p.local/"rng_archive.json")
            atomic(root/"current.json", {"generation": key, "code_revision": source["code"],
                   "state_revision": source["state"], "rng_revision": source["rng"], "local_turns": 0})
        except BaseException:
            if not (root/"current.json").exists():
                shutil.rmtree(state, ignore_errors=True)
                shutil.rmtree(code, ignore_errors=True)
            raise
        return status(root)


def status(root):
    root, info, _, _, _, p, cur = read_current(root)
    last = p.local/"last.json"
    display = load(last) if last.is_file() else {"gm": cur["notes"]["last_scene"], "player": ""}
    return encoded({"cursor": p.session, "revision": info["generation"], "at": cur["notes"]["game_datetime"],
                    "local_turns": info["local_turns"], "last_reply": display["gm"],
                    "last_player": display["player"], "semantic_files": verified_model(semantic_folder(root)),
                    "semantic_index": index_path(root, info).is_file()})


class BleachEncoder:
    dimensions = 384

    def __init__(self, root):
        self.backend = memory_encoder(root)
        self.provenance = {"model": self.backend.id, "backend": "ONNX Android", "max_tokens": 512}
        self.hashes = load(semantic_folder(root)/"MODEL.json")["sha256"]
        self.fingerprint = hashlib.sha256(encoded([self.provenance, self.hashes]).encode()).hexdigest()

    def encode(self, texts, *, query=False):
        prefix = "query: " if query else "passage: "
        return [array("f", v) for v in self.backend([prefix+t for t in texts])]


def index_path(root, info):
    return Path(root)/"search"/(info["state_revision"]+".sqlite")


def build_index(root):
    root, info, _, state, en, p, _ = read_current(root)
    annotations = en.restore.verified_recall_annotations(state/"source", load(p.index))
    encoder = BleachEncoder(root)
    en.hybrid.build(p.history, p.manifest, index_path(root, info), encoder, annotations=annotations)
    return status(root)


def install_semantic(root):
    install_memory(root)
    return status(root)


@contextmanager
def historical_index(root, info, en, p):
    path = index_path(root, info)
    if not path.is_file() or not verified_model(semantic_folder(root)):
        yield None
    else:
        index = BleachIndex(path, BleachEncoder(root), en, en.hybrid.file_sha(p.history))
        with closing(index):
            yield index


def actors_from(notes, runtime):
    # The checkpoint uses stable IDs; display names can be resolved via the active program.
    pc = next((name for name, a in runtime["program"]["actors"].items() if a.get("role") == "player"), "arata")
    available = runtime["program"]["actors"]
    aliases = {str(row.get("name", key)).casefold(): key for key, row in available.items()}
    actors = [pc]
    for label in notes["present_npcs"]:
        value = label.casefold().strip()
        actor = aliases.get(value, value)
        require(re.fullmatch(r"[a-z][a-z0-9_:/.-]{0,120}", actor), "bleach_actor_identity")
        if actor not in actors:
            actors.append(actor)
    return actors


def create_package(en, p, cur, player, *, beats=()):
    notes = cur["notes"]
    runtime = en.world.load(p.runtime)
    actors = actors_from(notes, runtime)
    local = p.local/"entities.json"
    scene = {"at": notes["game_datetime"], "location": notes["location"], "present": actors,
             "entities": load(local) if local.is_file() else {}, "recent_dialogue_beats": list(beats)}
    mode = "ooc" if re.match(r"^\s*(ведущему|мастеру|ooc|вне игры)\s*:", player, re.I) else "auto"
    return {"scene": scene, "player_input": player, "input_mode": mode}, runtime


def gate_receipt(en, p, package, turn_id, hybrid=None, refs=()):
    scene = package["scene"]
    return en.gate.prepare(history=p.history, head=p.head, manifest=p.manifest, at=scene["at"],
                           turn_id=turn_id, location=scene["location"], actors=scene["present"],
                           actor_ids=scene["present"], package=package, world_runtime=p.runtime,
                           journal=p.journal, local_dialogue=not refs, references=refs, required=refs,
                           hybrid_index=hybrid if refs else None)


def next_id(info, p, cur):
    base_turns = len(cur["segments"]) - min(info["local_turns"], len(cur["segments"]))
    return f"{p.session}:T{base_turns+info['local_turns']+1:02d}"


def prepare(root, player):
    require(isinstance(player, str) and 1 <= len(player.strip()) <= 8000, "player_text")
    root, info, code, _, en, p, cur = read_current(root)
    package, runtime = create_package(en, p, cur, player)
    receipt = gate_receipt(en, p, package, next_id(info, p, cur))
    requirements = en.guard.player_requirements(player, package["input_mode"])
    pacing = receipt.get("adaptive_pacing_context") or {}
    context = {"scene": package["scene"], "requirements": requirements, "notes": cur["notes"],
               "world_clock": runtime["clock"], "pacing": pacing,
               "profiles": receipt.get("npc_portrayal_context", {}),
               "journal_tail": p.journal.read_text(encoding="utf-8")[-11000:]}
    if len(encoded(context).encode()) > 100000:
        context["journal_tail"] = context["journal_tail"][-3000:]
    rules = "\n\n".join(safe_text(code/"docs"/name, 55000) for name in ("GM_RULES.md", "CAMPAIGN_RULES.md"))
    system = (
        "Веди Bleach на русском. Аратой распоряжается только игрок. Секреты и технику проверки держи вне draft. "
        "Соблюдай исходные правила ниже, запись и проверки выполняет приложение. Верни один JSON. "
        "Для чтения: {\"requests\":[{\"op\":\"recall\",\"query\":\"точная тема прошлого\"}]}. "
        "Доступны read с path и start/end, и world_window с until для причинной границы, обоснованной текущей заявкой. "
        "Ответы на запросы являются сведениями. Не выдавай незнание за факт. "
        "Окончательный JSON: draft (сцена без отчёта), coverage (каждое действие: kind=action,index,excerpt; речь: kind=speech,excerpt), "
        "player_rendering (bridge_excerpt,no_added_voluntary_actions=true), npc_portrayal, dialogue_continuity, pacing_review, "
        "опционально recent_dialogue_beats, transitions, assertions, historical_review, notes_delta, dialogue, world. "
        "Скопируй точные короткие фрагменты draft для проверок. Учитывай требования docs/GM_TURN_GUARD.md, "
        "docs/ADAPTIVE_PACING.md, npc_scene_fidelity.py и gm_narrative_quality.py, доступные через read. "
        "Для OOC достаточно draft и пустых изменений. notes_delta может задать game_datetime, location, present_npcs, "
        "player_choice_pending; изменения обосновывай заявкой и сценой. world — только проверенный пакет "
        "решений из окна world_window, исходы до исполнения неизвестны. Важные ссылки historical_review: "
        "[{\"query\":\"тема из recall\",\"act\":\"III\",\"session\":43,\"lines\":[12,15]}]. "
        "Для тех же правил вне инструмента: не сочиняй знание NPC; учитывай только его доступ.\n\n" + rules)
    user = "Подтверждённое состояние и частный пакет ведущего:\n" + encoded(context) + "\n\nЗаявка:\n" + player
    return encoded({"cursor": info["generation"], "system": system, "user": user, "opened": []})


def recall(root, info, en, p, cur, query):
    require(isinstance(query,str) and 1 <= len(query.strip()) <= 180, "query_length")
    with historical_index(root, info, en, p) as index:
        report = en.recall.scene_recall(history=p.history, head=p.head, manifest=p.manifest,
                at=cur["notes"]["game_datetime"], references=[query], limit=4, hybrid_index=index,
                working_journal=p.journal)
    return report["anchors"][0]["source_candidates"]


def read_source(code, state, req):
    name = req.get("path", "")
    require(isinstance(name, str) and 1 <= len(name) <= 240 and "\\" not in name, "source_path")
    rel = PurePosixPath(name)
    require(not rel.is_absolute() and not any(x.startswith(".") for x in rel.parts), "source_path")
    require(rel.suffix in (".md", ".py", ".json", ".txt"), "source_type")
    base = state/"source" if rel.parts[0] in ("accepted", "derived", "working") else code
    path = (base/rel).resolve()
    require(path.is_relative_to(base.resolve()) and path.is_file() and path.stat().st_size < 8*1024**2, "source_unavailable")
    lines = path.read_text(encoding="utf-8").splitlines()
    first, last = req.get("start", 1), req.get("end", min(len(lines), 100))
    require(type(first) is int and type(last) is int and 1 <= first <= last <= len(lines) and last-first < 120, "source_range")
    excerpt = "\n".join(lines[first-1:last])
    require(len(excerpt) <= 12000, "source_budget")
    return {"path": name, "lines": [first, last], "sha256": digest_file(path), "text": excerpt}


def world_window(en, p, until, cur):
    runtime = en.world.load(p.runtime)
    actors = actors_from(cur["notes"], runtime)
    ceiling = datetime.fromisoformat(cur["notes"]["game_datetime"]) + timedelta(minutes=20)
    require(isinstance(until, str) and runtime["clock"] < until <= ceiling.isoformat(timespec="seconds"), "world_time")
    args = SimpleNamespace(journal=p.journal, until=until, scene_package=None, scene_journal=None,
                           head=p.head, present=actors)
    return en.contours.prepare_batch(args, runtime)


def resolve_requests(root, cursor, raw, previous_recalls=0):
    root, info, code, state, en, p, cur = read_current(root)
    require(info["generation"] == cursor, "stale_candidate")
    requests = json.loads(raw).get("requests")
    require(isinstance(requests, list) and 1 <= len(requests) <= 3, "requests")
    out, opened = [], []
    for req in requests:
        try:
            op = req["op"]
            if op == "read":
                result = read_source(code, state, req)
            elif op == "recall":
                require(previous_recalls < 3, "recall_limit")
                previous_recalls += 1
                question = req["query"]
                result = recall(root, info, en, p, cur, question)
                opened.append("recall:"+question)
            elif op == "world_window":
                result = world_window(en, p, req["until"], cur)
                opened.append("world:"+result["window_sha256"])
                # The engine retains the full window. Give the model the exact due fronts
                # and the associated participants, then permit addressed profile reads.
                used = set(result["present"])
                for line in result["lines"].values():
                    used.update(line.get("actors", []))
                result["actors"] = {key: value for key, value in result["actors"].items() if key in used}
                result.pop("npc_profile_workflow", None)
            else:
                raise ValueError("request_operation")
            require(len(encoded(result).encode()) <= 43000, "source_budget")
            out.append({"status": "ok", "value": result})
        except (ValueError, KeyError, TypeError, OSError):
            out.append({"status": "error", "reason": "source_unavailable_or_invalid"})
    return encoded({"responses": out, "opened": opened, "recalls": previous_recalls})


def checked(root, cursor, player, raw, opened):
    root, info, code, state, en, p, cur = read_current(root)
    require(info["generation"] == cursor, "stale_candidate")
    data = json.loads(raw)
    require(isinstance(data, dict) and isinstance(data.get("draft"), str) and 1 <= len(data["draft"].strip()) <= 16000, "gm_text")
    permitted = {"draft", "coverage", "player_rendering", "npc_portrayal", "dialogue_continuity", "pacing_review", "transitions",
                 "assertions", "recent_dialogue_beats", "historical_review", "notes_delta", "dialogue", "world"}
    require(set(data) <= permitted, "candidate_fields")
    beats = data.get("recent_dialogue_beats", [])
    require(isinstance(beats, list) and len(beats) <= 12, "dialogue_beats")
    package, runtime = create_package(en, p, cur, player, beats=beats)
    package.update((key, data[key]) for key in ("draft", "coverage", "player_rendering", "npc_portrayal",
                   "dialogue_continuity", "pacing_review", "transitions", "assertions") if key in data)
    grants = set(json.loads(opened)) if isinstance(opened, str) else set(opened)
    proofs = data.get("historical_review", [])
    require(isinstance(proofs, list) and len(proofs) <= 3, "source_grants")
    refs, reviewed = [], []
    for proof in proofs:
        question, act, session, span = (proof.get(k) for k in ("query", "act", "session", "lines"))
        require(isinstance(question, str) and "recall:"+question in grants and "|" not in question and
                isinstance(act,str) and re.fullmatch(r"[IVXLCDM]+|WORKING",act) and type(session) is int and
                isinstance(span,list) and len(span)==2 and all(type(x) is int for x in span), "source_grants")
        refs.append(question)
        reviewed.append(f"{question}|{act}|{session}|{span[0]}|{span[1]}")
    turn_id = next_id(info, p, cur)
    with historical_index(root, info, en, p) if refs else nullcontext() as index:
        receipt = gate_receipt(en, p, package, turn_id, index, refs)
    if refs:
        receipt = en.gate.review(receipt, reviewed)
    result = en.gate.verify(receipt, turn_id=turn_id, at=package["scene"]["at"], state=p.head, package=package)
    require(result["ready"], "preflight_rejected")
    proposal = data.get("notes_delta", {})
    require(isinstance(proposal, dict) and set(proposal) <= {"game_datetime", "location", "present_npcs", "player_choice_pending"}, "notes_delta")
    ooc = package["input_mode"] == "ooc"
    if ooc:
        require(not proposal and not data.get("world") and not data.get("transitions"), "ooc_mutation")
    else:
        proposal["last_scene"] = data["draft"][:4000]
    note = en.checkpoint.validate_light_delta(cur, proposal)
    world = data.get("world")
    if note["game_datetime"] != cur["notes"]["game_datetime"]:
        elapsed = (datetime.fromisoformat(note["game_datetime"]) - datetime.fromisoformat(cur["notes"]["game_datetime"])).total_seconds()
        require(0 < elapsed <= 1200, "bleach_time_boundary")
        if not world:
            en.world.sync(runtime, p.head, until=note["game_datetime"], present=package["scene"]["present"])
    dialogue = data.get("dialogue", cur["dialogue"])
    en.checkpoint.validate_dialogue(dialogue, cur["pending_operations"])
    if world:
        require(isinstance(world, dict) and isinstance(world.get("until"), str), "world_packet")
        window = world_window(en, p, world["until"], cur)
        require("world:"+window["window_sha256"] in grants and world.get("window_sha256") == window["window_sha256"], "world_window")
        require(world["until"] <= note["game_datetime"], "world_scene_boundary")
        if note["game_datetime"] > cur["notes"]["game_datetime"]:
            require(world["until"] == note["game_datetime"], "world_scene_boundary")
        world["journal_sha256"] = window["journal_sha256"]
    return SimpleNamespace(info=info, state=state, code=code, en=en, p=p, cur=cur, package=package,
                           gm=data["draft"], note=note, proposal=proposal, dialogue=dialogue,
                           scene_after=result["scene_after"], turn_id=turn_id, world=world, ooc=ooc)


def inspect(root, cursor, player, raw, opened="[]"):
    try:
        review = checked(root, cursor, player, raw, opened)
    except (ValueError, KeyError, TypeError) as exc:
        # Only the local model receives original checker details for repair.
        return encoded({"ok": False, "errors": 1, "feedback": [str(exc)[:1800]], "scene": ""})
    return encoded({"ok": True, "errors": 0, "manual_review": 1, "scene": review.gm})


@contextmanager
def local_rng(transaction, store):
    """Use the original transaction and CAS interface on private device storage."""
    previous = transaction.require_technical_mode

    def authority(test_only, archive):
        if test_only or archive is not store:
            return previous(test_only, archive)

    transaction.require_technical_mode = authority
    try:
        yield
    finally:
        transaction.require_technical_mode = previous


def pending_path(root):
    return Path(root)/"pending-world.json"


def commit(root, cursor, player, raw, opened="[]"):
    root = Path(root)
    with exclusive(root):
        review = checked(root, cursor, player, raw, opened)
        pending = pending_path(root)
        operation = {"cursor": cursor, "player": player, "raw": raw, "opened": opened,
                     "generation": str(uuid.uuid4())}
        if pending.is_file():
            previous = load(pending)
            if previous["generation"] == review.info["generation"]:
                pending.unlink()
            else:
                require(all(previous[k] == operation[k] for k in ("cursor", "player", "raw", "opened")), "bleach_retry_pending")
                operation = previous
        if review.world and not pending.exists():
            atomic(pending, operation)
        try:
            update(root, review, player, operation)
        except BaseException:
            if review.world:
                durable = root/("local-rng-"+operation["generation"]+".json")
                original = review.p.local/"rng_archive.json"
                if not durable.is_file() or (original.is_file() and digest_file(durable) == digest_file(original)):
                    pending.unlink(missing_ok=True)
                    durable.unlink(missing_ok=True)
            raise
        return status(root)


def resume(root):
    path = pending_path(root)
    if not path.is_file():
        return status(root)
    op = load(path)
    if op["generation"] == load(Path(root)/"current.json")["generation"]:
        path.unlink()
        return status(root)
    return commit(root, op["cursor"], op["player"], op["raw"], op["opened"])


def update(root, reviewed, player, operation):
    info, en = reviewed.info, reviewed.en
    key = ident(operation["generation"])
    stage = root/"states"/key
    if stage.exists():
        require(key != info["generation"], "stale_candidate")
        shutil.rmtree(stage)
    try:
        shutil.copytree(reviewed.state, stage)
        p = files(reviewed.code, stage)
        op_id = "mobile."+reviewed.turn_id.replace(":", ".").lower()+"."+key
        fragment = en.gateway.render_fragment({"operation_id": op_id, "source_ref": "npr-mobile:"+key,
                    "notes": reviewed.note, "player_input": player, "played_response": reviewed.gm})
        en.checkpoint.save_continuation(p.journal, p.checkpoint, p.runtime, notes_delta=reviewed.proposal,
                fragment=fragment.encode("utf-8"), operation_id=op_id, source_ref="npr-mobile:"+key,
                dialogue=reviewed.dialogue)
        if reviewed.world:
            apply_world(root, p, reviewed, key)
        if not reviewed.ooc:
            atomic(p.local/"entities.json", reviewed.scene_after or {})
        last = {"player": player, "gm": reviewed.gm, "at": reviewed.note["game_datetime"], "turn": reviewed.turn_id}
        (p.local/"turns").mkdir(exist_ok=True)
        atomic(p.local/"turns"/f"{info['local_turns']+1:08d}.json", last)
        atomic(p.local/"last.json", last)
        current = en.checkpoint.continuation(p.journal, p.checkpoint, p.runtime)
        require(current["notes"]["game_datetime"] == last["at"] and not current.get("prepared_response"), "bleach_cursor")
        require(load(root/"current.json")["generation"] == info["generation"], "concurrent_local_write")
        atomic(root/"current.json", dict(info, generation=key, previous=info["generation"],
                                         local_turns=info["local_turns"]+1))
    except BaseException:
        if load(root/"current.json")["generation"] != key:
            shutil.rmtree(stage, ignore_errors=True)
        raise
    pending_path(root).unlink(missing_ok=True)
    (root/("local-rng-"+key+".json")).unlink(missing_ok=True)
    prior = info.get("previous")
    if prior and prior not in (info["generation"], key):
        shutil.rmtree(root/"states"/ident(prior), ignore_errors=True)


def apply_world(root, p, reviewed, key):
    """Bind decisions to the original window and append file, then execute once."""
    en = reviewed.en
    runtime = en.world.load(p.runtime)
    decisions = dict(reviewed.world, journal_sha256=digest_file(p.journal))
    decision_file = p.local/"decisions.json"
    atomic(decision_file, decisions)
    atomic(p.notes, reviewed.note)
    original_archive = p.local/"rng_archive.json"
    durable = root/("local-rng-"+key+".json")
    store = en.rng.FileRecoveryStore(durable)
    if not durable.exists() and original_archive.is_file():
        store.compare_and_swap(None, original_archive.read_bytes())
    args = SimpleNamespace(journal=p.journal, notes=p.notes, checkpoint=p.checkpoint, runtime=p.runtime,
            history=p.history, manifest=p.manifest, decisions=decision_file, ledger=p.local/"rng_ledger.json",
            review=None, scene_package=None, scene_journal=None, head=p.head, rng_archive=store,
            actor=reviewed.package["scene"]["present"], present=reviewed.package["scene"]["present"])
    # The protected store is outside staging, so a stopped process retains the
    # same reservation before the first draw. Retrying rebuilds identical inputs.
    with local_rng(en.rng, store):
        en.contours.execute_batch(args, runtime)
    continuation = en.checkpoint.continuation_path(p.checkpoint)
    if continuation.is_file():
        continuation.rename(p.local/("continuation-before-"+key+".json"))
    if durable.is_file():
        shutil.copyfile(durable, original_archive)


def install_state_view(code, state, meta):
    from mobile_storage import revision
    en = engine(code)
    p = files(code, state)
    index = load(p.index)
    for key in ("HEAD.sqlite", "HISTORY.sqlite"):
        en.restore.sqlite_ok(p.head.parent/key)
    cfg = load(p.manifest)["stage5_publication"]
    for path, digest in ((p.head, "head_sha256"), (p.history, "history_sha256")):
        require(digest_file(path) == cfg[digest], "bleach_accepted_hash")
    require(en.gate.current_head(p.head) == cfg["head"], "bleach_head")
    saved = en.checkpoint.continuation(p.journal, p.checkpoint, p.runtime)
    runtime = en.world.load(p.runtime)
    require(saved["notes"]["session_id"] == index["working_session"] == runtime["session_id"]
            and runtime["base_head"] == cfg["head"] and not saved.get("prepared_response"), "bleach_cursor")
    journal = p.local/"rng_archive.json"
    if journal.is_file():
        en.rng.unpack(journal.read_bytes())
    return {"rng_revision": revision(meta.get("rng_revision"))}


def export_state(root, destination):
    with exclusive(root):
        require(not pending_path(root).exists(), "bleach_retry_pending")
        _, info, code, state, _, _, _ = read_current(root)
        return write_backup(destination, dict(info, format="bleach-mobile-original/1"), {"state": state, "code": code})


def restore_state(root, source, trusted_zip, replace=False):
    with exclusive(root):
        require(not pending_path(root).exists(), "bleach_retry_pending")
        restore(root, source, trusted_zip, replace, ("bleach-mobile-original/1",), install_state_view)
        return status(root)


def history(root):
    _, _, _, _, _, p, cur = read_current(root)
    turns = sorted((p.local/"turns").glob("*.json"))[-12:]
    result = []
    for path in turns:
        t = load(path)
        result.append({"source": t["turn"], "text": t["player"]+"\n\n"+t["gm"]})
    if not result:
        result.append({"source": p.session, "text": cur["notes"]["last_scene"]})
    return encoded({"hits": result})


def search(root, query):
    root, info, _, _, en, p, cur = read_current(root)
    hits = recall(root, info, en, p, cur, query)
    return encoded({"hits": [{"source": f"{item['document']} · {item['lines'][0]}–{item['lines'][1]}",
                               "text": item["excerpt"]} for item in hits
                              if item.get("canonical_status", "accepted") in ("accepted", "working_unaccepted")]})
