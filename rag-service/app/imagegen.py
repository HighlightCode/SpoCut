"""장면 이미지 생성 + 레퍼런스 기반 일관성 유지 + 세로 이어붙이기.

IMAGE_BACKEND
  codex  : Codex CLI(`codex exec`)의 이미지 생성 도구 사용. ChatGPT 로그인으로 동작, API 키 불필요.
           레퍼런스 이미지는 `--image` 로 첨부한다.
  openai : OpenAI Images API. 레퍼런스가 있으면 images.edit(여러 장 입력), 없으면 images.generate.
  mock   : 키/로그인 없이 흐름을 테스트하는 자리표시 이미지 (캡션 + 첨부된 레퍼런스 썸네일).
  미설정 : codex 실행 파일이 있으면 codex → OPENAI_API_KEY 가 있으면 openai → 아니면 mock

흐름 (render)
  1) recap.build_recap 으로 N화까지 장면 카드 생성 (스포일러 컷오프 그대로)
  2) 장면마다 ReferenceLibrary.select → 필요한 레퍼런스 결정
  3) 아직 이미지가 없는 레퍼런스는 레퍼런스 시트를 먼저 생성해 라이브러리에 저장 (한 번만)
  4) 레퍼런스를 첨부해 장면 컷 생성 → data/renders/{work}/{N}/panel_XX.png
  5) 세로로 이어붙여 recap.png, 사용한 레퍼런스 기록 render.json
"""
from __future__ import annotations

import base64
import glob
import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

from . import licensing, recap
from .references import Ref, ReferenceLibrary
from .settings import DATA_DIR

log = logging.getLogger(__name__)

STYLE = os.getenv(
    "IMAGE_STYLE",
    "Korean webtoon style, clean line art, soft cel shading, muted ocean color palette, "
    "cinematic composition, no text, no speech bubbles, no captions, no watermark.",
)
RENDERS_DIR = DATA_DIR / "renders"
Progress = Callable[[str], None]


# ---------------------------------------------------------------- backends
def find_codex() -> str | None:
    if os.getenv("CODEX_PATH") and Path(os.environ["CODEX_PATH"]).exists():
        return os.environ["CODEX_PATH"]
    if p := shutil.which("codex"):
        return p
    local = os.getenv("LOCALAPPDATA")
    if local:  # Codex 데스크톱 앱에 포함된 CLI
        found = sorted(glob.glob(os.path.join(local, "OpenAI", "Codex", "bin", "*", "codex.exe")), key=os.path.getmtime)
        if found:
            return found[-1]
    return None


class CodexBackend:
    name = "codex"

    def __init__(self, exe: str, timeout: int = int(os.getenv("CODEX_IMAGE_TIMEOUT", "900"))):
        self.exe, self.timeout = exe, timeout

    def generate(self, prompt: str, refs: list[Path], out: Path) -> None:
        """codex exec 로 이미지 1장 생성.

        Codex 는 생성한 이미지를 ~/.codex/generated_images/<thread_id>/ 에 저장한다.
        (샌드박스가 작업 폴더에 쓴 파일은 Windows ACL 때문에 다른 프로세스가 못 읽을 수 있어서,
         Codex 에게 복사를 시키지 않고 원본 위치에서 직접 가져온다 → 샌드박스도 read-only 로 충분)
        """
        out.parent.mkdir(parents=True, exist_ok=True)
        ref_note = (
            f"{len(refs)} reference image(s) are attached. Pass them to the image generation tool as "
            "reference/input images and keep every attached character's face, hairstyle, outfit and every "
            "attached place's architecture and colors exactly the same.\n"
            if refs else ""
        )
        instruction = (
            "Use your built-in image generation tool to create exactly ONE image. Do not run shell commands, "
            "do not write code, do not create more than one image. When the image is generated, reply 'done'.\n"
            f"{ref_note}\nIMAGE PROMPT:\n{prompt}"
        )
        with tempfile.TemporaryDirectory(prefix="codex-img-") as work:
            cmd = [self.exe, "exec", "--skip-git-repo-check", "--ephemeral", "-s", "read-only",
                   "-C", work, "--color", "never", "--json"]
            cmd += [f"--image={p}" for p in refs]
            cmd += ["-"]  # 프롬프트는 stdin 으로 (--image 가 위치 인자를 삼키지 않도록)
            started = time.time()
            proc = subprocess.run(cmd, input=instruction, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=self.timeout)

        thread_id = None
        for line in (proc.stdout or "").splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "thread.started":
                thread_id = ev.get("thread_id")
                break

        gen = Path(os.getenv("CODEX_HOME", Path.home() / ".codex")) / "generated_images"
        search = gen / thread_id if thread_id and (gen / thread_id).exists() else gen
        fresh = sorted((p for p in search.rglob("*.png") if p.stat().st_mtime >= started - 1),
                       key=lambda p: p.stat().st_mtime)
        if not fresh:
            msgs = [json.loads(l).get("item", {}).get("text", "") for l in (proc.stdout or "").splitlines()
                    if l.startswith("{") and '"agent_message"' in l]
            raise RuntimeError(f"Codex 이미지 생성 실패 (exit {proc.returncode}, thread {thread_id}). "
                               f"Codex 응답: {' / '.join(m for m in msgs if m)[-500:]}")
        shutil.copyfile(fresh[-1], out)


class OpenAIBackend:
    name = "openai"

    def __init__(self):
        from openai import OpenAI

        self.client = OpenAI()
        self.model = os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-1")

    def generate(self, prompt: str, refs: list[Path], out: Path) -> None:
        if refs:
            files = [open(p, "rb") for p in refs]
            try:
                res = self.client.images.edit(model=self.model, image=files, prompt=prompt, size="1024x1024")
            finally:
                for f in files:
                    f.close()
        else:
            res = self.client.images.generate(model=self.model, prompt=prompt, size="1024x1024")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(base64.b64decode(res.data[0].b64_json))


class MockBackend:
    """키 없이 테스트: 어떤 레퍼런스가 첨부됐는지 눈으로 확인할 수 있는 자리표시 이미지."""

    name = "mock"

    def generate(self, prompt: str, refs: list[Path], out: Path) -> None:
        from PIL import Image, ImageDraw, ImageFont

        W, H = 1024, 640
        img = Image.new("RGB", (W, H), (236, 241, 247))
        d = ImageDraw.Draw(img)
        font_path = next((f for f in [r"C:\Windows\Fonts\malgun.ttf", "/usr/share/fonts/truetype/nanum/NanumGothic.ttf"]
                          if Path(f).exists()), None)
        font = ImageFont.truetype(font_path, 24) if font_path else ImageFont.load_default()
        small = ImageFont.truetype(font_path, 18) if font_path else font
        d.rectangle([0, 0, W - 1, H - 1], outline=(120, 140, 170), width=4)
        d.text((24, 20), "MOCK IMAGE", fill=(200, 60, 60), font=font)
        y = 60
        for line in _wrap(prompt.split("SCENE:")[-1].strip(), 70)[:8]:
            d.text((24, y), line, fill=(30, 40, 60), font=small)
            y += 26
        x = 24
        for p in refs:
            th = Image.open(p).convert("RGB")
            th.thumbnail((180, 180))
            img.paste(th, (x, H - 230))
            d.text((x, H - 44), p.stem[:12], fill=(30, 40, 60), font=small)
            x += 196
        out.parent.mkdir(parents=True, exist_ok=True)
        img.save(out)


def _wrap(s: str, n: int) -> list[str]:
    return [line[i : i + n] for line in s.splitlines() if line.strip() for i in range(0, len(line), n)]


def get_backend(name: str | None = None):
    name = name or os.getenv("IMAGE_BACKEND")
    if not name:
        name = "codex" if find_codex() else ("openai" if os.getenv("OPENAI_API_KEY") else "mock")
    if name == "codex":
        exe = find_codex()
        if not exe:
            raise RuntimeError("codex 실행 파일을 찾을 수 없습니다. CODEX_PATH 환경변수로 지정하세요.")
        return CodexBackend(exe)
    if name == "openai":
        return OpenAIBackend()
    if name == "mock":
        return MockBackend()
    raise ValueError(f"알 수 없는 IMAGE_BACKEND: {name}")


# ---------------------------------------------------------------- prompts
def reference_sheet_prompt(ref: Ref, style: str | None = None) -> str:
    STYLE_ = style or STYLE
    if ref.kind == "character":
        return (f"{STYLE}\nCHARACTER REFERENCE SHEET for '{ref.name}': {ref.description}. "
                "Full-body front view and a head-and-shoulders close-up side by side, neutral pose, "
                "plain light grey background, even lighting. This sheet will be reused to keep the character consistent.")
    if ref.kind == "location":
        return (f"{STYLE}\nLOCATION REFERENCE for '{ref.name}': {ref.description}. "
                "Wide establishing shot, no people, clear view of the key architecture and colors.")
    return (f"{STYLE}\nPROP REFERENCE for '{ref.name}': {ref.description}. "
            "Centered product-style view on a plain light background, no people.")


def scene_prompt(scene: dict, refs: list[Ref], style: str | None = None) -> str:
    lines = [style or STYLE, "", "REFERENCES (attached images, in this order):"]
    lines += [f"  #{i + 1} {r.kind} '{r.name}': {r.description}" for i, r in enumerate(refs)] or ["  (none)"]
    lines += ["Keep every referenced character/place/prop visually identical to its reference image.", "",
              f"SCENE: {scene.get('image_prompt') or scene.get('caption', '')}",
              f"(Story context, Korean: {scene.get('caption', '')})"]
    return "\n".join(lines)


GRID_CELLS = 4  # 2x2


def grid_prompt(scenes: list[dict], refs: list[Ref], style: str | None = None) -> str:
    """한 번에 컷 4개(2x2)를 그리는 프롬프트. 같은 호출에서 그리므로 인물·배경이 컷마다 달라질 위험도 줄어든다."""
    lines = [style or STYLE, "",
             "Create exactly ONE image: a comic-style 2x2 grid of FOUR equal-sized panels that fill the whole canvas, "
             "separated only by thin dark borders. Reading order: panel 1 = top-left, panel 2 = top-right, "
             "panel 3 = bottom-left, panel 4 = bottom-right. Each panel is a different moment of the story, "
             "NOT one picture split in four. No text, no speech bubbles, no captions in any panel.", "",
             "REFERENCES (attached images, in this order):"]
    lines += [f"  #{i + 1} {r.kind} '{r.name}': {r.description}" for i, r in enumerate(refs)] or ["  (none)"]
    lines += ["Keep every referenced character/place/prop visually identical to its reference image in ALL panels.", ""]
    for i in range(GRID_CELLS):
        if i < len(scenes):
            sc = scenes[i]
            who = ", ".join(sc.get("characters") or []) or "no named character"
            lines.append(f"PANEL {i + 1}: {sc.get('image_prompt') or sc.get('caption', '')} (characters in this panel: {who})")
        else:
            lines.append(f"PANEL {i + 1}: leave this panel completely solid black.")
    return "\n".join(lines)


def split_grid(sheet: Path, outs: list[Path], inset: float = 0.025) -> None:
    """2x2 시트를 칸으로 잘라 저장. 칸 사이 경계선이 컷에 남지 않도록 안쪽으로 조금 잘라낸다."""
    from PIL import Image

    im = Image.open(sheet).convert("RGB")
    w, h = im.size
    for i, out in enumerate(outs):
        col, row = i % 2, i // 2
        x0, y0, x1, y1 = col * w // 2, row * h // 2, (col + 1) * w // 2, (row + 1) * h // 2
        dx, dy = round((x1 - x0) * inset), round((y1 - y0) * inset)
        out.parent.mkdir(parents=True, exist_ok=True)
        im.crop((x0 + dx, y0 + dy, x1 - dx, y1 - dy)).save(out)


# ---------------------------------------------------------------- pipeline
def ensure_reference(lib: ReferenceLibrary, ref: Ref, backend, progress: Progress | None = None,
                     force: bool = False) -> Path:
    path = lib.image_path(ref, backend.name)
    if ref.appearances and not path:
        raise ValueError(f"{ref.name}의 해당 회차 외형 레퍼런스가 없습니다. 해당 시점의 이미지를 등록하세요.")
    if path and ref.image and path == lib.root / ref.image:
        return path  # 사용자 이미지는 항상 우선, 재생성하지 않음
    if path and not force:
        return path
    if progress:
        progress(f"레퍼런스 생성: {ref.name}")
    out = lib.target_path(ref, backend=backend.name)
    backend.generate(reference_sheet_prompt(ref, lib.style), [], out)
    lib.set_image(ref, out, "generated", backend.name)
    return out


def build_references(work_id: str, up_to: int, backend=None, progress: Progress | None = None,
                     names: list[str] | None = None, force: bool = False) -> list[Ref]:
    """N화까지 등장한 인물·장소·소품의 레퍼런스를 미리 만들어 둔다."""
    licensing.require(work_id, "ai_image_generation", "AI 레퍼런스 이미지 생성")
    backend = backend or get_backend()
    lib = ReferenceLibrary(work_id)
    targets = [r for r in lib.visible(up_to) if not names or r.name in names]
    for r in targets:
        ensure_reference(lib, r, backend, progress, force)
    return targets


def stitch(panels: list[Path], out: Path, width: int = 800, gap: int = 24) -> None:
    from PIL import Image

    imgs = []
    for p in panels:
        im = Image.open(p).convert("RGB")
        imgs.append(im.resize((width, round(im.height * width / im.width)), Image.LANCZOS))
    canvas = Image.new("RGB", (width, sum(i.height for i in imgs) + gap * (len(imgs) + 1)), "white")
    y = gap
    for im in imgs:
        canvas.paste(im, (0, y))
        y += im.height + gap
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out)


def render(work_id: str, title: str, up_to: int, max_scenes: int = 4, backend=None,
           progress: Progress | None = None, force: bool = False) -> dict:
    licensing.require(work_id, "ai_image_generation", "AI 이미지 생성")
    backend = backend or get_backend()
    say = progress or (lambda m: log.info(m))
    lib = ReferenceLibrary(work_id)

    pct = getattr(progress, "pct", None) or (lambda *a, **k: None)
    pct(3, "장면 카드 만드는 중")
    say(f"{up_to}화까지 장면 카드 생성")
    rc = recap.build_recap(work_id, title, up_to, max_scenes)
    pct(10, "컷 생성 준비")
    out_dir = RENDERS_DIR / work_id / f"{up_to}_{max_scenes}_{backend.name}"
    out_dir.mkdir(parents=True, exist_ok=True)

    panels, records = [], []
    for i, scene in enumerate(rc["scenes"], 1):
        refs = lib.select(scene, up_to)
        ref_paths = [ensure_reference(lib, r, backend, say) for r in refs]
        out = out_dir / f"panel_{i:02d}.png"
        if force or not out.exists():
            pct(10 + 80 * (i - 1) / max(1, len(rc["scenes"])), f"장면 {i}/{len(rc['scenes'])} 그리는 중")
            say(f"장면 {i}/{len(rc['scenes'])} 생성 (레퍼런스: {', '.join(r.name for r in refs) or '없음'})")
            backend.generate(scene_prompt(scene, refs, lib.style), ref_paths, out)
        panels.append(out)
        records.append({**scene, "panel": out.name, "references": [r.name for r in refs]})

    pct(92, "컷 이어붙이는 중")
    say("컷 이어붙이기")
    stitch(panels, out_dir / "recap.png")
    result = {
        "work_id": work_id,
        "up_to_episode": up_to,
        "backend": backend.name,
        "dir": out_dir.relative_to(DATA_DIR).as_posix(),
        "stitched": "recap.png",
        "scenes": records,
    }
    (out_dir / "render.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result
