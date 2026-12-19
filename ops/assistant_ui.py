"""Dev page: the streaming assistant, with the quoted-answer page and the raw inspector beside it.

    EMBEDDING_MODEL=ollama/bge-m3 uv run python -m ops.assistant_ui      # http://127.0.0.1:8050/assistant

This machine only, no login: never deploy it. Asking spends from the shared test budget (answer_lab)."""

import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import uvicorn
from fastapi import Request
from fastapi.responses import HTMLResponse, StreamingResponse

from ops.answer_lab import BudgetError
from ops.answer_ui import form_of, shell
from ops.assistant import Assistant
from ops.query_ui import app

PAGE = Path(__file__).with_name("assistant_page.html")


@app.get("/assistant", response_class=HTMLResponse)
async def assistant_page() -> str:
    return shell("Agency assistant (test)", PAGE.read_text())


@app.post("/assistant/ask")
async def assistant_ask(request: Request) -> StreamingResponse:
    """One JSON event a line. A POST from this page only: another site must not spend the budget."""
    f = await form_of(request)
    earlier = tuple(e for k in ("e1", "e2", "e3") if (e := f.get(k, "")))
    headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    return StreamingResponse(events(f.get("q", ""), earlier), media_type="application/x-ndjson", headers=headers)  # fmt: skip


async def events(q: str, earlier: tuple[str, ...]) -> AsyncIterator[str]:
    if not q:
        yield json.dumps({"kind": "error", "text": "Write a question first."}) + "\n"
        return
    try:
        async with httpx.AsyncClient(timeout=90) as http:
            async for e in Assistant(http).ask(q, earlier):
                yield json.dumps({"kind": e.kind, **e.data}, default=str) + "\n"
    except BudgetError as e:
        yield json.dumps({"kind": "error", "text": str(e)}) + "\n"


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8050, log_level="warning")
