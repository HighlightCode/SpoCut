"""rag-service: Blazor 서버(C#)가 호출하는 AutoRAG 기반 API.

실행:  cd rag-service && uvicorn app.main:app --port 8000
"""
from __future__ import annotations

import logging
import threading
import time
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import imagegen, licensing, llm, recap, retriever, store
from .references import ReferenceLibrary
from .settings import DATA_DIR

logging.basicConfig(level=logging.INFO)
app = FastAPI(title="Webtoon Recap RAG Service")

# 생성된 컷/레퍼런스 이미지 서빙: /files/renders/..., /files/references/...
for sub in ("renders", "references"):
    (DATA_DIR / sub).mkdir(parents=True, exist_ok=True)
    app.mount(f"/files/{sub}", StaticFiles(directory=DATA_DIR / sub), name=sub)


class RecapReq(BaseModel):
    work_id: str
    up_to_episode: int = Field(ge=1)
    max_scenes: int = Field(default=6, ge=1, le=12)


class AskReq(BaseModel):
    work_id: str
    up_to_episode: int = Field(ge=1)
    question: str


class RenderReq(RecapReq):
    backend: str | None = None   # codex | openai | mock (미지정 시 자동)
    force: bool = False


def _gate(work_id: str, capability: str, what: str) -> None:
    try:
        licensing.require(work_id, capability, what)
    except licensing.LicenseBlocked as e:
        raise HTTPException(403, str(e))


def _work(work_id: str) -> store.Work:
    try:
        return store.get_work(work_id)
    except KeyError:
        raise HTTPException(404, f"작품 없음: {work_id}")


@app.get("/health")
def health():
    try:
        image_backend = imagegen.get_backend().name
    except Exception as e:  # noqa: BLE001
        image_backend = f"unavailable: {e}"
    return {"ok": True, "llm_mode": llm.mode(), "image_backend": image_backend,
            "retrieval": {w.work_id: retriever.status(w.work_id) for w in store.list_works()}}


@app.get("/works")
def works():
    return [w.__dict__ for w in store.list_works()]


@app.post("/recap")
def make_recap(req: RecapReq):
    w = _work(req.work_id)
    up_to = min(req.up_to_episode, w.episode_count)
    return recap.build_recap(w.work_id, w.title, up_to, req.max_scenes)


@app.post("/ask")
def ask(req: AskReq):
    w = _work(req.work_id)
    try:
        hits = retriever.retrieve(w.work_id, req.up_to_episode, req.question)
    except FileNotFoundError as e:
        raise HTTPException(409, str(e))

    answer = recap.answer(w.title, req.up_to_episode, req.question, hits)
    return {
        "answer": answer,
        "sources": [
            {"doc_id": r.doc_id, "episode": int(r.episode), "snippet": r.contents[:160]} for r in hits.itertuples()
        ],
    }


# ------------------------------------------------------------------ 이미지
@app.get("/references/{work_id}")
def references(work_id: str, up_to_episode: int | None = None):
    _work(work_id)
    lib = ReferenceLibrary(work_id)
    refs = lib.visible(up_to_episode) if up_to_episode else list(lib.refs.values())
    def url(rel: str | None) -> str | None:
        return f"/files/references/{work_id}/{rel}" if rel else None

    return [
        {"kind": r.kind, "name": r.name, "first_episode": r.first_episode,
         "user_image": url(r.image), "generated": {b: url(p) for b, p in r.generated.items()}}
        for r in refs
    ]


_jobs: dict[str, dict] = {}
_render_lock = threading.Lock()  # Codex 를 동시에 여러 개 띄우지 않도록 한 번에 한 작업


def _start_job(backend_name: str | None, work) -> tuple[dict, object]:
    try:
        backend = imagegen.get_backend(backend_name)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))
    job_id = uuid.uuid4().hex[:12]
    job = _jobs[job_id] = {"job_id": job_id, "status": "queued", "backend": backend.name, "log": [],
                           "result": None, "error": None,
                           "progress": {"pct": 0, "label": "대기 중", "started": time.time()}}
    return job, backend


class _Progress:
    """작업 로그(문자열)와 진행도(%, 단계 이름)를 함께 받는 콜백. 파이프라인은 pct(...) 가 있으면 호출한다."""

    def __init__(self, job: dict):
        self.job = job

    def __call__(self, msg: str) -> None:
        self.job["log"].append(msg)

    def pct(self, value: float, label: str | None = None) -> None:
        cur = self.job["progress"]
        cur["pct"] = int(max(cur["pct"], min(99, value)))  # 되돌아가지 않고, 100 은 완료 때만
        if label:
            cur["label"] = label


def _run_job(job: dict, fn) -> dict:
    def run():
        with _render_lock:
            job["status"] = "running"
            job["progress"].update(pct=1, label="시작", started=time.time())
            try:
                job["result"], job["status"] = fn(_Progress(job)), "done"
                job["progress"].update(pct=100, label="완료")
            except Exception as e:  # noqa: BLE001
                logging.exception("이미지 작업 실패")
                job["error"], job["status"] = str(e), "failed"

    threading.Thread(target=run, daemon=True).start()
    return {"job_id": job["job_id"], "status": job["status"], "backend": job["backend"]}


@app.post("/images/render")
def start_render(req: RenderReq):
    """이미지 생성은 수 분 걸리므로 작업으로 시작하고 /images/jobs/{id} 로 진행률을 조회한다."""
    w = _work(req.work_id)
    _gate(w.work_id, "ai_image_generation", "AI 이미지 생성")
    up_to = min(req.up_to_episode, w.episode_count)
    job, backend = _start_job(req.backend, w)

    def work(progress):
        res = imagegen.render(w.work_id, w.title, up_to, req.max_scenes, backend, progress, req.force)
        base = f"/files/{res['dir']}"
        res["stitched_url"] = f"{base}/{res['stitched']}"
        for s in res["scenes"]:
            s["panel_url"] = f"{base}/{s['panel']}"
        return res

    return _run_job(job, work)


class GifReq(BaseModel):
    work_id: str
    up_to_episode: int = Field(ge=1)
    recent: int = Field(default=3, ge=1, le=10)
    from_episode: int | None = Field(default=None, ge=1)
    duration_seconds: int | None = Field(default=None, ge=10, le=600)
    cuts_per_episode: int = Field(default=1, ge=1, le=3)   # 요약 분량: 회차당 컷 수
    grid: bool | None = None                      # 2x2 한 장으로 4컷씩 생성 (기본 켬)
    rich_dialogue: bool | None = None             # 대화·자막 풍부하게 (기본 켬)
    backend: str | None = None                   # 이미지: codex | openai | mock
    llm: str | None = None                       # 콘티: openai | codex | mock (미지정: 서버 LLM, mock 이면 codex 가능 시 codex)
    force: bool = False


@app.post("/images/gif")
def start_gif(req: GifReq):
    """직전 N화 다시보기 GIF (원문 대사 말풍선 + 자막 + 타이틀/기억할 것 카드)."""
    from . import animation

    w = _work(req.work_id)
    to_ep = min(req.up_to_episode, w.episode_count)
    from_ep = req.from_episode or max(1, to_ep - req.recent + 1)
    if from_ep > to_ep or to_ep - from_ep >= 10:
        raise HTTPException(400, '회차 범위는 시작부터 끝까지 최대 10화여야 합니다.')
    provider = req.llm or (llm.mode() if not llm.is_mock() else ("codex" if imagegen.find_codex() else "mock"))
    job, backend = _start_job(req.backend, w)
    job["llm"] = provider

    def work(progress):
        meta = animation.make_recap_gif(w.work_id, w.title, from_ep, to_ep, backend, progress, req.force, provider,
                                        req.duration_seconds, req.cuts_per_episode,
                                        req.grid is not False, req.rich_dialogue is not False)
        meta["gif_url"] = f"/files/{meta['gif']}"
        return meta

    return _run_job(job, work)


@app.get("/images/gifs")
def gif_history(work_id: str | None = None):
    """이미 만들어 둔 다시보기 GIF 목록 (최신순)."""
    from . import animation

    return animation.list_gifs(work_id)


@app.get("/images/jobs/{job_id}")
def render_job(job_id: str):
    if job_id not in _jobs:
        raise HTTPException(404, "작업 없음")
    return _jobs[job_id]
