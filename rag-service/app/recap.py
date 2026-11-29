"""계층적 요약 (map-reduce) + 장면 카드 생성.

1) 회차별 요약 (캐시: processed/{work}/episode_summaries_{mode}.json)
2) 1~N화 요약을 묶음 단위(ARC_SIZE)로 다시 요약 → 아크 요약
3) 아크 요약 → 최종 줄거리 + 등장인물 + 장면 카드(JSON)
모든 단계는 N화 이하 텍스트만 입력으로 쓰므로 스포일러가 섞이지 않는다.
"""
from __future__ import annotations

import json

from . import llm
from .llm import chat  # noqa: F401  (scripts/make_qa.py 호환)
from .store import episode_files, processed_dir, read_episode, work_meta

ARC_SIZE = 20


def episode_summary(work_id: str, episode: int) -> str:
    cache_path = processed_dir(work_id) / f"episode_summaries_{llm.mode()}.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    key = str(episode)
    if key not in cache:
        text = read_episode(work_id, episode)
        if llm.is_mock():
            cache[key] = " ".join(llm.sentences(text)[:2])
        else:
            cache[key] = llm.chat(
                "당신은 웹소설/웹툰 편집자입니다. 주어진 회차를 5문장 이내 한국어로 요약하세요. "
                "등장인물 이름, 핵심 사건, 관계 변화를 빠뜨리지 마세요. 원문에 없는 내용은 추측하지 마세요.",
                f"[{episode}화]\n{text[:12000]}",
            )
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    return cache[key]


def _arc_summaries(ep_sums: list[tuple[int, str]]) -> list[str]:
    arcs = []
    for i in range(0, len(ep_sums), ARC_SIZE):
        chunk = ep_sums[i : i + ARC_SIZE]
        joined = "\n".join(f"{ep}화: {s}" for ep, s in chunk)
        if len(chunk) == 1 or llm.is_mock():
            arcs.append(joined)
        else:
            arcs.append(
                f"{chunk[0][0]}~{chunk[-1][0]}화: "
                + llm.chat("아래 회차 요약들을 하나의 흐름으로 8문장 이내 한국어로 정리하세요.", joined)
            )
    return arcs


def _mock_final(work_id: str, ep_sums: list[tuple[int, str]], max_scenes: int) -> dict:
    # 등장인물: work.json 의 characters 중 N화 이하 원문에 실제로 등장한 사람만
    seen_text = " ".join(read_episode(work_id, ep) for ep, _ in ep_sums)
    chars = [c for c in work_meta(work_id).get("characters", []) if c.split(" ")[0] in seen_text]

    # 장면: 읽은 회차를 균등하게 max_scenes 구간으로 나눠 각 구간 첫 회차의 첫 문장
    bible = work_meta(work_id).get("visual_bible", {})
    n = len(ep_sums)
    k = min(max_scenes, n)
    bounds = [round(i * n / k) for i in range(k + 1)]
    scenes = []
    for i in range(k):
        seg = ep_sums[bounds[i] : bounds[i + 1]]
        ep_text = read_episode(work_id, seg[0][0])
        hits = lambda e: sum(ep_text.count(a) for a in e.get("aliases", []))  # noqa: E731
        in_scene = [c for c in bible.get("characters", []) if hits(c) and c.get("first_episode", 1) <= seg[0][0]]
        locs = sorted((l for l in bible.get("locations", []) if hits(l)), key=hits, reverse=True)
        caption = llm.sentences(seg[0][1])[0]
        scenes.append(
            {
                "order": i + 1,
                "from_episode": seg[0][0],
                "to_episode": seg[-1][0],
                "caption": caption,
                "characters": [c["name"] for c in in_scene],
                "location": locs[0]["name"] if locs else None,
                # mock: 영어 묘사 대신 원문 첫 문장 + 등장 인물 이름으로 프롬프트 구성
                "image_prompt": f"{caption} Characters: {', '.join(c['name'] for c in in_scene) or 'none'}.",
            }
        )
    return {
        "summary": "\n".join(f"{ep}화: {s}" for ep, s in ep_sums),
        "characters": chars,
        "scenes": scenes,
    }


def build_recap(work_id: str, title: str, up_to: int, max_scenes: int) -> dict:
    cache_path = processed_dir(work_id) / f"recap_{llm.mode()}_{up_to}_{max_scenes}.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    eps = [ep for ep, _ in episode_files(work_id) if ep <= up_to]
    ep_sums = [(ep, episode_summary(work_id, ep)) for ep in eps]

    if llm.is_mock():
        data = _mock_final(work_id, ep_sums, max_scenes)
    else:
        bible = work_meta(work_id).get("visual_bible", {})
        known_chars = [c["name"] for c in bible.get("characters", []) if c.get("first_episode", 1) <= up_to]
        known_locs = [l["name"] for l in bible.get("locations", []) if l.get("first_episode", 1) <= up_to]
        prompt = f"""작품: {title}
독자는 {up_to}화까지 읽었습니다. 아래는 1~{up_to}화의 요약입니다.

{chr(10).join(_arc_summaries(ep_sums))}

다음 JSON 형식으로만 답하세요:
{{
  "summary": "지금까지의 줄거리 (한국어, 10문장 이내)",
  "characters": ["이름 - 한 줄 소개", ...],
  "scenes": [
    {{"order": 1, "from_episode": 1, "to_episode": 3,
      "caption": "이 장면의 한 줄 한국어 설명",
      "characters": ["장면에 보이는 인물 이름"],
      "location": "장면의 장소 이름 또는 null",
      "image_prompt": "English prompt describing ONE illustrated panel: action, composition, mood. Refer to characters by name only. No text in image."}}
  ]
}}
scenes 는 시간 순서로 정확히 {max_scenes}개, 이야기의 가장 중요한 전환점을 고르세요.
characters 는 반드시 다음 이름 중에서만 고르세요: {known_chars}
location 은 다음 중 하나이거나 해당 없으면 null: {known_locs}
외형은 레퍼런스 이미지로 맞추므로 image_prompt 에 머리색·옷 같은 외형 묘사를 새로 지어내지 마세요."""
        data = json.loads(
            llm.chat("당신은 웹툰 요약 콘티 작가입니다. 반드시 유효한 JSON 만 출력합니다.", prompt, json_mode=True)
        )

    result = {
        "work_id": work_id,
        "up_to_episode": up_to,
        "mode": llm.mode(),
        "summary": data.get("summary", ""),
        "characters": data.get("characters", []),
        "scenes": data.get("scenes", [])[:max_scenes],
    }
    cache_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def answer(title: str, up_to: int, question: str, hits) -> str:
    if llm.is_mock():
        if hits.empty:
            return "(mock) 읽은 회차 안에서 관련 내용을 찾지 못했습니다."
        top = hits.iloc[0]
        return f"(mock — 가장 관련 있는 원문, {int(top.episode)}화)\n{top.contents}"
    context = "\n\n".join(f"[{r.episode}화] {r.contents}" for r in hits.itertuples())
    return llm.chat(
        f"당신은 '{title}'의 내용을 아는 도우미입니다. 독자는 {up_to}화까지 읽었습니다. "
        "아래 근거에 있는 내용만으로 한국어로 답하고, 근거에 없으면 '제공된 근거에서 확인되지 않습니다'라고 답하세요. "
        "이후 전개를 암시하거나 추측하지 마세요.",
        f"근거:\n{context}\n\n질문: {question}",
    )
