"""Synthetic isolated Git history, never a campaign save."""
import json
from pathlib import Path
import subprocess
from .original_bridge import _blob_sha,TURN,NEXT

def git(root,*args):
    return subprocess.check_output(["git","-C",str(root),*args],stderr=subprocess.DEVNULL).decode().strip()

def save(root,path,obj):
    file=Path(root)/path;file.parent.mkdir(parents=True,exist_ok=True)
    file.write_bytes((json.dumps(obj,ensure_ascii=False,indent=2)+"\n").encode())
    return _blob_sha(file.read_bytes())

def turn(seq,at,**kw):
    return {"schema":"npr-turn/2","id":f"s01.text.{seq:03}","at":at,
            "place":"Вымышленная мастерская","player":"Осматриваю табличку.",
            "gm":"На табличке видна отметка.","line":"Осмотр таблички.",
            "review":{"predecessor":f"s01.text.{seq-1:03}"},"d":{"scene":{}},**kw}

def commit(root,msg):
    git(root,"add","--","recovery")
    git(root,"-c","user.name=Fixture","-c","user.email=fixture@example.invalid","commit","-qm",msg)
    return git(root,"rev-parse","HEAD")

def create(root):
    git(root,"init","-q")
    t=turn(1,"0006-01-01T10:00:00")
    sha=save(root,TURN,t)
    pack={"cursor":t["id"],"next_id":"s01.text.002","turn_file":sha,
          "lag":{"at":t["at"],"recorded_turn":t["id"],"dice_for":"s01.text.002","chakra_at":t["at"]},
          "fold_errors":[],"state_errors":[],"dice":[1]*12,
          "chakra":{"value":40,"max":100,"at":t["at"]},"must":["Сверить отметку"],
          "must_ids":["must-one"],"present":{"npc":{"name":"PRIVATE_FIXTURE"}}}
    save(root,NEXT,pack);base=commit(root,"synthetic base")
    t2=turn(2,"0006-01-01T10:10:00",
        d={"scene":{"situation":"Новая отметка"},"chakra":{"spend":[{"what":"осмотр","cost":8}]},"must_done":["must-one"]})
    save(root,TURN,t2);one=commit(root,"synthetic played receipt")
    t3=turn(3,"0006-01-01T10:10:00",kind="ooc",player="Мастеру: уточни описание.",
            gm="",d={})
    save(root,TURN,t3);head=commit(root,"synthetic ooc receipt")
    return base,one,head,pack
