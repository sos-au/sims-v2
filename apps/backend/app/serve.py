"""Docker entry point: the shared log format, then the uvicorn server."""

import uvicorn

from app.core.config import settings
from app.core.database import SERVER_CONCURRENCY_LIMIT
from app.core.log_setup import configure_logging, register_thread_dump


def main() -> None:
    configure_logging(settings.LOG_LEVEL)
    register_thread_dump()
    uvicorn.run(
        "app.main:app",
        host=settings.BIND_HOST,
        port=settings.BIND_PORT,
        log_config=None,
        access_log=False,
        limit_concurrency=SERVER_CONCURRENCY_LIMIT,
    )


if __name__ == "__main__":
    main()
