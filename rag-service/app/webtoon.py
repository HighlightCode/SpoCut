"""웹툰(세로 스트립 이미지) 수집 → 컷 분할 → 글자 추출 → 회차 텍스트 + 컷 메타데이터.

입력 레이아웃
  data/raw/{work}/work.json            {"title", "kind": "웹툰", "characters": ["하윤 - ...", ...]}
  data/raw/{work}/license.json         licensing.py 참고 (출처·라이선스·AI 허용 범위)
  data/raw/{work}/pages/001/*.png      1화 이미지 (세로로 긴 스트립 또는 컷 이미지, 파일명 순서)
  data/raw/{work}/truth.json           (선택) 정답 글자 — OCR 정확도 측정과 --ocr truth 에 사용

출력
  data/panels/{work}/{ep:03d}/p01.png   분할된 컷 (원본 픽셀 그대로, 재생성·변형 없음)
  data/panels/{work}/panels.json        컷별 글자(대사/내레이션/효과음) 메타데이터
  data/raw/{work}/episodes/001.txt      회차 텍스트 → 기존 요약·AutoRAG 파이프라인이 그대로 사용

컷 이미지는 원본을 자르기만 하므로 AI 이미지 생성이 필요 없다. 글자 추출만 비전 모델(Codex)을 쓰며,
license.json 의 ai_text_processing 이 true 일 때만 허용한다 (false 면 truth.json 등 외부 텍스트만 가능).
"""
from __future__ import annotations

import difflib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image

from . import licensing, llm
from .settings import DATA_DIR, RAW_DIR
from .store import work_meta

PANELS_DIR = DATA_DIR / "panels"
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp"}
Progress = Callable[[str], None]


# ---------------------------------------------------------------- 입력 탐색
def page_dirs(work_id: str) -> list[tuple[int, Path]]:
    root = RAW_DIR / work_id / "pages"
    if not root.exists():
        return []
    out = []
    for p in root.iterdir():
        m = re.search(r"\d+", p.name)
        if p.is_dir() and m:
            out.append((int(m.group()), p))
    return sorted(out)


def is_webtoon(work_id: str) -> bool:
    return (PANELS_DIR / work_id / "panels.json").exists()


def load_panels(work_id: str) -> dict:
    return json.loads((PANELS_DIR / work_id / "panels.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 컷 분할
def _flat_runs(img: Image.Image, tol: float) -> list[tuple[int, int, tuple[int, ...]]]:
    """색이 한 가지로 평평한 연속 행 구간 (시작, 끝(미포함), 색)."""
    rgb = np.asarray(img.convert("RGB"), dtype=np.float32)
    flat = rgb.std(axis=1).max(axis=1) < tol            # 한 행 안에서 색 변화가 거의 없음
    med = np.median(rgb, axis=1)                        # 행의 대표 색
    runs, i, h = [], 0, len(flat)
    while i < h:
        if not flat[i]:
            i += 1
            continue
        j = i
        while j + 1 < h and flat[j + 1] and np.abs(med[j + 1] - med[i]).max() < 12:
            j += 1
        runs.append((i, j + 1, tuple(int(x) for x in med[i])))
        i = j + 1
    return runs


def slice_panels(strip: Image.Image, min_gap: int = 24, min_panel: int = 120, tol: float = 3.0) -> list[Image.Image]:
    """세로 스트립을 컷 사이의 빈 여백(흰색/검은색 등 평평한 줄)에서 자른다.

    - 평평한 줄이 min_gap 이상 이어진 구간만 컷 구분으로 본다 (그림 속 안개·하늘 같은 평평한 영역 오인 방지:
      여백 색은 흰색/검은색 후보를 우선하고, 둘 다 없으면 가장 자주 나온 색을 쓴다).
    - 컷이 min_panel 보다 낮으면 버린다 (부스러기).
    """
    runs = [r for r in _flat_runs(strip, tol) if r[1] - r[0] >= min_gap]
    if not runs:
        return [strip]

    def is_bg(c):  # 흰색/검은색에 가까운 여백
        return min(c) >= 235 or max(c) <= 20

    cands = [r for r in runs if is_bg(r[2])]
    if cands:
        gaps = cands
    else:  # 가장 자주 나온 색
        buckets: dict[tuple, list] = {}
        for r in runs:
            buckets.setdefault(tuple(x // 16 for x in r[2]), []).append(r)
        gaps = max(buckets.values(), key=len)

    panels, top = [], 0
    for a, b, _ in sorted(gaps) + [(strip.height, strip.height, None)]:
        if a - top >= min_panel:
            panels.append(strip.crop((0, top, strip.width, a)))
        top = b
    return panels or [strip]


# ---------------------------------------------------------------- 글자 추출
OCR_SYSTEM = "당신은 웹툰 컷의 글자를 그대로 옮겨 적는 OCR 입니다. 반드시 유효한 JSON 만 출력합니다."
OCR_USER = """첨부된 이미지는 웹툰의 한 컷입니다. 이미지 안에 실제로 보이는 한국어 글자만 읽어서 JSON 으로 답하세요.

{{"texts": [{{"kind": "dialogue|narration|sfx", "speaker": "말한 인물 이름 또는 null", "text": "보이는 그대로"}}], "visual_description": "눈에 보이는 인물 행동과 배경만 간결하게 설명"}}

- dialogue: 말풍선 안의 대사 / narration: 네모 상자·자막 형태의 설명 글 / sfx: 효과음
- 글자를 고치거나 의역하거나 맞춤법을 교정하지 말고, 보이는 그대로 옮기세요. 보이지 않는 글자를 지어내지 마세요.
- 읽는 순서(위→아래, 왼쪽→오른쪽)대로 나열하세요. 글자가 하나도 없으면 {{"texts": []}}
- speaker 는 말풍선의 말꼬리가 가리키는 인물이 다음 후보 중 누구인지 확실할 때만 쓰고, 확실하지 않으면 null: {names}"""


def _character_names(work_id: str) -> list[str]:
    return [c.split(" - ")[0] for c in work_meta(work_id).get("characters", [])]


def analyze_panel(work_id: str, panel_path: Path, provider: str = "codex") -> dict:
    raw = llm.chat(OCR_SYSTEM, OCR_USER.format(names=_character_names(work_id)), json_mode=True,
                   provider=provider, images=[panel_path])
    out = []
    data = json.loads(raw)
    for t in data.get("texts", []):
        text = str(t.get("text", "")).strip()
        if text:
            kind = t.get("kind") if t.get("kind") in ("dialogue", "narration", "sfx") else "dialogue"
            out.append({"kind": kind, "speaker": t.get("speaker") or None, "text": text})
    return {"texts": out, "visual_description": str(data.get("visual_description") or "").strip()}


def ocr_panel(work_id: str, panel_path: Path, provider: str = "codex") -> list[dict]:
    return analyze_panel(work_id, panel_path, provider)["texts"]


def load_truth(work_id: str) -> dict:
    f = RAW_DIR / work_id / "truth.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


# ---------------------------------------------------------------- 수집
def _episode_text(panels: list[dict]) -> str:
    lines = []
    for p in panels:
        if p.get('visual_description'):
            lines.append(f"[장면 설명] {p['visual_description']}")
        for t in p["texts"]:
            if t["kind"] == "narration":
                lines.append(t["text"])
            elif t["kind"] == "sfx":
                lines.append(f"({t['text']})")
            else:
                lines.append(f'{t["speaker"]}: "{t["text"]}"' if t.get("speaker") else f'"{t["text"]}"')
    return "\n".join(lines) + "\n"


def ingest(work_id: str, ocr: str = "codex", workers: int = 3, progress: Progress | None = None) -> dict:
    """pages/ → 컷 분할 → 글자 추출 → panels.json + episodes/*.txt.
    ocr: codex(비전 모델) | truth(truth.json 의 정답을 그대로 — 파이프라인 시험용)"""
    say = progress or print
    eps = page_dirs(work_id)
    if not eps:
        raise FileNotFoundError(f"data/raw/{work_id}/pages/NNN/ 에 회차 이미지가 없습니다.")
    if ocr != "truth":
        licensing.require(work_id, "ai_text_processing", "AI 글자 추출(OCR)")
    truth = load_truth(work_id) if ocr == "truth" else {}

    out_dir = PANELS_DIR / work_id
    out_dir.mkdir(parents=True, exist_ok=True)
    episodes, jobs = [], []
    for ep, d in eps:
        ep_dir = out_dir / f"{ep:03d}"
        ep_dir.mkdir(exist_ok=True)
        for old in ep_dir.glob("p*.png"):
            old.unlink()
        panels, idx = [], 0
        for img_path in sorted(f for f in d.iterdir() if f.suffix.lower() in IMG_EXT):
            for piece in slice_panels(Image.open(img_path)):
                idx += 1
                path = ep_dir / f"p{idx:02d}.png"
                piece.convert("RGB").save(path)
                panels.append({"index": idx, "image": path.relative_to(out_dir).as_posix(),
                               "size": list(piece.size), "texts": []})
        say(f"{ep}화: 컷 {len(panels)}개로 분할")
        episodes.append({"episode": ep, "panels": panels})
        jobs += [(ep, p) for p in panels]

    def work(job):
        ep, p = job
        if ocr == "truth":
            return job, {"texts": truth.get(str(ep), [{}] * 99)[p["index"] - 1].get("texts", [])}
        return job, analyze_panel(work_id, out_dir / p["image"], provider=ocr)

    with ThreadPoolExecutor(max_workers=workers if ocr != "truth" else 1) as ex:
        for n, ((ep, p), result) in enumerate(ex.map(work, jobs), 1):
            p.update(result)
            say(f"  [{n}/{len(jobs)}] {ep}화 컷{p['index']}: 글자 {len(p['texts'])}개 ({ocr})")

    ep_dir_txt = RAW_DIR / work_id / "episodes"
    ep_dir_txt.mkdir(exist_ok=True)
    for e in episodes:
        (ep_dir_txt / f"{e['episode']:03d}.txt").write_text(_episode_text(e["panels"]), encoding="utf-8")
    result = {"work_id": work_id, "ocr": ocr, "episodes": episodes}
    (out_dir / "panels.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


# ---------------------------------------------------------------- 정확도 측정
def _norm(s: str) -> str:
    return re.sub(r"[\s\"'“”‘’.,!?…·\-]", "", s)


def evaluate(work_id: str) -> dict:
    """panels.json(OCR) 을 truth.json 과 비교. 글자 단위 유사도, 완전 일치율, 화자/종류 정확도."""
    truth, got = load_truth(work_id), load_panels(work_id)
    rows = []
    for e in got["episodes"]:
        for p in e["panels"]:
            for t in truth.get(str(e["episode"]), [{}] * 99)[p["index"] - 1].get("texts", []):
                cands = [(difflib.SequenceMatcher(None, _norm(t["text"]), _norm(o["text"])).ratio(), o)
                         for o in p["texts"]]
                sim, o = max(cands, key=lambda x: x[0]) if cands else (0.0, None)
                rows.append({"ep": e["episode"], "panel": p["index"], "truth": t, "ocr": o, "sim": sim})
    n = len(rows)
    spk = [r for r in rows if r["truth"].get("speaker")]
    return {
        "items": n,
        "char_similarity": sum(r["sim"] for r in rows) / n if n else 0,
        "exact_match": sum(r["sim"] == 1.0 for r in rows) / n if n else 0,
        "kind_accuracy": sum(bool(r["ocr"]) and r["ocr"]["kind"] == r["truth"]["kind"] for r in rows) / n if n else 0,
        "speaker_accuracy": (sum(bool(r["ocr"]) and r["ocr"].get("speaker") == r["truth"]["speaker"] for r in spk)
                             / len(spk)) if spk else None,
        "rows": rows,
    }
