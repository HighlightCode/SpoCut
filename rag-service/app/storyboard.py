"""회차 구간(예: 6~8화) 다시보기용 스토리보드.

회차마다 1비트(beat):
  {episode, narration, dialogues: [{speaker, line}], characters, location, image_prompt}
마지막에 다음 화 전에 기억할 것(open_threads).

- 입력은 from~to 회차 원문뿐이므로 to 이후 스포일러가 들어갈 수 없다.
- 대사는 지어내지 않는다: mock 은 원문 따옴표 대사를 그대로, LLM 모드도 원문 대사만 고르도록 지시.
- 말한 사람은 문장 구조로 판별: '할머니는 … "…"라고' (앞쪽 주어), '"…" 진혁의 말에' (뒤쪽 화자 표지).
"""
from __future__ import annotations

import json
import re

from . import llm
from .store import processed_dir, read_episode, work_meta

QUOTE_RE = re.compile(r"[\"“]([^\"”]+)[\"”]")
SUBJECT_TAIL = ("은", "는", "이", "가")
SPEAKER_AFTER = ("의 말에", "의 말", "가 말", "이 말", "는 말", "은 말")


def _bible(work_id: str) -> dict:
    return work_meta(work_id).get("visual_bible", {})


def _speaker(sentence: str, q_start: int, q_end: int, chars: list[dict]) -> str | None:
    before, after = sentence[:q_start], sentence[q_end:]
    best = None  # (거리, 이름)
    for c in chars:
        for a in c.get("aliases", []):
            for m in re.finditer(re.escape(a), before):  # 앞쪽: 주어(은/는/이/가)
                tail = before[m.end() : m.end() + 1]
                if tail in SUBJECT_TAIL:
                    d = len(before) - m.end()
                    best = min(best or (d, c["name"]), (d, c["name"]))
            m = re.search(re.escape(a), after)  # 뒤쪽: '진혁의 말에'
            if m and m.start() < 12 and any(after[m.end():].startswith(t) for t in SPEAKER_AFTER):
                best = min(best or (m.start(), c["name"]), (m.start(), c["name"]))
    return best[1] if best else None


def _mock_beats(work_id: str, ep: int, cuts: int = 1, rich: bool = False) -> list[dict]:
    """회차 문장을 cuts 개 구간으로 나눠 구간마다 한 컷."""
    sents = llm.sentences(read_episode(work_id, ep))
    cuts = max(1, min(cuts, len(sents)))
    bounds = [round(i * len(sents) / cuts) for i in range(cuts + 1)]
    out = []
    for k in range(cuts):
        b = _mock_beat(work_id, ep, sents[bounds[k]:bounds[k + 1]], limits(rich)["lines"])
        b["cut"] = k + 1
        out.append(b)
    return out


def _mock_beat(work_id: str, ep: int, sents: list[str] | None = None, max_lines: int = 2) -> dict:
    bible = _bible(work_id)
    chars = [c for c in bible.get("characters", []) if c.get("first_episode", 1) <= ep]
    sents = sents or llm.sentences(read_episode(work_id, ep))
    text = " ".join(sents)

    dialogues = []
    for s in sents:
        for m in QUOTE_RE.finditer(s):
            dialogues.append({"speaker": _speaker(s, m.start(), m.end(), chars) or "?", "line": m.group(1).strip()})

    hits = lambda e: sum(text.count(a) for a in e.get("aliases", []))  # noqa: E731

    def acts(c: dict) -> int:  # 주어(은/는/이/가/과/와)로 나온 횟수 = 그 장면에 실제로 있는 인물
        return sum(len(re.findall(re.escape(a) + r"(?:은|는|이|가|과|와)\s", text)) for a in c.get("aliases", []))

    in_scene = sorted((c for c in chars if acts(c)), key=lambda c: (-acts(c), text.find(c["aliases"][0])))[:2]
    for d in dialogues:  # 말하는 사람은 반드시 컷에 포함
        if d["speaker"] != "?" and d["speaker"] not in [c["name"] for c in in_scene]:
            in_scene = [c for c in chars if c["name"] == d["speaker"]] + in_scene[:2]
    locs = sorted((l for l in bible.get("locations", []) if hits(l) and l.get("first_episode", 1) <= ep),
                  key=hits, reverse=True)
    narration = sents[0]
    return {
        "episode": ep,
        "narration": narration,
        "dialogues": dialogues[:max_lines],
        "characters": [c["name"] for c in in_scene],
        "location": locs[0]["name"] if locs else None,
        "image_prompt": (f"{narration} 등장인물: {', '.join(c['name'] for c in in_scene)}. "
                         "Leave clear empty space in the upper third of the frame for a speech bubble."),
        "source": "원문 추출",
    }


def _llm_beats(work_id: str, ep: int, provider: str, cuts: int = 1, rich: bool = False) -> list[dict]:
    lim = limits(rich)
    from . import retriever
    bible = _bible(work_id)
    chars = [c["name"] for c in bible.get("characters", []) if c.get("first_episode", 1) <= ep]
    locs = [l["name"] for l in bible.get("locations", []) if l.get("first_episode", 1) <= ep]
    evidence = ''
    if provider == 'ollama':
        hits = retriever.retrieve(work_id, ep, f"{ep}화 핵심 사건 등장인물 장면", k=4, from_episode=ep)
        evidence = '\n'.join(hits['contents'].tolist())
        if not evidence:
            raise RuntimeError(f'{ep}화에 해당하는 AutoRAG 검색 근거가 없습니다. 평가셋과 검색 범위를 확인하세요.')
    data = json.loads(llm.chat(
        "당신은 웹툰 다시보기 영상의 콘티 작가입니다. 반드시 유효한 JSON 만 출력합니다.",
        f"""[{ep}화 원문]
{read_episode(work_id, ep)[:8000]}

[AutoRAG 검색 근거 — {ep}화]
{evidence}

이 회차의 핵심 장면 {cuts}개를 사건 순서대로 영상 컷으로 만듭니다(서로 다른 장면). JSON: {{"beats": [ 아래 형식 {cuts}개 ]}}
형식:
{{"narration": "화면 아래 자막, 한국어 {"2~3문장, 공백 포함 %d자 안팎" % lim["narration"] if rich else "1~2문장"}",
  "dialogues": [{{"speaker": "인물 이름", "line": "대사", "adapted": false}}],
  "characters": ["컷에 보이는 인물"], "location": "장소 또는 null",
  "staging": {{"shot": "two_shot | over_shoulder | close_up | wide", "positions": {{"인물 이름": "left | center | right (화면에서 보이는 위치)"}}, "mood": "English, facial expressions/gestures that fit the conversation"}},
  "image_prompt": "English. ONE panel: action, composition, mood. Leave empty space in the upper third for a speech bubble. No text."}}
dialogues 는 이 컷에서 인물들이 주고받는 대화를 시간 순서대로 최대 {lim["lines"]}줄{" (가능하면 3~4줄, 서로 말을 주고받게)" if rich else ""}.
원문에 따옴표 대사가 있으면 그대로 쓰고 adapted=false, 없으면 이 회차 내용과 감정만으로 {lim["line"]}자 이내로 각색해 adapted=true.
이 회차에 없는 사실이나 이후 전개를 지어내거나 암시하지 마세요.
staging: 대화하는 인물이 서로 마주 보게 배치하고, 먼저 말하는 인물을 왼쪽에 두세요. positions 는 컷에 나오는 인물마다 하나씩.
speaker/characters 는 가능하면 다음 중에서 고르고: {chars}
목록에 없는 새 인물이 장면에 꼭 필요하면 본문에 나온 이름 그대로 적으세요(새로 지어내지 마세요).
location 은 다음 중 하나 또는 null: {locs}""",
        json_mode=True, provider=provider,
    ))
    items = data.get("beats") or [data]
    out = []
    for k, b in enumerate(items[:cuts], 1):
        b["episode"], b["cut"], b["source"] = ep, k, "LLM"
        out.append(b)
    return out


def _open_threads(work_id: str, from_ep: int, to_ep: int, provider: str) -> list[str]:
    if provider == "mock":
        # mock: 마지막 회차의 마지막 문장들을 그대로 '기억할 것'으로
        return llm.sentences(read_episode(work_id, to_ep))[-2:]
    text = "\n".join(f"[{e}화] {read_episode(work_id, e)[:4000]}" for e in range(from_ep, to_ep + 1))
    data = json.loads(llm.chat(
        "반드시 유효한 JSON 만 출력합니다.",
        f"{text}\n\n독자는 {to_ep}화까지 읽었습니다. 다음 화를 읽기 전에 기억해야 할 미해결 떡밥을 "
        '3~4개, 위 본문에 있는 사실만으로 짧게: {"threads": ["..."]}',
        json_mode=True, provider=provider,
    ))
    return data.get("threads", [])[:4]


# ---------------------------------------------------------------- 연출 (대화 상황에 맞는 배치·구도)
SLOT_ORDER = {1: ["center"], 2: ["left", "right"], 3: ["left", "right", "center"], 4: ["left", "right", "center", "center"]}
SHOTS = {
    "two_shot": "medium two-shot, both speakers' faces large and clearly visible, facing each other",
    "over_shoulder": "over-the-shoulder shot: the listener's shoulder in the foreground, the speaker's face clearly visible",
    "close_up": "medium close-up on the speaking character's face and upper body",
    "wide": "wide shot with all characters spread from left to right, every face visible",
}


def _speaker_order(beat: dict) -> list[str]:
    order: list[str] = []
    for d in beat.get("dialogues") or []:
        sp = d.get("speaker")
        if sp and sp != "?" and sp not in order:
            order.append(sp)
    for c in beat.get("characters") or []:
        if c not in order:
            order.append(c)
    return order[:4]


def derive_positions(beat: dict) -> dict[str, str]:
    """먼저 말하는 사람부터 왼쪽→오른쪽→가운데 순으로 배치 (읽는 순서와 말풍선 순서가 같아지게)."""
    order = _speaker_order(beat)
    return dict(zip(order, SLOT_ORDER.get(len(order), ["center"] * len(order))))


def _staging_text(beat: dict) -> str:
    st = beat["staging"]
    pos = st["positions"]
    speaking = [d["speaker"] for d in beat.get("dialogues") or [] if d.get("speaker") in pos]
    where = ", ".join(f"{n} on the {sl.upper()}" + (" (speaking)" if n in speaking[:1] else "") for n, sl in pos.items())
    shot = SHOTS.get(st.get("shot"), SHOTS["two_shot" if len(pos) == 2 else ("close_up" if len(pos) == 1 else "wide")])
    return (f"DIALOGUE STAGING: {shot}. Placement as seen by the viewer: {where}. "
            "Characters in conversation face each other or turn toward whoever speaks; the speaker's mouth is slightly open. "
            + (f"Expressions and gestures: {st['mood']}. " if st.get("mood") else "Give each a clear, readable expression. ")
            + "Keep the upper third of the frame free of important details for speech bubbles.")


def apply_staging(sb: dict) -> bool:
    """콘티의 각 컷에 연출을 채우고 image_prompt 에 반영한다 (여러 번 불러도 같은 결과). 바뀌었으면 True."""
    changed = False
    for b in sb["beats"]:
        base = b.setdefault("image_prompt_base", b["image_prompt"])
        st = b.get("staging") or {}
        pos = {n: v for n, v in (st.get("positions") or {}).items() if v in ("left", "center", "right")}
        names = _speaker_order(b)
        if not pos or not set(pos) & set(names):  # LLM 이 안 줬거나 인물과 안 맞으면 직접 배치
            pos = derive_positions(b)
        b["staging"] = {"shot": st.get("shot"), "positions": pos, "mood": st.get("mood", "")}
        new = f"{base} {_staging_text(b)}"
        if new != b.get("image_prompt"):
            b["image_prompt"], changed = new, True
    return changed


# ---------------------------------------------------------------- 다듬기 (읽기 분량 + 대사 보장)
NARRATION_MAX = 60      # 한 컷 자막: 공백 포함 글자 수 상한 (초당 8자 기준 약 7~8초)
LINE_MAX = 25           # 각색 대사 상한 (원문 대사는 길어도 그대로 둔다)
THREAD_MAX, THREADS = 40, 3
# 풍부한 모드: 아래 자막은 4줄(약 110자), 대사는 컷당 최대 4줄
RICH = {"narration": 110, "line": 38, "lines": 4}
NORMAL = {"narration": NARRATION_MAX, "line": LINE_MAX, "lines": 2}


def limits(rich: bool) -> dict:
    return RICH if rich else NORMAL


def _trim(text: str, n: int) -> str:
    """문장 경계 우선으로 n 자 이내로 자른다."""
    text = text.strip()
    if len(text) <= n:
        return text
    acc = ""
    for sent in llm.sentences(text):
        if len(acc) + len(sent) + (1 if acc else 0) > n:
            break
        acc = f"{acc} {sent}".strip()
    return acc or text[: n - 1].rstrip() + "…"


def _mock_lines(work_id: str, beat: dict, n: int, line_max: int) -> list[dict]:
    """원문 대사가 없는 회차: 장면 인물이 나오는 문장들을 짧게 줄여 인물별로 번갈아 '각색' 대사로."""
    chars = beat.get("characters") or []
    if not chars or n <= 0:
        return []
    bible = {c["name"]: c for c in _bible(work_id).get("characters", [])}
    text = read_episode(work_id, beat["episode"])
    out, used = [], set()
    for sent in llm.sentences(text):
        for name in chars:
            aliases = bible.get(name, {}).get("aliases", [name])
            if sent not in used and any(a in sent for a in aliases):
                used.add(sent)
                out.append({"speaker": name, "line": _trim(sent, line_max), "adapted": True})
                break
        if len(out) >= n:
            break
    return out


def _mock_line(work_id: str, beat: dict) -> dict | None:
    """원문 대사가 없는 회차: 장면 인물이 주어인 문장을 짧게 줄여 '각색' 대사로."""
    chars = beat.get("characters") or []
    if not chars:
        return None
    bible = {c["name"]: c for c in _bible(work_id).get("characters", [])}
    text = read_episode(work_id, beat["episode"])
    for name in chars:
        aliases = bible.get(name, {}).get("aliases", [name])
        for sent in llm.sentences(text):
            if any(a in sent for a in aliases):
                return {"speaker": name, "line": _trim(sent, LINE_MAX), "adapted": True}
    return None


def polish(work_id: str, sb: dict, provider: str) -> dict:
    """한 컷의 글자량을 읽을 수 있는 분량으로 줄이고, 모든 컷에 인물 대사가 1개 이상 있게 한다.
    장면 구성(characters/location/image_prompt)은 건드리지 않으므로 이미 만든 컷 이미지를 그대로 쓸 수 있다."""
    lim = limits(bool(sb.get("rich")))
    for b in sb["beats"]:
        for d in b.get("dialogues") or []:
            d.setdefault("adapted", False)

    needs = [b for b in sb["beats"] if not b.get("dialogues") or len(b["narration"]) > lim["narration"]]
    long_threads = len(sb.get("open_threads", [])) > THREADS or any(len(t) > THREAD_MAX for t in sb.get("open_threads", []))

    if provider != "mock" and (needs or long_threads):
        items = "\n\n".join(
            f"[{b['episode']}화 {b.get('cut', 1)}컷] 장면 인물: {b.get('characters')}\n현재 자막: {b['narration']}\n"
            f"현재 대사: {json.dumps(b.get('dialogues') or [], ensure_ascii=False)}\n"
            f"원문:\n{read_episode(work_id, b['episode'])[:3000]}"
            for b in sb["beats"])
        data = json.loads(llm.chat(
            "당신은 웹툰 다시보기 영상 편집자입니다. 반드시 유효한 JSON 만 출력합니다.",
            f"""{items}

현재 '기억할 것': {json.dumps(sb.get('open_threads', []), ensure_ascii=False)}

규칙
- narration: 한국어, 공백 포함 {lim["narration"]}자 이내, 뜻은 유지
- dialogues: 원문 따옴표 대사가 이미 있으면 그대로 두고 adapted=false.
  대사가 없는 회차는 '장면 인물'끼리 주고받는 대사 {min(lim['lines'], 3)}줄을 각 {lim['line']}자 이내로 만들고 adapted=true.
  각색 대사는 그 회차 원문에 나온 사실·감정만 말하고, 이후 전개를 암시하거나 새 사실을 지어내지 않는다.
- open_threads: 최대 {THREADS}개, 각 {THREAD_MAX}자 이내, 원문 사실만
출력(입력과 같은 episode/cut 조합마다 하나씩): {{"beats": [{{"episode": 6, "cut": 1, "narration": "...", "dialogues": [{{"speaker": "...", "line": "...", "adapted": false}}]}}],
       "open_threads": ["..."]}}""",
            json_mode=True, provider=provider,
        ))
        by_ep = {(int(x["episode"]), int(x.get("cut", 1))): x for x in data.get("beats", [])}
        for b in sb["beats"]:
            x = by_ep.get((b["episode"], b.get("cut", 1)))
            if not x:
                continue
            if x.get("narration"):
                b["narration"] = x["narration"]
            if not b.get("dialogues") and x.get("dialogues"):
                allowed = b.get("characters") or []
                b["dialogues"] = [{"speaker": d["speaker"] if d.get("speaker") in allowed else (allowed or ["?"])[0],
                                   "line": d["line"], "adapted": True} for d in x["dialogues"][:lim["lines"]]]
        if data.get("open_threads"):
            sb["open_threads"] = data["open_threads"]

    # 최종 안전장치 (LLM 이 규칙을 어겼거나 mock 일 때)
    for b in sb["beats"]:
        b["narration"] = _trim(b["narration"], lim["narration"])
        if not b.get("dialogues"):
            b["dialogues"] = _mock_lines(work_id, b, lim["lines"] if sb.get("rich") else 1, lim["line"])
        for d in b["dialogues"]:
            if d.get("adapted"):
                d["line"] = _trim(d["line"], lim["line"] + 5)
    sb["open_threads"] = [_trim(t, THREAD_MAX + 5) for t in sb.get("open_threads", [])[:THREADS]]
    sb["polished"] = 2
    return sb


def build_storyboard(work_id: str, title: str, from_ep: int, to_ep: int, provider: str | None = None,
                     cuts: int = 1, rich: bool = False) -> dict:
    """provider: openai | codex | mock (미지정 시 서버 기본 LLM). 공급자별로 따로 캐시.
    cuts: 회차당 컷 수(요약 분량) — 1 이면 예전 캐시와 같은 이름을 쓴다.
    rich: 대화·자막을 풍부하게 (대사 최대 4줄, 자막 약 110자) — 별도 캐시."""
    provider = provider or llm.mode()
    cache = processed_dir(work_id) / f"storyboard_{provider}_{from_ep}_{to_ep}{f'_c{cuts}' if cuts > 1 else ''}{'_rich' if rich else ''}.json"
    if cache.exists():
        sb = json.loads(cache.read_text(encoding="utf-8"))
    else:
        beats = [b for ep in range(from_ep, to_ep + 1)
                 for b in (_mock_beats(work_id, ep, cuts, rich) if provider == "mock" else _llm_beats(work_id, ep, provider, cuts, rich))]
        sb = {"work_id": work_id, "title": title, "from_episode": from_ep, "to_episode": to_ep,
              "mode": provider, "cuts_per_episode": cuts, "rich": rich, "beats": beats, "open_threads": _open_threads(work_id, from_ep, to_ep, provider)}
    if sb.get("polished") != 2:  # 예전 캐시도 한 번 다듬어서 저장
        sb = polish(work_id, sb, provider)
        apply_staging(sb)
        cache.write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    elif apply_staging(sb):  # 연출 기능이 생기기 전의 캐시도 한 번 채워 둔다
        cache.write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    return sb
