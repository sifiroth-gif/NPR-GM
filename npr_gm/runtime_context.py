"""R6-C4: snapshot-bound loopback chat transport with runtime token-count gates.

Pinned llama.cpp b12678 supports POST /v1/chat/completions/input_tokens.
Count parity is not token-ID equality, runtime attestation or semantic validation.
No raw response is published or committed; caller must independently verify model
and original authoritative state, then validate the candidate before publication.
"""
import json
import urllib.request
from urllib.parse import urlsplit
from dataclasses import dataclass
from .bound_context import checked_messages
from .memory_projection import need
from .evaluate import NoRedirect
from .sandbox import parse_request

CHAT="/v1/chat/completions"
COUNT=CHAT+"/input_tokens"
MAX_RESPONSE=2_000_000

@dataclass(frozen=True)
class RuntimeCandidate:
    draft:str
    prompt_tokens:int
    completion_tokens:int
    finish_reason:str

def _base(endpoint):
    u=urlsplit(endpoint)
    need(u.scheme=="http" and u.hostname in ("127.0.0.1","::1")
         and not u.username and not u.password and not u.query and not u.fragment
         and u.path==CHAT and u.port is not None,"runtime_loopback_required")
    return "http://"+u.netloc

def _post(opener,url,body,timeout):
    req=urllib.request.Request(url,data=body,headers={"Content-Type":"application/json"},method="POST")
    try:
        with opener.open(req,timeout=timeout) as response:
            raw=response.read(MAX_RESPONSE+1)
        need(len(raw)<=MAX_RESPONSE,"runtime_response_too_large")
        return parse_request(raw.decode("utf-8"))
    except (OSError,UnicodeError,ValueError) as exc:
        # Never include response body or prompt in errors.
        raise RuntimeError("runtime_transport_failed") from None

def candidate_schema():
    """Fixed structural constraint, not a semantic or authorization validator."""
    return {"type":"object","properties":{
        "schema":{"type":"string","const":"npr-gm-epistemic-candidate/1"},
        "facts_used":{"type":"array","items":{"type":"string"}},
        "episodes_used":{"type":"array","items":{"type":"string"}},
        "scene_draft":{"type":"string"}},
        "required":["schema","facts_used","episodes_used","scene_draft"],
        "additionalProperties":False}

def runtime_exchange(index,bound,*,current_anchor,player_id,grants,count,max_tokens,
                     model,endpoint="http://127.0.0.1:8080/v1/chat/completions",timeout=180,structured=False):
    """Use one identical serialized payload for preflight and generation.
    Never truncate, retry, fall back, or return a candidate after mismatch.
    Only a trusted local server and caller are supported.
    """
    args=dict(current_anchor=current_anchor,player_id=player_id,grants=grants,
              count=count,max_tokens=max_tokens)
    def guard():
        messages=checked_messages(index,bound,**args)
        return messages,bound.packet.input_tokens,bound.window
    return _runtime_exchange(guard,model=model,endpoint=endpoint,timeout=timeout,
                             max_tokens=max_tokens,structured=structured)

def _runtime_exchange(guard,*,model,endpoint,timeout,max_tokens,structured):
    """Internal transport shared by verified host projections.
    guard rebuilds and checks the exact messages, token count and window.
    It is not a public arbitrary-prompt or remote-server interface.
    """
    base=_base(endpoint)
    need(isinstance(model,str) and bool(model.strip()) and len(model)<=256
         and type(timeout) is int and 1<=timeout<=180
         and type(max_tokens) is int and 1<=max_tokens<=1024 and type(structured) is bool,"runtime_invalid_config")
    messages,expected,window=guard()
    need(type(expected) is int and expected>0 and expected+max_tokens<=window,
         "context_generation_budget")
    def recheck():
        need(guard()==(messages,expected,window),"runtime_prompt_changed")
    body={"model":model,"messages":messages,"temperature":0.2,"seed":42,
        "max_tokens":max_tokens,"stream":False,"cache_prompt":False,
        "chat_template_kwargs":{"enable_thinking":False}}
    if structured:
        body["response_format"]={"type":"json_object","schema":candidate_schema()}
    payload=json.dumps(body,ensure_ascii=False,allow_nan=False).encode("utf-8")
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    before=_post(opener,base+COUNT,payload,timeout)
    n=before.get("input_tokens")
    need(type(n) is int and n==expected,"runtime_preflight_count_mismatch")
    # The index may have advanced while the server counted the prompt.
    recheck()
    response=_post(opener,base+CHAT,payload,timeout)
    recheck()
    usage=response.get("usage")
    need(isinstance(usage,dict),"runtime_usage_missing")
    p,c=usage.get("prompt_tokens"),usage.get("completion_tokens")
    need(type(p) is int and p==expected,"runtime_actual_count_mismatch")
    need(type(c) is int and 1<=c<=max_tokens and p+c<=window,
         "runtime_completion_budget")
    choices=response.get("choices")
    need(isinstance(choices,list) and len(choices)==1 and isinstance(choices[0],dict),
         "runtime_invalid_candidate")
    choice=choices[0];message=choice.get("message")
    need(choice.get("finish_reason")=="stop","runtime_incomplete_candidate")
    need(isinstance(message,dict) and message.get("role")=="assistant"
         and isinstance(message.get("content"),str) and bool(message["content"].strip())
         and not message.get("tool_calls") and not message.get("function_call"),
         "runtime_invalid_candidate")
    return RuntimeCandidate(message["content"],p,c,choice["finish_reason"])
