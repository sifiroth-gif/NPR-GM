"""Public synthetic original-memory fixture, never campaign history."""
from .original_fixture import create,save,commit,turn,git
from .original_bridge import TURN,_read_blob
from .original_memory import Annotation,TurnReview

def create_memory_history(root):
    base,_,previous,_=create(root)
    t=turn(4,"0006-01-01T10:12:00",
        gm="На стене виден медный знак. Сторож сообщил: створку закрыли вчера.",
        d={"scene":{},"truth":{"gate":"PRIVATE_OPEN"},"cast":{"guard":{"knows+":["PRIVATE_KNOWLEDGE"]}},
           "news_delivered":[{"id":"evt_"+"a"*20,"channel":"told_in_scene","quote":"створку закрыли вчера."}]})
    sha=save(root,TURN,t);four=commit(root,"reviewed fictional accounts")
    a=Annotation("truth",("d","truth","gate"),"PRIVATE_OPEN","explicit internal fact",key="gate")
    b=Annotation("knowledge",("d","cast","guard","knows+",0),"PRIVATE_KNOWLEDGE","reviewed report",
        key="gate",actor="guard",kind="report",channel="message")
    c=Annotation("perception",("gm",),"На стене виден медный знак.","reviewed sensory account",
        key="sign",actor="player",kind="observation",channel="witness",topics=("sign",))
    d=Annotation("news",("d","news_delivered",0,"quote"),"створку закрыли вчера.","reviewed delivered report",
        key="gate",actor="player",kind="report",channel="told_in_scene",topics=("gate",))
    rev2=TurnReview("s01.text.002",_read_blob(root,git(root,"rev-parse",previous+"^1"),TURN)[0],"reviewer")
    rev3=TurnReview("s01.text.003",_read_blob(root,previous,TURN)[0],"reviewer")
    reviews=(rev2,rev3,TurnReview(t["id"],sha,"reviewer",(a,b,c,d)))
    return base,four,reviews

