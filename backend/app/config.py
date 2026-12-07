"""Runtime configuration, read from environment variables (see .env.example)."""
import os

from dotenv import load_dotenv

load_dotenv()


def _normalise_db_url(url: str) -> str:
    # Hosting providers (Render, Railway, Heroku) hand out postgres:// or postgresql://
    # URLs; SQLAlchemy needs to be told to use the psycopg v3 driver.
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


DATABASE_URL = _normalise_db_url(
    os.getenv("DATABASE_URL", "postgresql+psycopg://roster:roster@localhost:5432/roster")
)
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
SOLVER_TIME_LIMIT_SECONDS = float(os.getenv("SOLVER_TIME_LIMIT_SECONDS", "15"))
AUTO_SEED = os.getenv("AUTO_SEED", "true").lower() in ("1", "true", "yes")
# If set (and the folder exists) FastAPI also serves the built React app from it,
# which makes a single-container deployment possible.
STATIC_DIR = os.getenv("STATIC_DIR", "")
