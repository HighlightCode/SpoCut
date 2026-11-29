import os
from pathlib import Path

from dotenv import load_dotenv

SERVICE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(SERVICE_DIR / ".env")


def _path(env: str, default: str) -> Path:
    p = Path(os.getenv(env, default))
    return p if p.is_absolute() else (SERVICE_DIR / p).resolve()


DATA_DIR = _path("DATA_DIR", "../data")
RAW_DIR = DATA_DIR / "raw"              # data/raw/{work_id}/work.json, episodes/001.txt ...
PROCESSED_DIR = DATA_DIR / "processed"  # data/processed/{work_id}/corpus.parquet, qa.parquet, 요약 캐시
AUTORAG_PROJECT_DIR = _path("AUTORAG_PROJECT_DIR", "../data/autorag")

CHAT_MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-4.1-mini")
