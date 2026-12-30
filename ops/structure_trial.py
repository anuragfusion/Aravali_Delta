"""A paid tool's cost ledger and its model override, used by the question and verdict tools.

MERGE TRIAL (2026-12-29): trimmed to the parts other ops tools import (`Ledger`, `_settings`), copied as
they were on the shubham line. The combined reading trial this module also held (the structure reader)
was left out of the merge."""

import json
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

from core.config.settings import Settings, TaskConfig, get_settings
from core.config.tasks import Task


class Ledger:
    """Costs of every call so far, in a file, so a stopped run resumes under the same budget."""

    def __init__(self, path: Path, budget: Decimal) -> None:
        self.path, self.budget = path, budget
        lines = path.read_text().splitlines() if path.exists() else []
        self.spent = sum((Decimal(json.loads(x)["cost"]) for x in lines), Decimal(0))

    async def sink(self, record: Any) -> None:
        self.spent += record.cost
        with self.path.open("a") as f:
            f.write(json.dumps({"cost": str(record.cost), "at": time.time()}) + "\n")

    def over(self) -> bool:
        return self.spent >= self.budget


def _settings(alias: str) -> Settings:
    s = get_settings()
    models = {**s.task_models, Task.EXTRACT: TaskConfig(alias=alias)}
    return s.model_copy(update={"task_models": models, "llm_timeout_seconds": 240.0})
