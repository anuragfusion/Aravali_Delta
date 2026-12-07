"""Every route of an app with its full path. FastAPI wraps `include_router` in `_IncludedRouter`
objects, so `app.routes` alone has no flat path for an included router; a test that asks "does every
route under X depend on Y" has to walk them."""

from collections.abc import Iterator
from typing import Any


def all_routes(routes: Any, prefix: str = "") -> Iterator[tuple[str, Any]]:
    for r in routes:
        if type(r).__name__ == "_IncludedRouter":
            yield from all_routes(r.original_router.routes, prefix + r.include_context.prefix)
        elif hasattr(r, "path"):
            yield prefix + r.path, r


def depends_on(route: Any, dependency: Any) -> bool:
    return dependency in {d.call for d in route.dependant.dependencies}
