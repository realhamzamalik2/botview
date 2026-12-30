"""The local web page."""

from __future__ import annotations

import json
import queue
import threading
import uuid
from collections import OrderedDict

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from botview import report
from botview.bots import select
from botview.fetch import Fetcher, clean_url
from botview.render import BrowserMissing, Renderer
from botview.service import Result, check

KEEP = 20
MEDIA = {"html": "text/html", "json": "application/json", "csv": "text/csv"}


class Ask(BaseModel):
    url: str = Field(max_length=2000)
    bots: str = "core"


def create_app(delay: float = 1.0) -> FastAPI:
    app = FastAPI(title="BotView", docs_url=None, redoc_url=None, openapi_url=None)
    # Only answer to local names, so another website cannot reach the tool through DNS tricks.
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )
    saved: OrderedDict[str, Result] = OrderedDict()
    one_at_a_time = threading.Lock()  # one browser at a time keeps memory use low

    @app.get("/", response_class=HTMLResponse)
    def home() -> str:
        return report.app_page()

    @app.post("/api/check")
    def run(ask: Ask) -> StreamingResponse:
        try:
            bots, url = select(ask.bots), clean_url(ask.url)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        messages: queue.Queue[dict | None] = queue.Queue()

        def work() -> None:
            try:
                with one_at_a_time, Fetcher(delay) as fetcher, Renderer() as renderer:
                    result = check(
                        url, bots, fetcher, renderer, progress=lambda m: messages.put({"step": m})
                    )
                key = uuid.uuid4().hex[:12]
                saved[key] = result
                while len(saved) > KEEP:
                    saved.popitem(last=False)
                messages.put({"id": key, "html": report.fragment(result)})
            except BrowserMissing as exc:
                messages.put({"error": str(exc)})
            except Exception as exc:  # the page must always hear how the check ended
                messages.put({"error": f"The check failed: {type(exc).__name__}: {exc}"})
            finally:
                messages.put(None)

        threading.Thread(target=work, daemon=True).start()

        def stream():
            while (message := messages.get()) is not None:
                yield json.dumps(message, ensure_ascii=False) + "\n"

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    @app.get("/api/report/{key}.{kind}")
    def download(key: str, kind: str) -> Response:
        if key not in saved or kind not in report.RENDERERS:
            raise HTTPException(404, "This report is no longer available. Run the check again.")
        return Response(
            report.RENDERERS[kind]([saved[key]]),
            media_type=MEDIA[kind],
            headers={"Content-Disposition": f'attachment; filename="botview-report.{kind}"'},
        )

    return app
