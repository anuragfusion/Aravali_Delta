"""Dev page: plain chat with five Bedrock models. No RAG: no search, no database, no Aravali content.

    uv run python -m ops.chat_ui      # http://127.0.0.1:8051

This machine only, no login: never deploy it. Calls go through the LiteLLM gateway."""

from typing import Literal

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from core.config.settings import get_settings

MODELS = {  # gateway aliases already in ops/litellm/config.yaml
    "bakeoff-claude-haiku-5-5": "Claude Haiku 5.5",
    "bakeoff-kimi-k2-5": "Kimi K2.5",
    "bakeoff-nova-pro": "Amazon Nova Pro",
    "bakeoff-qwen3-vl": "Qwen3 VL 235B",
    "bakeoff-gemma3-27b": "Gemma 3 27B",
}
OPTIONS = "".join(f"<option value={a}>{n}</option>" for a, n in MODELS.items())
PAGE = """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Model chat</title>
<style>body{font:16px/1.5 system-ui;max-width:800px;margin:auto;padding:16px;color:#1c2330}#log div{white-space:pre-wrap;overflow-wrap:anywhere;border:1px solid #dde1e8;border-radius:10px;padding:12px;margin:10px 0}#log .me{background:#eef3ff}textarea{width:100%;box-sizing:border-box}textarea,select,button{font:inherit;padding:8px}</style>
<h1>Model chat (no RAG)</h1><form id=f><label>Model <select id=m>""" + OPTIONS + """</select></label> <button type=button id=new>New chat</button>
<div id=log aria-live=polite></div><textarea id=q rows=3 required maxlength=20000 aria-label=Message placeholder="Enter to send, Shift+Enter for a new line"></textarea><button id=send>Send</button></form>
<script>const $=i=>document.getElementById(i);let msgs=[];
const add=(t,c)=>{const d=document.createElement('div');d.textContent=t;d.className=c;$('log').append(d);d.scrollIntoView();return d};
$('new').onclick=()=>{if($('send').disabled)return;msgs=[];$('log').replaceChildren()};
$('q').onkeydown=e=>{if(e.key=='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();$('f').requestSubmit()}};
$('f').onsubmit=async e=>{e.preventDefault();const q=$('q').value.trim();if(!q||$('send').disabled)return;
const name=$('m').selectedOptions[0].text,next=[...msgs,{role:'user',content:q}];add(q,'me');$('q').value='';$('send').disabled=true;const out=add(name+' is thinking…','');
try{const r=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({model:$('m').value,messages:next})});
const j=await r.json();if(!r.ok)throw Error(typeof j.detail=='string'?j.detail:JSON.stringify(j.detail));
out.textContent=name+' ('+j.seconds+'s)\\n'+j.text;msgs=[...next,{role:'assistant',content:j.text}]}
catch(x){out.textContent=name+' failed: '+x.message}$('send').disabled=false;$('q').focus()}</script></html>"""  # fmt: skip

app = FastAPI()
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class Chat(BaseModel):
    model: str
    messages: list[Message] = Field(min_length=1)


@app.get("/", response_class=HTMLResponse)
async def page() -> str:
    return PAGE


@app.post("/chat")
async def chat(body: Chat, request: Request) -> dict[str, str | float]:
    if request.headers.get("origin") != f"http://{request.headers.get('host')}":
        raise HTTPException(403, "post from this page only")  # another site must not spend money
    if body.model not in MODELS:
        raise HTTPException(400, "pick a listed model")
    s = get_settings()
    key = s.litellm_master_key.get_secret_value()
    try:
        async with httpx.AsyncClient(timeout=120) as http:
            r = await http.post(
                f"{s.litellm_url}/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={**body.model_dump(), "max_tokens": 4000},
            )
            r.raise_for_status()
    except httpx.HTTPStatusError as e:
        raise HTTPException(502, e.response.text[:500]) from e
    except httpx.HTTPError as e:
        raise HTTPException(502, f"gateway call failed: {type(e).__name__}") from e
    choice = r.json()["choices"][0]
    text = choice["message"]["content"] or "(empty reply)"
    if choice.get("finish_reason") == "length":
        text += "\n\n[cut off at 4000 tokens]"
    return {"text": text, "seconds": round(r.elapsed.total_seconds(), 1)}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8051, log_level="warning")
