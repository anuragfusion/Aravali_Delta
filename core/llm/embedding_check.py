"""Does the gateway really run the embedding model we record? (ADR 0022)

`embed` has no fallback, so the model behind the alias is whatever the gateway is configured with.
The response of an embedding call and the spend row carry only the ALIAS ("embed"), so neither can
prove it. The gateway's admin info lists the real model behind each alias; a vector row is stamped
with `settings.embedding_model`, so a mismatch here would stamp vectors from one model with the name
of another. That fails at startup, loudly, before any vector is written.
"""

import asyncio

import httpx

from core.config.settings import Settings
from core.config.tasks import Task
from core.llm.errors import GatewayError


class EmbeddingModelMismatch(GatewayError):
    """The model configured for `embedding_model` is not what the gateway runs behind `embed`."""


# VERIFY: checked once at startup; a later gateway change is not detected (docs/verify.md)
async def assert_embedding_model(http: httpx.AsyncClient, settings: Settings) -> None:
    alias = settings.task_models[Task.EMBED].alias
    try:
        res = await http.get(
            f"{settings.litellm_url}/model/info",
            headers={"Authorization": f"Bearer {settings.litellm_master_key.get_secret_value()}"},
            timeout=settings.llm_timeout_seconds,
        )
        res.raise_for_status()
        entries = res.json().get("data", [])
    except (httpx.HTTPError, ValueError) as exc:
        raise GatewayError(
            f"could not read the gateway's model list: {exc.__class__.__name__}"
        ) from exc
    running = [
        e.get("litellm_params", {}).get("model") for e in entries if e.get("model_name") == alias
    ]
    if running != [settings.embedding_model]:
        raise EmbeddingModelMismatch(
            f"settings say the embedding model is {settings.embedding_model!r}; "
            f"the gateway runs {running or 'nothing'} behind {alias!r}"
        )


async def wait_for_embedding_model(
    http: httpx.AsyncClient, settings: Settings, attempts: int = 10, delay: float = 3.0
) -> None:
    """A worker may start before the gateway is ready, so a gateway error is retried a few times.
    A mismatch is a real answer and is never retried."""
    for attempt in range(attempts):
        try:
            return await assert_embedding_model(http, settings)
        except EmbeddingModelMismatch:
            raise
        except GatewayError:
            if attempt == attempts - 1:
                raise
            await asyncio.sleep(delay)
