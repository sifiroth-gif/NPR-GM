"""Standalone campaigns backed by the pinned original NPR SQLite engine."""
from contextlib import contextmanager
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
import uuid

import mobile_engine
from mobile_storage import backup_metadata, read_component, write_backup
from npr_mobile import atomic, exclusive, ident, install_memory, load, memory_encoder, require, semantic_folder, verified_model
import portable_search

FORMAT = "npr-mobile-local/1"
OOC = re.compile(r"^\s*(?:мастеру|ведущему|вне игры|ooc|gm)\s*:", re.I)
PLAYER = "hero"
GUIDANCE = "guidance"
START = "0001-01-01T08:00:00"
MEMORY_PAGE = 40


def encoded(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False)


def core(root):
    root = Path(root)
    ident(root.name)
    return mobile_engine.packages(root.parent.parent)


def game(root):
    return core(root)[0].Campaign(Path(root) / "campaign.sqlite")


def create(base, engine_archive, title, hero, location, premise):
    base = Path(base)
    mobile_engine.install(base, engine_archive)
    engine, world, *_ = mobile_engine.packages(base)
    title = world.text_value(title.strip(), "campaign title", 120)
    hero = world.text_value(hero.strip(), "hero name", 120)
    location = world.text_value(location.strip() or "Начало истории", "start location", 220)
    if premise.strip():
        world.text_value(premise, "campaign premise", 6000)
    campaign_id = str(uuid.uuid4())
    parent = base / "worlds"
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        stage = Path(tmp) / "campaign"
        stage.mkdir()
        engine.Campaign.create(stage / "campaign.sqlite", {
            "id": campaign_id, "title": title, "start_at": START, "location": location,
            "player": {"id": PLAYER, "name": hero}, "rules": {"initial_premise": premise.strip()},
        })
        atomic(stage / "campaign.json", {"id": campaign_id, "title": title, "hero": hero})
        stage.rename(parent / campaign_id)
    return encoded({"id": campaign_id})


def status(root):
    current_game = game(root)
    public = current_game.context(recent=1)
    turns = public["recent"]
    last = turns[-1] if turns else {}
    with current_game.connection() as con:
        rows = con.execute("SELECT count(*) FROM journal WHERE kind='turn'").fetchone()[0]
        side = con.execute("""
            SELECT id,body,revision FROM journal WHERE kind='event' AND id LIKE 'ooc.%'
            ORDER BY seq DESC LIMIT 1
        """).fetchone()
        working = current_game._pending_context(con, con.execute("SELECT * FROM pending").fetchone())
    gm, player = last.get("text", ""), last.get("player_input", "")
    if side is not None and side["revision"] > last.get("revision", -1):
        gm, player = side["body"], reviewed_input(current_game, side["id"]) or "Вне игры"
    info = public["campaign"]
    if not gm:
        gm = info["rules"].get("initial_premise", "")
    result = {"title": info["title"], "cursor": "Сессия " + str(public["session"]), "at": public["at"],
              "revision": public["revision"], "local_turns": rows, "last_reply": gm, "last_player": player,
              "semantic_files": verified_model(semantic_folder(root)),
              "indexed": portable_search.index_count(root)}
    if working and "draft_sha" in working:
        packet = working["packet"]
        result["pending_draft"] = {"cursor": f"{working['base_revision']}:{working['turn_id']}",
            "player": packet["player_input"], "scene": packet["text"], "ticket": encoded({"draft_sha": working["draft_sha"]})}
    return encoded(result)


def note_rows(root, *, mode="active", key=None, limit=80):
    _, _, continuity, _, _, _ = core(root)
    with game(root).connection() as con:
        return continuity.notes(con, audience="player", key=key, history=(mode == "history"), limit=limit)


def memory_view(root, key="", page=0):
    _, _, continuity, _, _, _ = core(root)
    offset = page * MEMORY_PAGE
    with game(root).connection() as con:
        revision = con.execute("SELECT revision FROM campaign").fetchone()[0]
        rows = continuity.notes(con, audience="player", key=key or None, history=bool(key),
                                limit=offset + MEMORY_PAGE + 1)[offset:]
    return encoded({"rows": rows[:MEMORY_PAGE], "revision": revision, "more": len(rows) > MEMORY_PAGE})


def facts_view(root, subject="", name="", page=0):
    current_game = game(root)
    offset = page * MEMORY_PAGE
    limit = MEMORY_PAGE + 1
    with current_game.connection() as con:
        revision = con.execute("SELECT revision FROM campaign").fetchone()[0]
        if subject:
            entries = con.execute("""
                SELECT j.id,j.session,j.at,op.value FROM journal j, json_each(j.details,'$.operations') AS op
                WHERE j.visibility='player_known' AND json_extract(op.value,'$.subject')=?
                  AND json_extract(op.value,'$.name')=? AND json_extract(op.value,'$.op') IN ('set_fact','delete_fact')
                  AND (json_extract(op.value,'$.op')='delete_fact' OR json_extract(op.value,'$.visibility')='player_known')
                ORDER BY j.seq DESC LIMIT ? OFFSET ?
            """, (subject, name, limit, offset))
            rows = []
            for row in entries:
                op = json.loads(row["value"])
                rows.append({"key": name, "subject": subject, "text": encoded(op.get("value")),
                             "session": row["session"], "at": row["at"], "source_event": row["id"],
                             "status": "retracted" if op["op"] == "delete_fact" else "open"})
        else:
            rows = [{"key": row["name"], "subject": row["subject"], "text": row["value_json"],
                     "source_event": row["source_event"]} for row in con.execute("""
                         SELECT f.* FROM facts f LEFT JOIN journal j ON j.kind='event' AND j.id=f.source_event
                         WHERE f.visibility='player_known' AND j.visibility='player_known'
                         ORDER BY j.seq DESC, f.subject, f.name LIMIT ? OFFSET ?
                    """, (limit, offset))]
    return encoded({"rows": rows[:MEMORY_PAGE], "revision": revision, "more": len(rows) > MEMORY_PAGE})


def revise_fact(root, revision, subject, name, previous, raw, retract=False):
    current_game = game(root)
    _, world, *_ = core(root)
    world.id_value(subject, "fact subject")
    world.id_value(name, "fact name")
    with exclusive(root):
        current = current_game.context(recent=0)
        require(current["revision"] == revision, "stale_candidate")
        with current_game.connection() as con:
            visible = con.execute("""
                 SELECT 1 FROM facts f JOIN journal j ON j.kind='event' AND j.id=f.source_event WHERE f.subject=?
                 AND f.name=? AND f.source_event=? AND f.visibility='player_known' AND j.visibility='player_known'
            """, (subject, name, previous)).fetchone()
        require(visible is not None, "memory_revision")
        operation = {"op": "delete_fact" if retract else "set_fact", "subject": subject, "name": name}
        if not retract:
            world.text_value(raw, "fact value", 2700)
            try:
                value = json.loads(raw)
            except json.JSONDecodeError:
                value = raw
            operation.update(value=value, visibility="player_known")
        text = f"Поправка игрока · {subject} / {name}: " + ("отозвано" if retract else raw)
        event_id = "edit." + uuid.uuid4().hex
        current_game.record_review({"id": event_id, "at": current["at"], "summary": text, "visibility": "player_known",
                                    "source_ref": "local-player:" + event_id, "based_on": [previous],
                                    "operations": [operation]}, revision)
        return facts_view(root)


def note_shape(text, category, key, subject, state, authority, previous=None):
    row = {"op": "remember", "key": key, "category": category, "subject": subject, "status": state,
           "authority": authority, "text": text, "visibility": "player_known"}
    if previous is not None:
        row["previous"] = previous
    return row


def revise_note(root, revision, key, previous, title, body, guide, retract=False):
    current_game = game(root)
    _, world, continuity, *_ = core(root)
    with exclusive(root):
        current = current_game.context(recent=0)
        require(current["revision"] == revision, "stale_candidate")
        prior = note_rows(root, mode="history", key=key, limit=1) if key else []
        require((bool(prior) == bool(key)) and (not prior or previous == prior[0]["source_event"]), "memory_revision")
        if retract:
            require(prior and prior[0]["status"] != "retracted", "memory_missing")
            text = prior[0]["text"]
        else:
            title = world.text_value(title.strip(), "memory title", 120)
            body = world.text_value(body.strip(), "memory body", 2700)
            text = title + "\n" + body
        if prior:
            subject, category = prior[0]["subject"], prior[0]["category"]
        else:
            subject, category, key = GUIDANCE if guide else "world", "canon", "note." + uuid.uuid4().hex
        source = "edit." + uuid.uuid4().hex
        change = note_shape(text, category, key, subject, "retracted" if retract else "open", "player", previous or None)
        continuity.validate_note(change)
        current_game.record_review({"id": source, "at": current["at"], "summary": text,
                                    "visibility": "player_known", "source_ref": "local-player:" + source,
                                    "operations": [change]}, revision)
        return status(root)


def cursor_for(revision, player):
    prefix = "ooc" if OOC.match(player) else "turn"
    tag = hashlib.sha256(player.encode("utf-8")).hexdigest()[:20]
    return f"{revision}:{prefix}.{revision+1}.{tag}"


def anchor(root, cursor):
    require(isinstance(cursor, str) and re.fullmatch(r"\d{1,15}:(?:turn|ooc)\.\d{1,16}\.[0-9a-f]{20}", cursor), "stale_candidate")
    sequence, turn_id = cursor.split(":", 1)
    current_game = game(root)
    current = current_game.context(audience="gm", recent=0)
    require(current["revision"] == int(sequence), "stale_candidate")
    return current_game, current, turn_id


def offset_time(at, seconds):
    require(type(seconds) is int and 0 <= seconds <= 31622400, "world_time")
    try:
        return (datetime.fromisoformat(at) + timedelta(seconds=seconds)).isoformat(timespec="seconds")
    except OverflowError as exc:
        raise ValueError("world_time") from exc


SYSTEM = """Веди самостоятельную литературную кампанию на русском. Меняй темп по ходу событий и запросам игрока. Игрок один распоряжается героем hero. Его добровольный выбор, намерения, реплики и внутреннюю речь не додумывай. Мир и NPC действуют из своих целей и знаний. Поддерживай отдельные мотивы, обязательства, память опыта и инициативу NPC. Знание рассказчика не делает сведения доступными NPC или герою.

Сведения игрока из player_guidance имеют высший приоритет. Запись об ошибке, сомнении или старой версии не является текущим фактом. Если факт важен, открой его источник. Длинные беседы могут идти без смены темпа. Если бытовой эпизод повторяется и уже есть подходящая причина, развивай её. Откликайся на действия игрока последствиями. Не подгоняй их под заранее выбранный исход. При заявке на большой интервал проверь ближайшие обязательства в мире. Оставляй существенное решение игроку. Не вставляй механические квитанции и частные планы в прозу.

Возвращай один JSON. Если нужны локальные данные, отправь отдельный запрос {"requests":[{"op":"recall","query":"тема"}]}. В итоговом ответе убери поле requests. Другие операции чтения: entry с ref (из поиска), npc с id, world с seconds (интервал прогноза), note с key (карточка и её версии). Для рискованного игрового действия возможен {"requests":[{"op":"roll","id":"attempt","purpose":"..."}]}; приложение бросит d20. Открытие кампании и обращение вне игры обходятся без бросков.

Итог игрового хода: {"draft":"...","seconds":0,"beat":"discovery","location":"...","present":["npc-id"],"events":[],"memory":[]}. seconds — время от текущей отметки, ноль допустим. beat: routine, character, discovery, decision, conflict, consequence, transition, combat. Не перечисляй отсутствующих. Только draft будет показан как сцена.

Событие: {"seconds":0,"summary":"...","visibility":"player_known","operations":[...]}. Скрытое событие имеет visibility=gm_only. Разрешены исходные операции NPR. Новый NPC: {"op":"upsert_npc","npc":{"id":"npc-id","name":"...","profile":{"goal":"...","values":"...","fear":"..."}}}. Менять существующий профиль можно через update_npc с id, previous, changes и event.based_on с подтверждённым источником. Факт: {"op":"set_fact","subject":"...","name":"...","value":"...","visibility":"player_known"}. Знание NPC — set_belief с actor, topic, belief, evidence, certainty, visibility. Событие указывает witnesses и при сообщении — knowledge_routes. Не приписывай герою мысли. План NPC: start_process (id, owner, goal, due_at, visibility, notes) и configure_process (id, plan с premise и options). Вариант options имеет id, intent, status, outcome, при status=active ещё delay_seconds. Исполняй только подходящий вариант: take_process_step с process, option, plan_source, reason на due_at. Событие и его время должны соответствовать открытому состоянию. Если граница впереди и игрок ещё ничего не сделал, остановись у неё.

memory — адресные заметки. Когда сцена устанавливает устойчивый факт, обязательство, изменение отношений или открывает важную сюжетную нить, запиши это в memory. Для каждой записи укажи key, category (canon, thread, commitment, scene, session, npc, gap), subject, text, status (open, resolved, retracted) и visibility. Для записи player_known укажи evidence — точную цитату из draft, подтверждающую заметку. Для нового ключа используй короткий латинский ID. При изменении укажи тот же key и previous — ID последнего источника. Противоречащие поправке игрока изменения недопустимы. Опорная реплика NPC сама по себе остаётся репликой, если её правдивость не проверена.

Если начало новой кампании, создай первую обстановку по вводным. Герой ещё ничего не сделал. Если это внеигровое обращение, верни draft как ответ вне игры без вымышленных событий и времени. Если игрок явно просит запомнить постоянную поправку или пожелание, включи его в memory с authority=player; evidence в этом случае дословная формулировка игрока. Для манеры ведения subject=guidance. Сохраняется после подтверждения."""

OPENING_SYSTEM = """Напиши первую сцену интерактивного романа на русском. Обращайся к герою на «ты». Покажи в двух или трёх предложениях, что он видит и слышит вокруг себя. Начни с конкретной детали и закончи событием, на которое игрок может отреагировать. Мысли, решения и реплики героя принадлежат игроку. Верни один JSON-объект. В ключе draft пиши готовую художественную прозу."""

SCENE_RETRY = """Продолжи интерактивный роман на русском. Ответь на последнюю заявку игрока двумя или тремя предложениями. Покажи, что изменилось вокруг героя и как отреагировал мир. Используй действующие указания игрока. Его мысли, поступки и реплики оставь за ним. Верни один JSON-объект с ключом draft. В draft пиши сцену, обращаясь к герою на «ты»."""

COMPACT_SYSTEM = """Ты ведущий текстовой игры. Продолжи рассказ на русском от второго лица. Опиши последствия заявки player_input в одном или двух абзацах. Учитывай последние события, подтверждённые факты, player_guidance и corrections. Мысли, решения и реплики героя принадлежат игроку. NPC действуют по своим мотивам и знаниям. Развивай ситуацию и оставь игроку следующий выбор.

Верни один JSON-объект. Ключ draft содержит готовый текст сцены. Добавь только нужные изменения: seconds (прошедшие секунды от at), location, present (ID присутствующих NPC), events или memory.

Когда требуется источник или бросок, вместо сцены отправь объект с одним полем requests. Его элементы содержат op и параметры. Доступны recall с query, entry с ref, npc с id, note с key, world с seconds, roll с id и purpose. При наступлении срока процесса проверь world до продвижения времени.

Запись events имеет seconds, summary, visibility, operations. Операции NPR включают upsert_npc, set_fact, set_belief, start_process, configure_process и take_process_step. Запись memory имеет key (латинский ID), subject, text, category, status, visibility. Для заметки player_known укажи evidence с точной цитатой из draft. При обновлении записи укажи previous с ID подтверждённого источника."""

OUT_OF_GAME = """Отвечай игроку вне игры на русском. Обращение находится в player_input. В draft дай краткий ответ. Игровое время остаётся прежним.

Формат ответа: {"draft":"...","memory":[]}. Только эти два поля. Если игрок просит запомнить правило, предпочтение или поправку, добавь запись в memory. Формат записи: {"key":"short.latin.id","category":"canon","subject":"guidance","status":"open","visibility":"player_known","authority":"player","text":"...","evidence":"..."}. В evidence дословно скопируй достаточный фрагмент player_input, сохранив буквы и знаки. Subject guidance обозначает постоянное указание о правилах или манере ведения. Для поправки к факту укажи его subject. Если игрок исправляет существующую запись, сохрани её key, category и subject, а в поле previous укажи текущий source_event этой записи. Новая запись появляется после подтверждения игроком."""


def guidance(root):
    with game(root).connection() as con:
        return [dict(row) for row in con.execute("""
            SELECT m.key,m.text,j.id AS source_event FROM memory m JOIN journal j USING(seq)
            WHERE m.subject=? AND m.authority='player' AND m.status='open' AND m.visibility='player_known'
            AND m.seq=(SELECT max(p.seq) FROM memory p WHERE p.key=m.key) ORDER BY m.seq DESC LIMIT 24
        """, (GUIDANCE,))]


def compact_context(current, packet, player):
    setting = current["campaign"]
    lines = [f"Кампания «{setting['title']}». Герой — {setting['player']['name']}. Место — {current['location']}.",
             f"Завязка — {setting['rules'].get('initial_premise', '')}"]
    if packet.get("recent_turns"):
        lines.append("Последние сцены:\n" + "\n".join(row["gm"]["text"] for row in packet["recent_turns"]))
    if packet["player_guidance"]:
        lines.append("Указания игрока:\n" + "\n".join(row["text"] for row in packet["player_guidance"]))
    records = {key: packet[key] for key in ("latest_events", "corrections", "actors", "memory", "rolls_for_this_action",
               "world_facts", "npc_ids", "addressed_history") if packet.get(key)}
    if packet.get("world", {}).get("due") or packet.get("world", {}).get("next"):
        records.update(at=packet["at"], world=packet["world"])
    if records:
        lines.append("Подтверждённое состояние мира:\n" + encoded(records))
    lines.append(f"Заявка игрока — {player}" if player else "Начни сцену по завязке.")
    return "\n\n".join(lines)


def prepare(root, player, compact=False):
    require(isinstance(player, str) and len(player) <= 8000, "player_text")
    _, _, _, preparation, _, compaction = core(root)
    current_game = game(root)
    current = current_game.context(audience="gm", recent=1)
    if not player.strip():
        require(not current["recent"], "player_text")
    cursor = cursor_for(current["revision"], player)
    pending = current.get("pending")
    require(not pending or "packet" not in pending, "pending_draft")
    if pending and pending["turn_id"] != cursor.split(":", 1)[1]:
        # Rolls for the abandoned submission retain their original IDs. A new
        # submission can proceed, and an exact retry gets the old draw.
        with current_game.connection(write=True) as con:
            con.execute("DELETE FROM pending WHERE id=? AND packet IS NULL", (pending["turn_id"],))
    prepared = preparation.packet(current_game, mode="scene", recent=2, player_action=player)
    # Keep one copy of each primary source in the prompt. Longer entries and
    # historical details remain available through their reference IDs.
    active = prepared["actors"]
    packet = {key: prepared[key] for key in ("heading", "recent_turns", "latest_events", "corrections", "world", "pacing")
              if prepared[key]}
    packet.update(campaign={"title": current["campaign"]["title"], "player": current["campaign"]["player"],
                           "rules": current["campaign"]["rules"]}, at=current["at"], session=current["session"],
                  actors=[{k: actor[k] for k in ("id", "name", "source_event", "profile")}
                          | {"current_beliefs": actor["current_beliefs"][:3]} for actor in active],
                  player_guidance=guidance(root))
    packet["memory"] = [row for row in prepared["memory"] if row["subject"] != GUIDANCE]
    with current_game.connection() as con:
        tid = cursor.split(":", 1)[1]
        packet["rolls_for_this_action"] = [{"check_id": row[0], "spec": json.loads(row[1]), "result": json.loads(row[2])}
                                           for row in con.execute(
            "SELECT check_id,spec,result FROM rolls WHERE turn_id=? ORDER BY check_id", (tid,))]
    known = current_game.world(audience="gm")
    packet["world_facts"] = known["facts"][-10:]
    packet["npc_ids"] = [{"id": row["id"], "name": row["name"]} for row in known["npcs"][-24:]]
    already_here = {f"turn:{row['id']}" for row in prepared["recent_turns"]}
    already_here.update(f"event:{row['id']}" for row in prepared["latest_events"])
    already_here.update(f"event:{row['source_event']}" for row in packet["player_guidance"] + packet["memory"])
    matches, _ = portable_search.find(root, current_game, compaction, player[:400], audience="gm", limit=6) if player.strip() else ([], "")
    older = [hit for hit in matches if hit["ref"] not in already_here][:4]
    native = prepared["scene_memory"]["journal_memory"]["matches"]
    seen = {hit["ref"] for hit in older} | already_here
    for hit in native:
        ref = f"{hit['kind']}:{hit['source']}"
        if len(older) >= 4:
            break
        if ref not in seen:
            older.append({"ref": ref, "text": hit["passage"], "at": hit["at"],
                          "superseded": bool(hit["superseded_by"])})
            seen.add(ref)
    packet["addressed_history"] = older
    opening = not current["recent"] and not player.strip()
    packet["opening_scene"] = opening
    outside = bool(OOC.match(player))
    packet["out_of_game"] = outside
    packet["player_input"] = player
    if outside:
        packet = {key: packet[key] for key in ("campaign", "player_guidance", "memory", "addressed_history", "player_input")}
    system = OUT_OF_GAME if outside else SYSTEM
    user = encoded(packet)
    if compact and not outside:
        system = OPENING_SYSTEM if opening else COMPACT_SYSTEM
        user = compact_context(current, packet, player)
    forecast = packet.get("world", {})
    retry_as_scene = (compact and not opening and not outside and not forecast.get("due") and not forecast.get("more_due")
                      and not packet.get("rolls_for_this_action"))
    return encoded({"cursor": cursor, "system": system, "user": user, "opening": opening,
                    "scene_retry": SCENE_RETRY if retry_as_scene else "",
                    "opened": [hit["ref"] for hit in older]})


def read_entry(current_game, ref, audience):
    require(isinstance(ref, str) and len(ref) < 144, "source_ref")
    kind, sep, key = ref.partition(":")
    require(bool(sep), "source_ref")
    return current_game.entry(kind, key, audience=audience)


def resolve_requests(root, cursor, raw, previous_recalls=0):
    current_game, current, turn_id = anchor(root, cursor)
    _, _, continuity, _, autonomy, compaction = core(root)
    requests = json.loads(raw).get("requests")
    require(isinstance(requests, list) and 1 <= len(requests) <= 3, "requests")
    content, opened = [], []
    for request in requests:
        try:
            op = request["op"]
            if op == "recall":
                require(previous_recalls < 3, "recall_limit")
                value = request["query"]
                require(isinstance(value, str) and 1 <= len(value.strip()) <= 500, "query_length")
                previous_recalls += 1
                hits, mode = portable_search.find(root, current_game, compaction, value.strip(), audience="gm", limit=5)
                result = {"hits": hits, "mode": mode}
            elif op == "entry":
                result = read_entry(current_game, request["ref"], "gm")
                if len(encoded(result).encode()) <= 18000:
                    opened.append(request["ref"])
            elif op == "npc":
                result = current_game.world(audience="gm", subject=request["id"])
            elif op == "note":
                with current_game.connection() as con:
                    result = continuity.notes(con, key=request["key"], history=True, limit=8)
            elif op == "world":
                stop = offset_time(current["at"], request["seconds"])
                with current_game.connection() as con:
                    result = autonomy.queue(con, at=current["at"], until=stop, limit=5)
            elif op == "roll":
                require(turn_id.startswith("turn."), "ooc_roll")
                require(len(current.get("pending", {}).get("rolls", [])) < 3
                        if current.get("pending") else True, "roll_limit")
                purpose=request["purpose"]
                require(isinstance(purpose,str) and 1 <= len(purpose.strip()) <= 240, "roll_purpose")
                result = current_game.roll(turn_id=turn_id, expected_revision=current["revision"],
                                           check_id=request["id"], purpose=purpose)
                current = current_game.context(audience="gm", recent=0)
            else:
                raise ValueError("unknown_request")
            require(len(encoded(result).encode()) <= 18000, "source_budget")
            content.append({"status": "ok", "value": result})
        except (ValueError, KeyError, TypeError, OSError):
            content.append({"status": "unavailable"})
    return encoded({"responses": content, "opened": list(dict.fromkeys(opened)), "recalls": previous_recalls})


def memory_operations(root, proposal, *, body, player, outside):
    _, world, continuity, *_ = core(root)
    operations = []
    omitted = 0
    seen = set()
    for entry in world.sequence(proposal, "memory", 12):
        world.fields(entry, ("key", "category", "subject", "text", "status", "visibility"),
                     ("previous", "evidence", "authority"), label="memory")
        require(entry["key"] not in seen, "memory_duplicate")
        seen.add(entry["key"])
        is_public = entry["visibility"] == "player_known"
        if outside:
            require(is_public and entry.get("authority") == "player", "memory_needs_player_authority")
        if outside or is_public:
            excerpt = entry.get("evidence")
            grounded = isinstance(excerpt, str) and len(excerpt.strip()) >= 8 and excerpt in (player if outside else body)
            if not grounded and not outside:
                # The exact prose stays in the journal and remains searchable.
                # A paraphrased or invented quote cannot establish a separate fact.
                omitted += 1
                continue
            require(grounded, "memory_needs_source_excerpt")
        require(outside or entry["subject"] != GUIDANCE, "memory_player_authority")
        values = {k:v for k,v in entry.items() if k not in ("evidence", "authority")}
        op = dict(values, op="remember", authority="player" if outside else "played" if is_public else "plan")
        continuity.validate_note(op)
        operations.append(op)
    return operations, omitted


def events_for(root, candidate, current, turn_id, player):
    _, world, _, _, _, _ = core(root)
    now = current["at"]
    end = offset_time(now, candidate.get("seconds", 0))
    events = []
    for i, raw in enumerate(world.sequence(candidate.get("events", []), "events", 16), 1):
        world.fields(raw, ("seconds", "summary", "visibility", "operations"),
                     ("based_on", "witnesses", "knowledge_routes"), label="event")
        event = {k:v for k,v in raw.items() if k != "seconds"}
        event.update(id=f"{turn_id}.e{i}", at=offset_time(now, raw["seconds"]), source_ref="local-turn:"+turn_id)
        for op in world.sequence(event["operations"], "operations", 24):
            require(isinstance(op, dict), "operation")
            require(op.get("op") != "remember", "use_memory_field")
            if op.get("op") in ("set_belief", "delete_belief"):
                require(op.get("actor") != PLAYER, "player_agency")
        world.validate_event(event)
        events.append(event)
    operations, omitted = memory_operations(root, candidate.get("memory", []), body=candidate["draft"], player=player, outside=False)
    for i, operation in enumerate(operations, 1):
        events.append({"id": f"{turn_id}.m{i}", "at": end, "summary": operation["text"],
                       "visibility": operation["visibility"], "source_ref": "local-turn:"+turn_id,
                       "operations": [operation]})
    return events, end, omitted


def ooc_event(root, current, turn_id, player, raw):
    _, world, *_ = core(root)
    data = json.loads(raw)
    world.fields(data, ("draft",), ("memory",), label="out-of-game reply")
    draft = world.text_value(data["draft"], "response", 3400)
    changes, _ = memory_operations(root, data.get("memory", []), body=draft, player=player, outside=True)
    return {"id": turn_id, "at": current["at"], "summary": draft, "visibility": "player_known",
            "source_ref": "local-player:"+turn_id, "operations": changes}


def inspect(root, cursor, player, raw, opened="[]"):
    try:
        require(cursor_for(int(cursor.split(":", 1)[0]), player) == cursor, "stale_candidate")
        with exclusive(root):
            current_game, current, turn_id = anchor(root, cursor)
            if OOC.match(player):
                event = ooc_event(root, current, turn_id, player, raw)
                return encoded({"ok": True, "scene": event["summary"], "ticket": raw})
            _, world, *_ = core(root)
            data = json.loads(raw)
            world.fields(data, ("draft",), ("seconds", "location", "present", "beat", "events", "memory", "focus"), label="turn proposal")
            events, at, omitted = events_for(root, data, current, turn_id, player)
            actors = list(dict.fromkeys([PLAYER, *world.sequence(data.get("present", []), "present", 12)]))
            scene = {"id": turn_id, "actors": actors, "beat": data.get("beat", "character")}
            if data.get("focus"):
                scene["focus"] = data["focus"]
            receipt = current_game.prepare({"id": turn_id, "expected_revision": current["revision"], "at": at,
                "location": data.get("location", current["location"]), "player_input": player, "text": data["draft"],
                "scene": scene, "events": events, "source_ref": "local-turn:"+turn_id, "source_status": "exact"})
            return encoded({"ok": True, "scene": receipt["text"], "ticket": encoded({"draft_sha": receipt["draft_sha"]}),
                            "unconfirmed_notes": omitted})
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        return encoded({"ok": False, "feedback": [str(exc)[:1500]]})


def reviewed_input(current_game, turn_id):
    with current_game.connection() as con:
        return portable_search.review_inputs(con, [turn_id]).get(turn_id, "")


def record_out_of_game(root, event, revision, player):
    engine = core(root)[0]

    class ReviewCampaign(engine.Campaign):
        @contextmanager
        def connection(self, *, write=False):
            with super().connection(write=write) as con:
                yield con
                if write:
                    con.execute("CREATE TABLE IF NOT EXISTS local_review_inputs(id TEXT PRIMARY KEY, player_text TEXT NOT NULL)")
                    con.execute("INSERT OR IGNORE INTO local_review_inputs VALUES (?,?)", (event["id"], player))
                    stored = con.execute("SELECT player_text FROM local_review_inputs WHERE id=?", (event["id"],)).fetchone()
                    require(stored[0] == player, "review_source_conflict")

    ReviewCampaign(Path(root)/"campaign.sqlite").record_review(event, revision)


def commit(root, cursor, player, ticket, opened="[]"):
    require(cursor_for(int(cursor.split(":", 1)[0]), player) == cursor, "stale_candidate")
    with exclusive(root):
        revision, turn_id = cursor.split(":", 1)
        current_game = game(root)
        if turn_id.startswith("ooc."):
            current = current_game.context(recent=0)
            if int(revision) != current["revision"]:
                current["at"] = current_game.entry("event", turn_id, audience="gm")["at"]
            record_out_of_game(root, ooc_event(root, current, turn_id, player, ticket), int(revision), player)
        else:
            current_game.confirm(turn_id, json.loads(ticket)["draft_sha"])
        return status(root)


def discard(root, cursor):
    with exclusive(root):
        current_game, _, turn_id = anchor(root, cursor)
        with current_game.connection(write=True) as con:
            con.execute("DELETE FROM pending WHERE id=?", (turn_id,))
        return status(root)


def new_session(root):
    with exclusive(root):
        current_game = game(root)
        current_game.next_session(current_game.context(recent=0)["revision"])
        return status(root)


def history(root, page=0):
    current_game = game(root)
    _, _, _, _, _, compaction = core(root)
    page_size = 16
    with current_game.connection() as con:
        records = con.execute("""
            SELECT * FROM journal WHERE visibility='player_known' AND (kind='turn' OR id LIKE 'ooc.%')
            ORDER BY seq DESC LIMIT ? OFFSET ?
        """, (page_size + 1, page * page_size)).fetchall()
        reviews = portable_search.review_inputs(con, [row["id"] for row in records if row["kind"] == "event"])
        cache = {}
        entries = []
        for record in records[:page_size]:
            row = compaction.recover(con, record, cache=cache)
            player = reviews.get(row["id"], row["player_input"])
            raw = (player + "\n\n" + row["body"]).strip()
            entries.append({"source": f"Сессия {row['session']} · {row['at']}",
                            "ref": f"{row['kind']}:{row['id']}", "text": raw[:720] + ("…" if len(raw) > 720 else "")})
    return encoded({"hits": entries, "page": page, "more": len(records) > page_size})


def source_view(root, ref):
    current_game = game(root)
    item = read_entry(current_game, ref, "player")
    player = item.get("player_input") or (reviewed_input(current_game,item["id"]) if item["id"].startswith("ooc.") else "")
    return encoded({"hits": [{"source": f"Сессия {item['session']} · {item['at']}",
                              "text": (player + "\n\n" + item["text"]).strip()}]})


def search(root, query):
    require(isinstance(query,str) and 1 <= len(query.strip()) <= 500, "query_length")
    _, _, _, _, _, compaction = core(root)
    hits, mode = portable_search.find(root, game(root), compaction, query.strip(), audience="player", limit=14)
    return encoded({"hits": hits, "mode": mode})


def install_semantic(root):
    install_memory(root)
    return status(root)


def build_index(root):
    _, _, _, _, _, compaction = core(root)
    portable_search.synchronize(root, game(root), compaction, memory_encoder(root), complete=True)
    return status(root)


def export_state(root, destination):
    root = Path(root)
    with exclusive(root), tempfile.TemporaryDirectory(dir=root.parent) as tmp:
        directory = Path(tmp)
        snapshot = game(root).checkpoint(directory / "campaign.sqlite")
        shutil.copyfile(root / "campaign.json", directory / "campaign.json")
        return write_backup(destination, {"format": FORMAT, "campaign_id": snapshot["campaign_id"]}, {"state": directory})


def import_state(base, engine_archive, source):
    base = Path(base)
    mobile_engine.install(base, engine_archive)
    engine, *_ = mobile_engine.packages(base)
    metadata = backup_metadata(source)
    require(metadata["format"] == FORMAT, "backup_campaign")
    parent = base / "worlds"
    parent.mkdir(parents=True, exist_ok=True)
    campaign_id = str(uuid.uuid4())
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        stage = Path(tmp) / "state"
        read_component(source, "state", stage)
        require({p.name for p in stage.iterdir()} == {"campaign.sqlite", "campaign.json"}, "backup_inventory")
        current_game = engine.Campaign(stage / "campaign.sqlite")
        checked = current_game.verify()
        require(metadata.get("campaign_id") == checked["campaign_id"], "backup_campaign")
        info = current_game.context(recent=0)["campaign"]
        atomic(stage / "campaign.json", {"id": campaign_id, "title": info["title"], "hero": info["player"]["name"]})
        stage.rename(parent / campaign_id)
    return encoded({"id": campaign_id})
