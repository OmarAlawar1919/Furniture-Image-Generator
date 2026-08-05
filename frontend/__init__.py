# Load BACKEND_URL from .env when present (optional convenience for local runs).
from pathlib import Path

_env = Path(__file__).resolve().parent / ".env"
if _env.is_file():
    try:
        from dotenv import load_dotenv

        load_dotenv(_env)
    except ImportError:
        pass
