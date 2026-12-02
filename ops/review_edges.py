"""FBSPL staff: review proposed ontology edges. No HTTP and no agency access (invariant 8).

    uv run python -m ops.review_edges list
    uv run python -m ops.review_edges curate EDGE_ID --by "Your Name"
    uv run python -m ops.review_edges reject EDGE_ID --by "Your Name"

Runs as the service role. Every action is audited by the database function.
"""

import argparse
import asyncio
from uuid import UUID

from core.config.settings import DbRole, get_settings
from core.db import create_engine, plain_session
from core.db.repositories import review
from core.models.review import REFUSALS


async def _run(args: argparse.Namespace) -> int:
    engine = create_engine(get_settings(), DbRole.SERVICE)
    try:
        async with plain_session(engine) as session:
            if args.action == "list":
                for e in await review.fetch_edge_queue(session):
                    print(
                        f"{e.edge_id}  {e.from_name} --{e.relation}--> {e.to_name}  "
                        f"conf={e.confidence:.2f}  source={e.source}"
                    )
                return 0
            fn = review.touch_curate_edge if args.action == "curate" else review.touch_reject_edge
            status = await fn(session, UUID(args.edge_id), args.by)
        print(status)
        return 0 if status == "ok" else (2 if status in REFUSALS else 1)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["list", "curate", "reject"])
    parser.add_argument("edge_id", nargs="?")
    parser.add_argument("--by", help="the reviewer's name, recorded in the audit log")
    args = parser.parse_args()
    if args.action != "list" and not (args.edge_id and args.by):
        parser.error("curate and reject need EDGE_ID and --by NAME")
    raise SystemExit(asyncio.run(_run(args)))


if __name__ == "__main__":
    main()
