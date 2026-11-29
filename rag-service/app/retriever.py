"""스포일러 안전 검색 — 검색은 전부 AutoRAG 가 한다.

data/autorag/{work_id}/{N}/ 의 가장 최근 trial 을 Runner.from_trial_folder 로 불러와 쓰고,
AutoRAG 가 돌려준 문서 중 "N화 이후" 것은 반드시 걸러낸다.
(예전의 rank_bm25 직접 호출 fallback 은 제거했다. 최적화 결과가 없으면 오류를 낸다.)

최적화 결과 만들기 (rag-service, .venv-autorag):
    python scripts/build_corpus.py {work_id} --chunk 140 --overlap 0
    python scripts/make_qa.py     {work_id} --llm codex
    python scripts/run_autorag.py {work_id}
"""
from __future__ import annotations

import logging
import threading
from functools import lru_cache
from pathlib import Path

import pandas as pd

from .settings import AUTORAG_PROJECT_DIR
from .store import load_corpus

log = logging.getLogger(__name__)
_lock = threading.Lock()  # Runner 는 PROJECT_DIR 환경변수를 쓰므로 로드/실행을 직렬화


class AutoRagNotReady(FileNotFoundError):
    """AutoRAG 최적화 결과(trial)가 없거나 AutoRAG 를 불러올 수 없을 때."""


def latest_trial(work_id: str) -> Path | None:
    root = AUTORAG_PROJECT_DIR / work_id
    trials = [p for p in root.glob("*") if p.is_dir() and p.name.isdigit() and (p / "summary.csv").exists()] \
        if root.exists() else []
    return max(trials, key=lambda p: int(p.name)) if trials else None


@lru_cache(maxsize=8)
def _runner(work_id: str, trial: str):
    try:
        from autorag.deploy import Runner
    except ImportError as e:
        raise AutoRagNotReady(
            "AutoRAG 가 설치되어 있지 않습니다. .venv-autorag 로 실행하세요 "
            "(pip install -r requirements-autorag.txt).") from e
    log.info("AutoRAG trial 로드: %s", trial)
    return Runner.from_trial_folder(trial)


@lru_cache(maxsize=8)
def _best_modules(trial: str) -> dict:
    """trial 의 summary.csv 에서 노드별로 AutoRAG 가 고른 모듈/파라미터."""
    df = pd.read_csv(Path(trial) / "summary.csv", encoding="utf-8")
    return {r.node_type: f"{r.best_module_name} {r.best_module_params}" for r in df.itertuples()}


def _id_column(trial: str) -> str:
    """파이프라인의 마지막 검색 노드가 내놓는 문서 id 열 이름 (AutoRAG 0.3.27).
    lexical → retrieved_ids_lexical, semantic → retrieved_ids_semantic, hybrid → retrieved_ids"""
    nodes = list(_best_modules(trial))
    if "hybrid_retrieval" in nodes:
        return "retrieved_ids"
    last = next((n for n in reversed(nodes) if n in ("semantic_retrieval", "lexical_retrieval")), "lexical_retrieval")
    return "retrieved_ids_semantic" if last == "semantic_retrieval" else "retrieved_ids_lexical"


def _refresh_ollama_clients(runner) -> None:
    """semantic 검색(OllamaEmbedding)은 두 번째 질의부터 멈춘다: AutoRAG 가 질의마다 이벤트 루프를
    run_until_complete 로 돌리는데, 임베딩 객체가 첫 질의의 루프에 묶인 비동기 HTTP 클라이언트를
    그대로 재사용하기 때문이다. 질의 직전에 클라이언트만 새로 만들어 준다 (AutoRAG 로직은 그대로)."""
    for inst in getattr(runner, "module_instances", []) or []:
        emb = getattr(inst, "embedding_model", None)
        if emb is None or not hasattr(emb, "_async_client"):
            continue
        try:
            import ollama
            emb._async_client = ollama.AsyncClient(host=emb.base_url)
        except Exception as e:  # pragma: no cover
            log.warning("Ollama 비동기 클라이언트 갱신 실패: %s", e)


def status(work_id: str) -> dict:
    t = latest_trial(work_id)
    return {"engine": "autorag", "ready": t is not None, "trial": t.as_posix() if t else None,
            "best": _best_modules(str(t)) if t else None}


def retrieve(work_id: str, up_to_episode: int, query: str, k: int = 6, from_episode: int = 1) -> pd.DataFrame:
    trial = latest_trial(work_id)
    if trial is None:
        raise AutoRagNotReady(
            f"{work_id} 의 AutoRAG 최적화 결과가 없습니다. "
            f"python scripts/run_autorag.py {work_id} 를 먼저 실행하세요 (build_corpus → make_qa → run_autorag).")

    corpus = load_corpus(work_id)
    allowed = corpus[(corpus["episode"] >= from_episode) & (corpus["episode"] <= up_to_episode)]
    if allowed.empty:
        return allowed

    with _lock:
        runner = _runner(work_id, str(trial))
        _refresh_ollama_clients(runner)
        got = runner.run(query, result_column=_id_column(str(trial)))
    got = got[0] if got and isinstance(got[0], (list, tuple)) else got

    allowed_ids = set(allowed["doc_id"])
    ids = [i for i in got if i in allowed_ids][:k]  # ← 스포일러 컷오프 (순서는 AutoRAG 순위 그대로)
    if not ids:
        return allowed.iloc[0:0]
    return allowed.set_index("doc_id").loc[ids].reset_index()
