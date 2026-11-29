"""컷 안에서 인물(얼굴)이 어디 있는지 찾아 말풍선을 올바른 인물에게 붙인다.

왜 필요한가
  말풍선을 컷마다 왼쪽/오른쪽으로 번갈아 놓으면, 말하는 사람이 반대쪽에 서 있을 때 어긋난다.

어떻게 찾나 (세 단계, 앞 단계가 확실하면 뒤 단계는 건너뜀)
  1) 계획: 콘티의 연출(staging.positions)이 "누구는 왼쪽, 누구는 오른쪽"을 이미지 프롬프트에 넣어 그리게 했다.
  2) 관측: 완성된 컷을 로컬 비전 모델(Ollama qwen2.5-vl)에 보여 주고, 인물마다 외형 설명(= 레퍼런스 라이브러리에서
     이름으로 찾은 설명)과 대조해 얼굴 중심이 가로 5등분 중 몇 번째 칸에 있는지 묻는다.
  3) 검증: 계획과 관측이 다르면, 두 후보 영역을 세로로 잘라 그 인물의 레퍼런스 얼굴 이미지와
     나란히 보여 주며 "같은 인물인가?" 만 묻는다. 위치를 좌표로 묻는 것보다 같은지 아닌지 묻는 쪽이 작은 모델에도 훨씬 정확하다.
  결과는 컷 이미지 옆 *.pos.json 에 저장해 다시 만들 때는 비전 모델을 부르지 않는다.
  비전 모델을 쓸 수 없으면(Ollama 꺼짐 등) 계획 위치를 그대로 쓴다.
"""
from __future__ import annotations

import hashlib
import json
import logging
import tempfile
from pathlib import Path
from typing import Callable

from PIL import Image

from . import llm
from .references import ReferenceLibrary

log = logging.getLogger(__name__)

SLOT_X = {"left": 0.2, "center": 0.5, "right": 0.8}      # 연출 계획의 칸 → 가로 위치
COL_X = {1: 0.1, 2: 0.3, 3: 0.5, 4: 0.7, 5: 0.9}          # 관측: 가로를 5등분한 칸의 중심
AGREE = 0.2                                                  # 계획과 관측이 이 안쪽이면 같은 위치로 본다


def _slot_name(x: float) -> str:
    return "left" if x < 0.35 else "right" if x > 0.65 else "center"


def _observe(panel: Path, who: dict[str, str]) -> dict[str, float | None]:
    lines = "\n".join(f"- {n}: {d}" for n, d in who.items())
    out = llm.chat(
        "You analyse comic panels. Output JSON only.",
        "Characters (appearance):\n" + lines +
        "\n\nDivide the image width into FIVE equal vertical columns numbered 1 (leftmost) to 5 (rightmost). "
        "For each character visible, give the column that contains the CENTER of his/her face. If not visible use null.\n"
        'JSON: {"columns": {"<name>": 1|2|3|4|5|null}}',
        json_mode=True, provider="ollama", images=[panel])
    res = {}
    for n, v in (json.loads(out).get("columns") or {}).items():
        res[n] = COL_X.get(int(v)) if isinstance(v, (int, float)) and int(v) in COL_X else None
    return res


def _face_of(ref_img: Path) -> Image.Image:
    """레퍼런스 시트(왼쪽 전신 + 오른쪽 얼굴 클로즈업)에서 얼굴 쪽을 쓴다."""
    im = Image.open(ref_img).convert("RGB")
    return im.crop((im.width // 2, 0, im.width, im.height)) if im.width >= im.height * 1.2 else im


def _same(ref_face: Image.Image, crop: Image.Image, name: str) -> bool:
    with tempfile.TemporaryDirectory() as td:
        a, b = Path(td) / "ref.png", Path(td) / "crop.png"
        ref_face.thumbnail((512, 512))
        crop.thumbnail((640, 640))
        ref_face.save(a)
        crop.save(b)
        out = llm.chat(
            "You compare anime characters. Output JSON only.",
            f"Image 1 is the reference sheet (face close-up) of the character '{name}'. Image 2 is a part of a comic panel. "
            "Is the character from image 1 clearly visible in image 2 (same face shape, hair and clothing style)? "
            'JSON: {"same": true|false}', json_mode=True, provider="ollama", images=[a, b])
    return bool(json.loads(out).get("same"))


def locate(lib: ReferenceLibrary, panel: Path, names: list[str], planned: dict[str, str],
           backend: str | None = None, progress: Callable[[str], None] | None = None) -> dict[str, dict]:
    """{이름: {"x": 0~1(컷 이미지 가로 비율), "source": plan | plan+vlm | vlm | verified}}"""
    say = progress or (lambda m: None)
    names = [n for n in dict.fromkeys(names) if n]
    cache = panel.with_suffix(".pos.json")
    key = hashlib.md5(json.dumps([names, planned, panel.stat().st_mtime_ns, 2]).encode()).hexdigest()
    if cache.exists():
        c = json.loads(cache.read_text(encoding="utf-8"))
        if c.get("key") == key:
            return c["positions"]

    result: dict[str, dict] = {}
    for n in names:  # 기본값 = 계획
        if planned.get(n) in SLOT_X:
            result[n] = {"x": SLOT_X[planned[n]], "source": "plan"}

    refs = {n: lib.find(n) for n in names}
    who = {n: r.description[:300] for n, r in refs.items() if r and r.description}
    try:
        seen = _observe(panel, who) if who else {}
    except Exception as e:  # noqa: BLE001  (Ollama 꺼짐 등 → 계획 위치만 사용)
        say(f"얼굴 위치 관측 건너뜀({e.__class__.__name__}) — 계획한 배치를 사용")
        seen = {}

    im = None
    for n in names:
        ox = seen.get(n)
        if ox is None:
            continue
        px = SLOT_X.get(planned.get(n, ""))
        if px is None or abs(px - ox) <= AGREE:
            result[n] = {"x": ox, "source": "vlm" if px is None else "plan+vlm"}
            continue
        # 계획과 관측이 다르다 → 두 후보 영역을 잘라 그 인물의 레퍼런스 얼굴과 대조
        ref_img = lib.image_path(refs[n], backend) if refs.get(n) else None
        if ref_img is None:
            result[n] = {"x": ox, "source": "vlm"}
            continue
        im = im or Image.open(panel).convert("RGB")
        face = _face_of(ref_img)
        ok = {}
        for tag, cx in (("plan", px), ("vlm", ox)):
            box = (round(max(0, cx - 0.2) * im.width), 0, round(min(1, cx + 0.2) * im.width), im.height)
            ok[tag] = _same(face, im.crop(box), n)
        pick = "plan" if ok["plan"] and not ok["vlm"] else "vlm" if ok["vlm"] and not ok["plan"] else "plan"
        result[n] = {"x": px if pick == "plan" else ox, "source": "verified"}
        say(f"{n}: 계획 {_slot_name(px)} / 관측 {_slot_name(ox)} → 레퍼런스 대조 결과 {pick}")

    cache.write_text(json.dumps({"key": key, "positions": result}, ensure_ascii=False), encoding="utf-8")
    return result
