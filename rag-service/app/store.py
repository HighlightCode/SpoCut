"""작품/회차 원문과 AutoRAG 코퍼스 접근.

디렉터리 규약
  data/raw/{work_id}/work.json          {"title": "...", "kind": "웹소설" | "웹툰"}
  data/raw/{work_id}/episodes/001.txt   회차 원문 (웹툰은 OCR/대사 추출 텍스트 또는 컷 설명)
  data/processed/{work_id}/corpus.parquet  scripts/build_corpus.py 가 생성 (AutoRAG corpus 스키마)
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import pandas as pd

from .settings import PROCESSED_DIR, RAW_DIR

EP_RE = re.compile(r"(\d+)")


@dataclass(frozen=True)
class Work:
    work_id: str
    title: str
    kind: str
    episode_count: int


def work_meta(work_id: str) -> dict:
    f = RAW_DIR / work_id / "work.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def list_works() -> list[Work]:
    works = []
    if not RAW_DIR.exists():
        return works
    for d in sorted(p for p in RAW_DIR.iterdir() if p.is_dir()):
        meta = work_meta(d.name)
        works.append(Work(d.name, meta.get("title", d.name), meta.get("kind", "웹소설"), len(episode_files(d.name))))
    return works


def get_work(work_id: str) -> Work:
    for w in list_works():
        if w.work_id == work_id:
            return w
    raise KeyError(work_id)


def episode_files(work_id: str) -> list[tuple[int, Path]]:
    ep_dir = RAW_DIR / work_id / "episodes"
    if not ep_dir.exists():
        return []
    out = []
    for f in ep_dir.glob("*.txt"):
        m = EP_RE.search(f.stem)
        if m:
            out.append((int(m.group(1)), f))
    return sorted(out)


def read_episode(work_id: str, episode: int) -> str:
    for ep, f in episode_files(work_id):
        if ep == episode:
            return f.read_text(encoding="utf-8")
    raise KeyError(f"{work_id} {episode}화")


def processed_dir(work_id: str) -> Path:
    d = PROCESSED_DIR / work_id
    d.mkdir(parents=True, exist_ok=True)
    return d


@lru_cache(maxsize=32)
def load_corpus(work_id: str) -> pd.DataFrame:
    """AutoRAG corpus.parquet (doc_id, contents, metadata{episode,...}) + episode 컬럼 펼침."""
    path = PROCESSED_DIR / work_id / "corpus.parquet"
    if not path.exists():
        raise FileNotFoundError(f"{path} 가 없습니다. python scripts/build_corpus.py {work_id} 를 먼저 실행하세요.")
    df = pd.read_parquet(path)
    df["episode"] = df["metadata"].map(lambda m: int(m["episode"]))
    return df
