"""Create the dev bucket on the local S3-compatible store. Refuses to run against AWS.

uv run python -m ops.ensure_bucket
"""

import asyncio

from core.config.settings import get_settings
from core.storage.s3 import S3Store


async def main() -> None:
    store = S3Store(get_settings())
    await store.ensure_bucket()
    print("bucket ready")


if __name__ == "__main__":
    asyncio.run(main())
