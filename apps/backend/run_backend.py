import uvicorn

from app.main import app
from migration_runner import run_migrations

if __name__ == "__main__":
    print("Starting SIMS backend...")

    run_migrations()

    print("Starting FastAPI...")

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8000,
    )
