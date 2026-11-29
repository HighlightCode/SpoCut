"""자작 샘플 웹툰 만들기 (파이프라인 시험용 — 제3자 저작물을 쓰지 않는다).

「등대지기의 딸」 샘플 소설로 앞서 Codex 가 그린 컷 5장에 한글 말풍선·내레이션 상자를 직접 그려 넣고,
회차별 세로 스트립(컷 사이 흰 여백)으로 이어 붙인다. 정답 글자는 truth.json 에 저장 → OCR 정확도 측정에 쓴다.

  data/raw/sample-webtoon/pages/001/strip.png   1화 (컷 2개)
  data/raw/sample-webtoon/pages/002/strip.png   2화 (컷 3개)
  data/raw/sample-webtoon/{work,license,truth}.json
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
from app.settings import DATA_DIR, RAW_DIR  # noqa: E402

WORK = "sample-webtoon"
W, GAP = 800, 90
R = DATA_DIR / "renders" / "sample-novel"
FONT = r"C:\Windows\Fonts\malgun.ttf"
FONT_B = r"C:\Windows\Fonts\malgunbd.ttf"

EPISODES = {
    1: [
        (R / "2_2_codex" / "panel_01.png",
         "바람섬의 등대는 백 년 동안 한 번도 꺼진 적이 없었다.",
         ("강도현", "불이 꺼지면 바다가 길을 잃는단다."), "left"),
        (R / "2_2_codex" / "panel_02.png",
         "사흘 뒤, 섬에 낯선 배 한 척이 들어왔다.",
         ("서진우", "그 나침반, 어디서 났어요?"), "right"),
    ],
    2: [
        (R / "gif_6-8_codex" / "ep006.png",
         "등대의 불은 해월 아래 물살을 묶어 두는 봉인이었다.",
         ("서진혁", "누군가 일부러 불을 껐어."), "left"),
        (R / "gif_6-8_codex" / "ep007.png",
         "섬으로 돌아온 하윤은 쓰러진 막순 할머니를 발견했다.",
         ("막순 할머니", "렌즈를… 북쪽 안개 속으로…"), "right"),
        (R / "gif_6-8_codex" / "ep008.png",
         "하윤은 처음으로 혼자 배를 몰아 섬으로 돌아왔다.",
         ("하윤", "혼자 배를 모는 건 처음이야."), "left"),
    ],
}


def wrap(text, font, max_w):
    lines, cur = [], ""
    for ch in text:
        if font.getlength(cur + ch) > max_w:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    return lines + [cur] if cur else lines


def draw_panel(src: Path, narration: str, line: str, side: str) -> Image.Image:
    im = Image.open(src).convert("RGB")
    im = im.resize((W, round(im.height * W / im.width)), Image.LANCZOS)
    d = ImageDraw.Draw(im, "RGBA")
    # 내레이션: 컷 아래쪽 어두운 상자
    f_n = ImageFont.truetype(FONT, 26)
    nl = wrap(narration, f_n, W - 80)
    h = 24 + len(nl) * 38
    d.rectangle([0, im.height - h, W, im.height], fill=(10, 14, 28, 215))
    for i, t in enumerate(nl):
        d.text((40, im.height - h + 14 + i * 38), t, font=f_n, fill=(255, 255, 255, 255))
    # 말풍선: 컷 위쪽 빈 공간 (말꼬리는 아래로) — 화자 이름은 적지 않는다(실제 웹툰처럼)
    f_b = ImageFont.truetype(FONT_B, 30)
    bl = wrap(line, f_b, 380)
    bw = max(f_b.getlength(x) for x in bl) + 60
    bh = len(bl) * 42 + 36
    x = 40 if side == "left" else W - bw - 40
    y = 36
    d.rounded_rectangle([x, y, x + bw, y + bh], radius=34, fill=(255, 255, 255, 255), outline=(20, 20, 20, 255), width=4)
    tx = x + bw * (0.3 if side == "left" else 0.7)
    d.polygon([(tx - 16, y + bh - 3), (tx + 16, y + bh - 3), (tx + (-6 if side == "left" else 6), y + bh + 34)],
              fill=(255, 255, 255, 255), outline=(20, 20, 20, 255))
    d.line([(tx - 13, y + bh - 3), (tx + 13, y + bh - 3)], fill=(255, 255, 255, 255), width=6)
    for i, t in enumerate(bl):
        d.text((x + 30, y + 18 + i * 42), t, font=f_b, fill=(15, 15, 15, 255))
    return im


def main():
    out = RAW_DIR / WORK
    truth = {}
    for ep, panels in EPISODES.items():
        imgs = [draw_panel(src, nar, line, side) for src, nar, (_, line), side in panels]
        strip = Image.new("RGB", (W, GAP * (len(imgs) + 1) + sum(i.height for i in imgs)), "white")
        y = GAP
        for im in imgs:
            strip.paste(im, (0, y))
            y += im.height + GAP
        d = out / "pages" / f"{ep:03d}"
        d.mkdir(parents=True, exist_ok=True)
        strip.save(d / "strip.png")
        truth[str(ep)] = [{"texts": [
            {"kind": "narration", "speaker": None, "text": nar},
            {"kind": "dialogue", "speaker": spk, "text": line}]} for _, nar, (spk, line), _ in panels]
        print(f"{ep}화: 컷 {len(imgs)}개, 스트립 {strip.size}")

    (out / "truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "work.json").write_text(json.dumps({
        "title": "등대지기의 딸 (웹툰 샘플)", "kind": "웹툰",
        "source": "자작: 샘플 소설 + Codex 로 직접 생성한 컷에 말풍선을 그려 넣음 (파이프라인 시험용)",
        "characters": ["하윤 - 바람섬 등대지기의 딸", "강도현 - 하윤의 아버지", "서진우 - 섬에 찾아온 청년",
                       "서진혁 - 진우의 형", "막순 할머니 - 늙은 어부"]}, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "license.json").write_text(json.dumps({
        "source": "직접 제작한 샘플 (제3자 저작물 없음)", "license": "own work", "credit": "",
        "ai_image_generation": True, "ai_text_processing": True}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("저장:", out)


if __name__ == "__main__":
    main()
