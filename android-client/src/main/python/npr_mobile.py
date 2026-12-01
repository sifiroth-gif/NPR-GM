"""Local NPR engine adapter. Original source loaded from an explicitly imported,
app-private GitHub snapshot. No game repository writes. All folds staged.
"""
import contextlib
import hashlib
import importlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import sys
import uuid
import zipfile

MAX_TREE = 2 * 1024**3
MAX_COUNT = 100000

def require(test, code):
    if not test:
        raise ValueError(code)

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def atomic(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)

def blob(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()

def ident(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-f0-9-]{36}", value), "invalid_local_id")
    return value

def extract(src, dest):
    """No executable links, path traversal, duplicate files, or .git metadata."""
    dest = Path(dest)
    dest.mkdir()
    with zipfile.ZipFile(src) as z:
        total = 0
        root = None
        seen = set()
        for item in z.infolist():
            name = item.filename
            p = PurePosixPath(name)
            require(not p.is_absolute() and "\\" not in name and "\0" not in name
                    and ".." not in p.parts and ".git" not in p.parts, "archive_path")
            require(bool(p.parts), "archive_path")
            root = p.parts[0] if root is None else root
            require(p.parts[0] == root, "archive_root")
            mode = (item.external_attr >> 16) & 0xffff
            require(not stat.S_ISLNK(mode), "archive_link")
            parts = p.parts[1:]
            if not parts:
                require(item.is_dir(), "archive_root")
                continue
            target = dest.joinpath(*parts)
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            require(parts not in seen and len(seen) < MAX_COUNT, "archive_duplicate")
            seen.add(parts)
            total += item.file_size
            require(total <= MAX_TREE, "archive_limit")
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(item) as a, target.open("xb") as b:
                shutil.copyfileobj(a, b, 256*1024)
            require(target.stat().st_size == item.file_size, "archive_size")

def anchor(state):
    n = load(state/"recovery/NEXT.json")
    raw = (state/"recovery/TURN.json").read_bytes()
    t = json.loads(raw)
    require(n.get("schema")=="npr-next/1" and t.get("schema")=="npr-turn/2", "schema")
    require(n.get("cursor")==t.get("id") and n.get("turn_file")==blob(raw), "cursor_or_blob")
    require(not n.get("fold_errors") and not n.get("state_errors"), "fold_blocked")
    require(isinstance(n.get("next_id"),str), "next_id")
    return n,t

def engines(code):
    """Do not switch imported engine versions in a running interpreter."""
    code = Path(code).resolve()
    old = sys.modules.get("rpg_engine")
    if old is not None:
        require(Path(old.__file__).resolve().is_relative_to(code), "engine_restart_required")
    else:
        sys.path.insert(0,str(code))
    hot = importlib.import_module("rpg_engine.hot")
    preflight = importlib.import_module("rpg_engine.preflight")
    for module in (hot, preflight):
        require(Path(module.__file__).resolve().is_relative_to(code), "engine_origin")
    return hot,preflight

def current(root):
    root = Path(root)
    info = load(root/"current.json")
    state = root/"states"/ident(info["generation"])
    code = root/"code"
    n,t = anchor(state)
    require(info["cursor"]==n["cursor"],"pointer_cursor")
    return info,code,state,n,t

def init(root, snapshots):
    root,snapshots=Path(root),Path(snapshots)
    if (root/"current.json").is_file():
        return status(root)
    source=load(snapshots/"current.json")
    require(source.get("coherent") is True,"snapshot_unready")
    origin=snapshots/ident(source["snapshot_dir"])
    root.mkdir(parents=True,exist_ok=True)
    require(not (root/"code").exists(),"unfinished_initialization")
    generation=str(uuid.uuid4())
    state=root/"states"/generation
    state.parent.mkdir(exist_ok=True)
    code=root/"code"
    try:
        extract(origin/"main.zip",code)
        extract(origin/"state.zip",state)
        n,t=anchor(state)
        require(n["cursor"]==source["cursor"],"snapshot_cursor")
        require((state/"recovery/HOT.json").is_file() and (state/"recovery/GM_ONLY.json").is_file(),"state_missing")
        require((state/"archive/deltas").is_dir(),"delta_archive_missing")
        require((code/"rpg_engine/__init__.py").is_file(),"engine_missing")
        # Parse real HOT/GM_ONLY, including compressed truth, without mutating.
        hot,_=engines(code)
        state_obj,_=hot._read_state(state)
        require(state_obj.get("cursor",{}).get("id")==n["cursor"],"hot_cursor")
        atomic(root/"current.json",{"generation":generation,"cursor":n["cursor"],"code_revision":source["code"],"state_revision":source["state"],"local_turns":0})
    except BaseException:
        # Imported module references cannot be safely reloaded in this process.
        shutil.rmtree(state,ignore_errors=True)
        if "rpg_engine" not in sys.modules:
            shutil.rmtree(code,ignore_errors=True)
        raise
    return status(root)

def status(root):
    info,code,state,n,t=current(root)
    return json.dumps({"cursor":n["cursor"],"next_id":n["next_id"],"local_turns":info["local_turns"],
                       "last_reply":t.get("gm",""),"at":(n.get("lag") or {}).get("at","")},ensure_ascii=False)

def safe_text(path, max_chars):
    s=path.read_text(encoding="utf-8")
    require(len(s)<=max_chars,"source_budget")
    return s


def memory_pages(state,n):
    """Only opened, source-local present actor pages; no invented read claims."""
    pages=[]
    total=0
    for actor in (n.get("present") or {}):
        if not isinstance(actor,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}",actor):
            continue
        path=state/"memory/npc"/(actor+".md")
        if not path.is_file():
            continue
        raw=path.read_text(encoding="utf-8")
        # A partial excerpt cannot be declared as a full page read.
        if len(raw)>10000 or total+len(raw)>18000:
            continue
        total+=len(raw)
        pages.append(("npc/"+actor,raw))
    return pages

def history_sources(code,state,n,player):
    """Original heuristic index, re-open exact primary sources and verify hash.
    Results are candidates, not assertions about chronology or actor knowledge.
    """
    folder=state/"archive/heuristic-recall"
    if not (folder/"manifest.json").is_file():
        return []
    engines(code)
    history=importlib.import_module("rpg_engine.heuristic_history")
    index=history.load(folder)
    context=" ".join(str(x) for x in (n.get("place",""),(n.get("scene_context") or {}).get("situation","")))
    result=history.query(index,player+" "+context,limit=9)
    out=[]
    total=0
    for hit in result.get("matches",[]):
        name=hit.get("source","")
        if hit.get("kind")!="played" or not isinstance(name,str):
            continue
        # Reject mixed/private/control files; only verbatim played sources.
        if not re.fullmatch(r"archive/(?:turns/s[0-9]+/s[0-9]+\.text\.[0-9]+\.md|session-[0-9]{3}-(?:turns\.jsonl|chronicle\.md))",name):
            continue
        file=state/name
        if not file.is_file() or file.stat().st_size>16*1024**2:
            continue
        raw=file.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=hit.get("source_sha256"):
            continue
        lines=raw.decode("utf-8").splitlines()
        span=hit.get("lines")
        if not isinstance(span,list) or len(span)!=2 or not all(type(x) is int for x in span):
            continue
        start,end=span
        if not 1<=start<=end<=len(lines):
            continue
        if file.suffix==".jsonl":
            parts=[]
            for row in lines[start-1:end]:
                if not row.strip():continue
                t=json.loads(row)
                parts.append(str(t.get("id",""))+"\nИгрок: "+str(t.get("player",""))+"\nВедущий: "+str(t.get("gm","")))
            excerpt="\n".join(parts)
        else:
            excerpt="\n".join(lines[start-1:end])
        if not excerpt.strip() or len(excerpt)>5000 or total+len(excerpt)>10000:
            continue
        total+=len(excerpt)
        out.append((name+":"+str(start)+"-"+str(end),excerpt))
        if len(out)==3:break
    return out

def prepare(root, player):
    require(isinstance(player,str) and player.strip() and len(player)<=8000,"player_text")
    info,code,state,n,t=current(root)
    rules=safe_text(code/"campaigns/shiki/GM_CORE.md",30000)
    # Mandatory original package, never silently cut obligations or directives.
    # Supplement with the original indexed historical evidence and actor pages.
    instructions=(
      "Ты оригинальный ведущий NPR. Соблюдай правила ниже. Игрок управляет только Шики. "
      "Не раскрывай закрытые сведения как известное игроку. Не выдумывай проверку источника. "
      "Верни только один JSON без markdown: {\"at\":\"...\",\"place\":\"...\",\"gm\":\"литературная сцена\","
      "\"line\":\"строка хроники до 240 знаков\",\"read\":[],\"used\":[],\"d\":{\"scene\":{\"present\":[],\"situation\":\"...\"}}}. "
      "at — игровое время завершения, из пакета. d — настоящие изменения по правилам. "
      "Укажи реально использованные ID техник в used. Поле read оставь пустым: реально открытые карточки, ID хода, player, review и schema добавляет приложение. "
      "Для внеигрового ответа используй kind=ooc и прежнее время. Не придумывай поля или доступные ресурсы. "
      "Укажи актуальный состав d.scene.present. Если данных недостаточно, остановись на уточнении, не решай произвольно.\n\n"+rules)
    # Keep the complete NEXT, character text and actual last published scene.
    char=safe_text(code/"campaigns/shiki/SHIKI.md",30000)
    packet=json.dumps(n,ensure_ascii=False,separators=(",",":"))
    require(len(packet)<=80000,"packet_budget")
    pages=memory_pages(state,n)
    historical=history_sources(code,state,n,player)
    evidence="\n".join("\n["+name+"]\n"+value for name,value in pages+historical)
    user=("ПЕРСОНАЖ / правила и сведения:\n"+char+"\nАКТУАЛЬНЫЙ NEXT:\n"+packet+
          "\nОткрытые источники. Прошлые события сверяй с последующими изменениями и знаниями NPC:\n"+evidence+
          "\nПоследняя опубликованная сцена:\n"+t.get("gm","")+
          "\nТекущая заявка игрока:\n"+player)
    require(len(user.encode("utf-8"))<=131072,"prompt_size")
    return json.dumps({"cursor":n["cursor"],"system":instructions,"user":user},ensure_ascii=False)

def make_turn(n,player,candidate,first,opened=()):
    c=json.loads(candidate)
    require(isinstance(c,dict),"candidate_object")
    require(not(set(c)-{"at","place","gm","line","read","d","used","kind"}),"candidate_fields")
    require(c.get("kind") in (None,"ooc"),"candidate_kind")
    require(isinstance(c.get("gm"),str) and c["gm"].strip() and len(c["gm"])<=16000,"gm_text")
    require(isinstance(c.get("line"),str) and len(c["line"])<=320,"line")
    require(isinstance(c.get("read",[]),list) and not c.get("read"),"unverified_read")
    require(isinstance(c.get("used",[]),list) and all(isinstance(x,str) for x in c.get("used",[])),"used")
    require(isinstance(c.get("d",{}),dict),"delta")
    turn={k:v for k,v in c.items() if k not in ("used",)}
    turn.update(schema="npr-turn/2",id=n["next_id"],player=player,review={"predecessor":n["cursor"]},read=list(opened))
    if first:
        turn["chat"]="new"
    return turn,c.get("used",[])

def inspect(root,cursor,player,candidate):
    info,code,state,n,t=current(root)
    require(n["cursor"]==cursor,"stale_candidate")
    turn,used=make_turn(n,player,candidate,info["local_turns"]==0,[k for k,_ in memory_pages(state,n)])
    _,preflight=engines(code)
    review=preflight.inspect(n,turn,used=used)
    # Manual cues may contain GM-only facts; don't expose them directly.
    return json.dumps({"ok":bool(review["mechanical_ok"]),"errors":len(review.get("errors",[])),
                       "manual_review":len(review.get("review",[])),
                       "scene":turn["gm"] if review["mechanical_ok"] else ""},ensure_ascii=False)

@contextlib.contextmanager
def local_storage(hot):
    """Only transport adaptation: all earlier turns are in the imported
    folded archive; exactly one new TURN is staged. No fabricated Git receipts.
    """
    hist,head=hot._history,hot._head
    hot._history=lambda *a,**k:[]
    hot._head=lambda *a,**k:""
    try:
        yield
    finally:
        hot._history,hot._head=hist,head

def commit(root,cursor,player,candidate):
    root=Path(root)
    info,code,state,n,t=current(root)
    require(n["cursor"]==cursor,"stale_candidate")
    turn,used=make_turn(n,player,candidate,info["local_turns"]==0,[k for k,_ in memory_pages(state,n)])
    hot,preflight=engines(code)
    review=preflight.inspect(n,turn,used=used)
    require(review.get("mechanical_ok") is True,"preflight_rejected")
    require(shutil.disk_usage(root).free>300*1024**2,"disk_space")
    key=str(uuid.uuid4())
    stage=root/"states"/key
    try:
        shutil.copytree(state,stage)
        atomic(stage/"recovery/TURN.json",turn)
        # Original fold; no Java simulation of mechanics.
        with local_storage(hot):
            report=hot.fold(stage)
        require(report.get("applied")==[turn["id"]] and not report.get("errors"),"fold_rejected")
        nextpack,record=anchor(stage)
        require(nextpack["cursor"]==turn["id"] and record==turn,"fold_cursor")
        state_obj,_=hot._read_state(stage)
        require(state_obj.get("cursor",{}).get("id")==turn["id"],"hot_cursor")
        old,_,_,_,_=current(root)
        require(old["generation"]==info["generation"],"concurrent_local_write")
        updated=dict(info,generation=key,cursor=turn["id"],local_turns=info["local_turns"]+1)
        atomic(root/"current.json",updated)
    except BaseException:
        shutil.rmtree(stage,ignore_errors=True)
        raise
    # Keep the prior complete generation as rollback; original snapshots stay.
    return status(root)

def export_state(root, destination):
    info,code,state,n,t=current(root)
    destination=Path(destination)
    require(not destination.exists(),"export_exists")
    try:
        with zipfile.ZipFile(destination,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=3,allowZip64=True) as z:
            z.writestr("metadata.json",json.dumps(dict(info,format="npr-mobile-original/1"),ensure_ascii=False))
            total=0
            for prefix,directory in (("state",state),("code",code)):
                for path in sorted(directory.rglob("*")):
                    require(not path.is_symlink(),"export_link")
                    if not path.is_file() or "__pycache__" in path.parts or path.suffix==".pyc":
                        continue
                    total+=path.stat().st_size
                    require(total<=2*MAX_TREE,"export_limit")
                    z.write(path,prefix+"/"+path.relative_to(directory).as_posix())
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    return True
