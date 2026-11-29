"""회차 구간 다시보기 GIF.

화면 구성 (640x800)
  [타이틀 카드]  작품명 · "6~8화 다시보기" · "8화까지 읽은 분을 위한 요약"
  [회차 컷] × N  위: 레퍼런스로 그린 컷(천천히 줌인) + 말풍선(타자 효과)
                 아래: 회차 배지 + 내레이션 자막
  [기억할 것 카드]  다음 화 전에 기억할 미해결 떡밥
글자는 모두 여기서 Pillow 로 그린다 (이미지 모델에 한글을 맡기면 깨지기 쉬움).
"""
from __future__ import annotations

import json
from datetime import datetime
import os
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import faces, imagegen, licensing, storyboard, webtoon
from .references import ReferenceLibrary
from .settings import DATA_DIR

W, H = 640, 800
PANEL_H = 540
BG = (16, 24, 44)
ACCENT = (255, 196, 61)
FONT_DIRS = [Path(r"C:\Windows\Fonts"), Path("/usr/share/fonts/truetype/nanum")]


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    names = ["malgunbd.ttf", "NanumGothicBold.ttf"] if bold else ["malgun.ttf", "NanumGothic.ttf"]
    for d in FONT_DIRS:
        for n in names:
            if (d / n).exists():
                return ImageFont.truetype(str(d / n), size)
    return ImageFont.load_default()


def _wrap(text: str, font, max_w: int) -> list[str]:
    lines, cur = [], ""
    for ch in text:
        if ch == "\n" or font.getlength(cur + ch) > max_w:
            lines.append(cur)
            cur = "" if ch in "\n " else ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def _cover(img: Image.Image, w: int, h: int, zoom: float = 1.0, focus_y: float = 0.4) -> Image.Image:
    """비율 유지하며 w×h 를 꽉 채우도록 자르고, zoom 만큼 확대 (Ken Burns)."""
    s = max(w / img.width, h / img.height) * zoom
    rw, rh = round(img.width * s), round(img.height * s)
    big = img.resize((rw, rh), Image.LANCZOS)
    x = (rw - w) // 2
    y = int((rh - h) * focus_y)
    return big.crop((x, y, x + w, y + h))


def _frame_fit(panel: Image.Image, ep: int, narration: str) -> Image.Image:
    """원본 컷 모드: 컷을 자르지 않고 통째로 보여준다 (말풍선이 잘리지 않게). 남는 곳은 흐린 배경."""
    im = Image.new("RGB", (W, H), BG)
    back = _cover(panel, W, PANEL_H).filter(ImageFilter.GaussianBlur(20))
    im.paste(Image.blend(back, Image.new("RGB", back.size, BG), 0.55), (0, 0))
    s = min(W / panel.width, PANEL_H / panel.height)
    fit = panel.resize((max(1, round(panel.width * s)), max(1, round(panel.height * s))), Image.LANCZOS)
    im.paste(fit, ((W - fit.width) // 2, (PANEL_H - fit.height) // 2))
    d = ImageDraw.Draw(im)
    d.rectangle([0, PANEL_H, W, PANEL_H + 4], fill=ACCENT)
    d.rounded_rectangle([24, PANEL_H + 26, 104, PANEL_H + 62], radius=18, fill=ACCENT)
    d.text((64, PANEL_H + 44), f"{ep}화", font=_font(20, True), fill=BG, anchor="mm")
    for i, l in enumerate(_wrap(narration, _font(22), W - 56)[:5]):
        d.text((28, PANEL_H + 82 + i * 34), l, font=_font(22), fill=(235, 238, 245))
    return im


def _bubble(d: ImageDraw.ImageDraw, speaker: str, line: str, right: bool, adapted: bool = False,
            anchor_x: float | None = None) -> None:
    """anchor_x: 말하는 인물의 얼굴 가로 위치(프레임 좌표). 있으면 말풍선을 그 위쪽에 놓고 말꼬리를 얼굴로 향하게 한다.
    없으면 예전처럼 좌/우 번갈아."""
    f_name, f_line, f_tag = _font(18, True), _font(22), _font(14)
    lines = _wrap(line, f_line, 380) or [""]
    tag = "  각색" if adapted else ""
    head_w = f_name.getlength(speaker) + (f_tag.getlength(tag) if tag else 0)
    bw = max([f_line.getlength(l) for l in lines] + [head_w]) + 40
    bh = 30 + len(lines) * 30 + 20
    y = 22
    if anchor_x is None:
        x = W - bw - 24 if right else 24
        tx, tip = x + bw * (0.7 if right else 0.3), x + bw * (0.7 if right else 0.3) + (12 if right else -12)
    else:
        x = min(max(anchor_x - bw / 2, 14), W - 14 - bw)
        tx = min(max(anchor_x, x + 30), x + bw - 30)
        tip = min(max(anchor_x, 20), W - 20)
    d.rounded_rectangle([x, y, x + bw, y + bh], radius=22, fill="white", outline=(30, 30, 30), width=3)
    d.polygon([(tx - 14, y + bh - 2), (tx + 14, y + bh - 2), (tip, y + bh + 30)], fill="white", outline=(30, 30, 30))
    d.line([(tx - 12, y + bh - 2), (tx + 12, y + bh - 2)], fill="white", width=5)
    d.text((x + 20, y + 12), speaker, font=f_name, fill=(200, 70, 50))
    if tag:  # 원문에 없는 각색 대사임을 작게 표시
        d.text((x + 20 + f_name.getlength(speaker), y + 15), tag, font=f_tag, fill=(140, 140, 150))
    for i, l in enumerate(lines):
        d.text((x + 20, y + 40 + i * 30), l, font=f_line, fill=(20, 20, 20))


def _map_x(panel: Image.Image, nx: float, zoom: float) -> float:
    """컷 이미지 기준 가로 비율(0~1) → 프레임 좌표 (_cover 의 확대·중앙 자르기와 같은 계산)."""
    s = max(W / panel.width, PANEL_H / panel.height) * zoom
    rw = panel.width * s
    return min(max(nx * rw - (rw - W) // 2, 24), W - 24)


def _frame(panel: Image.Image, zoom: float, ep: int, narration: str, bubble: tuple | None) -> Image.Image:
    im = Image.new("RGB", (W, H), BG)
    im.paste(_cover(panel, W, PANEL_H, zoom), (0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle([0, PANEL_H, W, PANEL_H + 4], fill=ACCENT)
    d.rounded_rectangle([24, PANEL_H + 26, 104, PANEL_H + 62], radius=18, fill=ACCENT)
    d.text((64, PANEL_H + 44), f"{ep}화", font=_font(20, True), fill=BG, anchor="mm")
    for i, l in enumerate(_wrap(narration, _font(22), W - 56)[:5]):
        d.text((28, PANEL_H + 82 + i * 34), l, font=_font(22), fill=(235, 238, 245))
    if bubble:
        _bubble(d, *bubble)
    return im


def _card(title: str, lines: list[str], subtitle: str = "", bullet: bool = False) -> Image.Image:
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 8], fill=ACCENT)
    y = 220 if not bullet else 150
    for l in _wrap(title, _font(40, True), W - 80):
        d.text((W // 2, y), l, font=_font(40, True), fill="white", anchor="mm")
        y += 54
    if subtitle:
        d.text((W // 2, y + 10), subtitle, font=_font(22), fill=ACCENT, anchor="mm")
        y += 60
    y += 20
    for text in lines:
        wrapped = _wrap(text, _font(22), W - 120)
        for j, l in enumerate(wrapped):
            prefix = "•  " if bullet and j == 0 else ("    " if bullet else "")
            d.text((60 if bullet else W // 2, y), prefix + l, font=_font(22), fill=(220, 226, 238),
                   anchor="la" if bullet else "mm")
            y += 34
        y += 14 if bullet else 0
    return im


# ---------------------------------------------------------------- 읽기 속도 기반 타이밍
READ_CPS = float(os.getenv("GIF_READ_CPS", "8"))     # 초당 읽는 글자 수 (공백 제외). 한국어 자막 권장치보다 여유 있게
TYPE_CPS = float(os.getenv("GIF_TYPE_CPS", "18"))    # 말풍선 타자 효과 속도
MIN_HOLD_MS = 1200


def read_ms(text: str | list[str], extra_ms: int = 500) -> int:
    """글자 수 / 읽기 속도 + 여유. 공백·문장부호는 읽는 시간에서 제외."""
    joined = " ".join(text) if isinstance(text, list) else text
    n = sum(1 for ch in joined if ch.isalnum())
    return max(MIN_HOLD_MS, round(n / READ_CPS * 1000) + extra_ms)


MAX_GRID_REFS = 6  # 2x2 한 장에 첨부하는 레퍼런스 상한


def _part(sb: dict, beat: dict) -> str:
    """타임라인 구간 이름: 회차당 1컷이면 'N화', 여러 컷이면 'N화-K'."""
    return f"{beat['episode']}화" if sb.get("cuts_per_episode", 1) == 1 else f"{beat['episode']}화-{beat.get('cut', 1)}"


def compose_gif(sb: dict, panels: list[Path], out: Path, original: bool = False,
                duration_seconds: int | None = None) -> tuple[Path, list[dict]]:
    """컷마다 '내레이션 읽을 시간 → 대사 타이핑 → 대사 읽을 시간' 순서로 머문다. 타임라인도 함께 반환.
    original=True: 원본 컷(말풍선이 이미 그려져 있음) — 컷을 통째로 보여주고 말풍선은 다시 그리지 않으며,
                   자막을 읽을 시간 + 컷 안의 대사를 읽을 시간만큼 머문다."""
    frames: list[Image.Image] = []
    durations: list[int] = []
    timeline: list[dict] = []

    def add(img: Image.Image, ms: int):
        frames.append(img)
        durations.append(ms)

    def crossfade(a: Image.Image, b: Image.Image, n: int = 5):
        for i in range(1, n + 1):
            add(Image.blend(a, b, i / (n + 1)), 50)

    f, t = sb["from_episode"], sb["to_episode"]
    sub = [f"{t}화까지 읽은 분을 위한 요약", "스포일러 없음"]
    title = _card(sb["title"], sub, f"{f}~{t}화 다시보기")
    add(title, read_ms([sb["title"], f"{f}~{t}화 다시보기", *sub]))
    timeline.append({"part": "title", "ms": durations[-1]})
    prev = title

    for i, (beat, panel_path) in enumerate(zip(sb["beats"], panels)):
        start = len(durations)
        panel = Image.open(panel_path).convert("RGB")
        ep, narr = beat["episode"], beat["narration"]
        dialogues = beat.get("dialogues") or []

        if original:
            first = _frame_fit(panel, ep, narr)
            crossfade(prev, first)
            add(first, read_ms(narr))                                         # 자막 읽기
            if dialogues:                                                      # 컷 안의 대사 읽기
                add(first, read_ms([d["line"] for d in dialogues], extra_ms=700))
            prev = first
            timeline.append({"part": _part(sb, beat), "ms": sum(durations[start:]), "narration_chars": len(narr),
                             "dialogue_chars": sum(len(d["line"]) for d in dialogues)})
            continue

        # 줌인 진행도를 이 컷 전체 시간에 맞춰 나눔
        narr_ms = read_ms(narr)
        intro_frames = 8
        type_frames = [max(4, round(len(dl["line"]) / TYPE_CPS / 0.07)) for dl in dialogues]
        total_steps = intro_frames + sum(type_frames) + len(dialogues) + 1
        step = 0

        def z():
            return 1.0 + 0.08 * min(step, total_steps) / total_steps

        first = _frame(panel, z(), ep, narr, None)
        crossfade(prev, first)
        # 1) 내레이션: 줌인하면서 읽을 시간만큼
        per = max(60, narr_ms // (intro_frames + 1))
        for _ in range(intro_frames):
            add(_frame(panel, z(), ep, narr, None), per)
            step += 1
        last = _frame(panel, z(), ep, narr, None)
        add(last, max(200, narr_ms - per * intro_frames))
        step += 1
        # 2) 대사: 타자 효과 후 대사를 읽을 시간만큼 정지
        for k, (dl, nf) in enumerate(zip(dialogues, type_frames)):
            right = (i + k) % 2 == 1
            pos = (beat.get("positions") or {}).get(dl["speaker"])
            ax = (lambda: _map_x(panel, pos["x"], z())) if pos else (lambda: None)
            bubble = lambda shown: (dl["speaker"], shown, right, bool(dl.get("adapted")), ax())  # noqa: E731
            for s in range(1, nf + 1):
                last = _frame(panel, z(), ep, narr, bubble(dl["line"][: round(len(dl["line"]) * s / nf)]))
                add(last, 70)
                step += 1
            add(last, read_ms(dl["line"], extra_ms=700))
            step += 1
        prev = last
        timeline.append({"part": _part(sb, beat), "ms": sum(durations[start:]),
                         "narration_chars": len(narr), "dialogue_chars": sum(len(d["line"]) for d in dialogues)})

    threads = sb.get("open_threads", [])
    end = _card(f"{t + 1}화 전에 기억할 것", threads, bullet=True)
    start = len(durations)
    crossfade(prev, end)
    add(end, read_ms([f"{t + 1}화 전에 기억할 것", *threads], extra_ms=1500))
    timeline.append({"part": "open_threads", "ms": sum(durations[start:])})

    if duration_seconds is not None:
        # GIF stores frame durations in centiseconds. Preserve relative timing.
        target = duration_seconds * 100
        if target < len(durations):
            raise ValueError('요청한 영상 길이가 프레임 수에 비해 너무 짧습니다.')
        original_durations = durations[:]
        old_total = sum(durations)
        raw = [d / old_total * target for d in durations]
        ticks = [max(1, int(x)) for x in raw]
        while sum(ticks) < target:
            i = max(range(len(ticks)), key=lambda j: raw[j] - ticks[j])
            ticks[i] += 1
        while sum(ticks) > target:
            i = max((j for j in range(len(ticks)) if ticks[j] > 1), key=lambda j: ticks[j] - raw[j])
            ticks[i] -= 1
        durations = [x * 10 for x in ticks]
        # Recompute part durations using original boundaries.
        cursor = 0
        for part in timeline:
            elapsed = 0
            while cursor < len(raw) and elapsed < part['ms']:
                elapsed += original_durations[cursor]
                cursor += 1
            part['_end'] = cursor
        start = 0
        for part in timeline:
            end = part.pop('_end')
            part['ms'] = sum(durations[start:end])
            start = end
        if timeline and start < len(durations):
            timeline[-1]['ms'] += sum(durations[start:])
    out.parent.mkdir(parents=True, exist_ok=True)
    pal = [fr.convert("P", palette=Image.ADAPTIVE, colors=255) for fr in frames]
    pal[0].save(out, save_all=True, append_images=pal[1:], duration=durations, loop=0, optimize=True, disposal=1)
    return out, timeline


def make_recap_gif(work_id: str, title: str, from_ep: int, to_ep: int, backend=None,
                   progress: Callable[[str], None] | None = None, force: bool = False,
                   llm_provider: str | None = None, duration_seconds: int | None = None,
                   cuts: int = 1, grid: bool = True, rich: bool = False, locate: bool = True) -> dict:
    """스토리보드 → 회차별 컷(레퍼런스 첨부) → GIF.
    grid: 4컷씩 2x2 한 장으로 생성해 잘라 쓴다 (빠름). rich: 대화·자막을 풍부하게."""
    licensing.require(work_id, "ai_image_generation", "AI 이미지 생성")
    if (llm_provider or "x") != "mock":
        licensing.require(work_id, "ai_text_processing", "AI 콘티 작성")
    backend = backend or imagegen.get_backend()
    say = progress or print
    pct = getattr(progress, "pct", None) or (lambda *a, **k: None)
    pct(2, "콘티 작성 중")
    say(f"{from_ep}~{to_ep}화 콘티 작성 ({llm_provider or 'default'})")
    sb = storyboard.build_storyboard(work_id, title, from_ep, to_ep, llm_provider, cuts, rich)
    lib = ReferenceLibrary(work_id)
    out_dir = imagegen.RENDERS_DIR / work_id / f"gif_{from_ep}-{to_ep}_{backend.name}"
    out_dir.mkdir(parents=True, exist_ok=True)

    # --- 컷별 장면·파일 경로 준비 (새 인물은 RAG 로 외형을 찾아 먼저 등록)
    items = []
    for beat in sb["beats"]:
        scene = {"from_episode": beat["episode"], "to_episode": beat["episode"], "caption": beat["narration"],
                 "characters": beat.get("characters", []), "location": beat.get("location"),
                 "image_prompt": beat["image_prompt"]}
        cut = int(beat.get("cut", 1))
        p = out_dir / (f"ep{beat['episode']:03d}.png" if cuts == 1 else f"ep{beat['episode']:03d}_c{cut}.png")
        items.append({"beat": beat, "scene": scene, "cut": cut, "path": p, "sidecar": p.with_suffix(".refs.json"),
                      "prompt_file": p.with_suffix(".prompt.txt")})

    def stale(it) -> bool:
        """이미지가 없거나, 콘티의 장면 묘사가 이미지를 만들 때와 달라졌으면 다시 만든다.
        (예전에 만든 이미지는 묘사 기록이 없으므로 그대로 재사용)"""
        if force or not it["path"].exists():
            return True
        pf = it["prompt_file"]
        return pf.exists() and pf.read_text(encoding="utf-8") != it["scene"]["image_prompt"]

    def finish(it, refs):
        it["names"] = [r.name for r in refs]
        it["sidecar"].write_text(json.dumps(it["names"], ensure_ascii=False), encoding="utf-8")
        it["prompt_file"].write_text(it["scene"]["image_prompt"], encoding="utf-8")

    pct(8, "인물·장면 준비 중")
    todo = [it for it in items if stale(it)]
    for it in todo:
        lib.register_unknown(it["scene"]["characters"], it["beat"]["episode"], to_ep, say)
        it["refs"] = lib.select(it["scene"], to_ep)

    # 진행도: 이미지 호출 수(새 레퍼런스 + 컷 시트/단건)를 단위로 8%→76% 를 나눈다
    need = {r.key for it in todo for r in it["refs"] if lib.image_path(r, backend.name) is None}
    calls = -(-len(todo) // imagegen.GRID_CELLS) if grid else len(todo)
    units, done_units = max(1, len(need) + calls), 0

    def tick(label: str) -> None:
        nonlocal done_units
        done_units += 1
        pct(8 + 68 * done_units / units, label)

    def ref_path(r):
        had = lib.image_path(r, backend.name) is not None
        if not had:
            pct(8 + 68 * done_units / units, f"레퍼런스 그리는 중: {r.name}")
        p = imagegen.ensure_reference(lib, r, backend, say)
        if not had:
            tick(f"레퍼런스 완료: {r.name}")
        return p

    if grid:  # 4컷씩 한 장(2x2)으로 그린 뒤 잘라 쓴다 → Codex 호출 횟수가 1/4
        for g in range(0, len(todo), imagegen.GRID_CELLS):
            group = todo[g:g + imagegen.GRID_CELLS]
            if len(group) == 1:
                continue  # 한 컷뿐이면 아래 단건 생성으로
            freq: dict[str, int] = {}
            for it in group:
                for r in it["refs"]:
                    freq[r.key] = freq.get(r.key, 0) + 1
            uniq = {r.key: r for it in group for r in it["refs"]}
            refs = sorted(uniq.values(), key=lambda r: (-freq[r.key], r.kind != "character"))[:MAX_GRID_REFS]
            ref_paths = [ref_path(r) for r in refs]
            label = ", ".join(f"{it['beat']['episode']}화" + (f"-{it['cut']}" if cuts > 1 else "") for it in group)
            say(f"{label} 컷 2x2 한 장으로 생성 (레퍼런스: {', '.join(r.name for r in refs) or '없음'})")
            pct(8 + 68 * done_units / units, f"컷 {label} 2x2 그리는 중")
            sheet = out_dir / f"sheet_{from_ep}-{to_ep}_{g // imagegen.GRID_CELLS + 1}.png"
            backend.generate(imagegen.grid_prompt([it["scene"] for it in group], refs, lib.style), ref_paths, sheet)
            imagegen.split_grid(sheet, [it["path"] for it in group])
            tick("컷 이미지 완료")
            keys = {r.key for r in refs}
            for it in group:
                finish(it, [r for r in it["refs"] if r.key in keys])
                it["done"] = True

    panels, used = [], []
    for it in items:
        beat, scene = it["beat"], it["scene"]
        if it in todo and not it.get("done"):
            ref_paths = [ref_path(r) for r in it["refs"]]
            pct(8 + 68 * done_units / units, f"{beat['episode']}화 {it['cut']}컷 그리는 중")
            say(f"{beat['episode']}화 {it['cut']}컷 생성 (레퍼런스: {', '.join(r.name for r in it['refs']) or '없음'})")
            backend.generate(imagegen.scene_prompt(scene, it["refs"], lib.style), ref_paths, it["path"])
            finish(it, it["refs"])
            tick("컷 이미지 완료")
        elif it not in todo:
            say(f"{beat['episode']}화 컷: 저장된 이미지 사용")
            it["names"] = (json.loads(it["sidecar"].read_text(encoding="utf-8")) if it["sidecar"].exists()
                           else [r.name for r in lib.select(scene, to_ep)])
        panels.append(it["path"])
        used.append({"episode": beat["episode"], "cut": it["cut"], "references": it["names"]})

    pct(76, "컷 완성 — 인물 위치 확인 중")
    if locate:  # 말하는 인물이 컷 안 어디 있는지 → 말풍선 위치
        for n, (it, beat) in enumerate(zip(items, sb["beats"]), 1):
            pct(76 + 16 * (n - 1) / len(items), f"인물 위치 확인 중 ({n}/{len(items)})")
            names = list(dict.fromkeys([*(beat.get("characters") or []), *(d["speaker"] for d in beat.get("dialogues") or [])]))
            try:
                beat["positions"] = faces.locate(lib, it["path"], [n for n in names if n != "?"],
                                                 (beat.get("staging") or {}).get("positions", {}), backend.name, say)
            except Exception as e:  # noqa: BLE001
                say(f"{beat['episode']}화 {it['cut']}컷 얼굴 위치 찾기 실패({e.__class__.__name__}) — 말풍선 기본 위치")

    pct(93, "GIF 합성 중")
    say("GIF 합성")
    suffix = (f'_c{cuts}' if cuts > 1 else '') + ('_rich' if rich else '') + (f'_{duration_seconds}s' if duration_seconds else '')
    gif, timeline = compose_gif(sb, panels, out_dir / f"recap_{from_ep}-{to_ep}{suffix}.gif",
                                duration_seconds=duration_seconds)
    meta = {"gif": gif.relative_to(DATA_DIR).as_posix(), "backend": backend.name, "llm": sb["mode"],
            "storyboard": sb, "panels": used,
            "timeline": timeline, "total_ms": sum(x["ms"] for x in timeline), "read_cps": READ_CPS}
    meta.update({"work_id": work_id, "title": title, "cuts_per_episode": cuts, "duration_seconds": duration_seconds,
                 "grid": grid, "rich_dialogue": rich})
    text = json.dumps(meta, ensure_ascii=False, indent=2)
    (out_dir / "gif.json").write_text(text, encoding="utf-8")                 # 최근 결과 (예전 호환)
    gif.with_suffix(".json").write_text(text, encoding="utf-8")                # GIF 마다 하나씩 → 이전 결과 목록용
    return meta


def list_gifs(work_id: str | None = None) -> list[dict]:
    """만들어 둔 다시보기 GIF 목록 (최신순). GIF 파일이 실제로 있는 것만."""
    seen: dict[str, dict] = {}
    for f in sorted(imagegen.RENDERS_DIR.glob("*/gif_*/*.json")):
        try:
            meta = json.loads(f.read_text(encoding="utf-8"))
            gif_file = DATA_DIR / meta["gif"]   # ep009.refs.json 같은 목록형 파일은 여기서 걸러진다
        except (ValueError, KeyError, TypeError):
            continue
        wid = meta.get("work_id") or f.parent.parent.name
        if not gif_file.exists() or (work_id and wid != work_id):
            continue
        if f.name == "gif.json" and meta["gif"] in seen:      # 예전 호환 파일이 개별 파일과 겹치면 개별 것을 쓴다
            continue
        sb = meta.get("storyboard", {})
        seen[meta["gif"]] = {
            "work_id": wid, "title": meta.get("title") or sb.get("title", wid),
            "created_at": datetime.fromtimestamp(gif_file.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
            "result": {**meta, "gif_url": f"/files/{meta['gif']}"},
        }
    return sorted(seen.values(), key=lambda x: x["created_at"], reverse=True)
