"""Explicit local intake boundary: technical text never becomes game action.

Original NPR convention "Мастеру:" is a technical message. No semantic
interpretation, directive application, model inference, clock change or
canonical write occurs here. Arbitrary instructions require trusted host
handling, not an automatic claim that a preference has been applied.
"""
from dataclasses import dataclass
import re
from .memory_projection import need,text

PREFIX=re.compile(r"^[ \t]*мастеру[ \t]*:",re.IGNORECASE|re.MULTILINE)

@dataclass(frozen=True)
class Intake:
    kind:str
    body:str
    acknowledgment:str|None=None

def route_request(request):
    need(text(request) and len(request)<=4000,"intake_invalid_request")
    s=request.strip()
    # Only the explicit protocol is recognized. Dialogue, punctuation and
    # references to a master elsewhere are not semantic OOC classification.
    marker=PREFIX.match(s)
    if marker:
        body=s[marker.end():].strip()
        need(bool(body),"intake_empty_ooc")
        return Intake("ooc",body,"Техническая заявка принята к разбору. Игровое время не изменено; поправка ещё не применена.")
    if PREFIX.search(s):
        # Do not silently execute part of a mixed request.
        return Intake("mixed",s,"Разделите игровую заявку и техническое обращение. Игровой ход не выполнен.")
    return Intake("played",s)

def require_played(request):
    intake=route_request(request)
    need(intake.kind=="played","intake_not_played")
    return intake
