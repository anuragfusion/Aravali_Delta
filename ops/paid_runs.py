"""A paid tool's cost ledger and its model override, used by the question and verdict tools.

These parts were in `ops/structure_trial.py` on the shubham line (the override was `_settings` there) and
are copied as they were. That module's combined reading trial (the structure reader) was left out of the
merge; the module was renamed for what it holds (owner, track B, 2026-12-31)."""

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


def extract_alias_settings(alias: str) -> Settings:
    """Today's settings with the extract task sent to `alias`, and a longer model timeout."""
    s = get_settings()
    models = {**s.task_models, Task.EXTRACT: TaskConfig(alias=alias)}
    return s.model_copy(update={"task_models": models, "llm_timeout_seconds": 240.0})
