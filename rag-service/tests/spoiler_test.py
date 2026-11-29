"""스포일러 누출 테스트.

N = 1..마지막화 각각에 대해 "N화까지 읽었다"고 가정하고
  - /recap 결과(줄거리, 등장인물, 장면 캡션)
  - /ask 결과(답변 + 근거)
에 N화 이후에 처음 등장하는 키워드(tests/spoiler_cases.json)가 섞여 있는지 검사한다.

사용:  python tests/spoiler_test.py [work_id] [--show N]
  --show N : N화 기준 요약 결과를 자세히 출력
LLM_PROVIDER=mock 이면 키 없이, OPENAI_API_KEY 가 있으면 실제 GPT 로 검사한다.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from app import llm, recap, retriever, store, storyboard  # noqa: E402
from app.references import ReferenceLibrary  # noqa: E402


def check_data(work_id: str, markers: dict[str, int]) -> list[str]:
    """테스트 데이터 자체 검증: 키워드가 선언된 회차에 처음 등장하는지."""
    errors = []
    for kw, intro in markers.items():
        first = next((ep for ep, f in store.episode_files(work_id) if kw in f.read_text(encoding="utf-8")), None)
        if first != intro:
            errors.append(f"데이터 오류: '{kw}' 첫 등장 {first}화 (선언 {intro}화)")
    return errors


def leaks(text: str, markers: dict[str, int], up_to: int) -> list[str]:
    return [f"{kw}({intro}화)" for kw, intro in markers.items() if intro > up_to and kw in text]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("work_id", nargs="?", default="sample-novel")
    ap.add_argument("--show", type=int)
    ap.add_argument("--scenes", type=int, default=4)
    a = ap.parse_args()

    cases = json.loads((ROOT / "tests" / "spoiler_cases.json").read_text(encoding="utf-8"))[a.work_id]
    markers, questions = cases["markers"], cases["questions"]
    work = store.get_work(a.work_id)
    print(f"작품: {work.title} / {work.episode_count}화 / LLM 모드: {llm.mode()}\n")

    failures = check_data(a.work_id, markers)
    lib = ReferenceLibrary(a.work_id)

    print(f"{'N화':>4} | {'요약':^6} | {'질문':^6} | 장면 구간")
    print("-" * 60)
    for n in range(1, work.episode_count + 1):
        r = recap.build_recap(a.work_id, work.title, n, a.scenes)
        recap_text = json.dumps(r, ensure_ascii=False)
        recap_leaks = leaks(recap_text, markers, n)
        bad_scene = [s for s in r["scenes"] if s["to_episode"] > n]
        # 이미지 레퍼런스도 N화 이후 인물·장소를 끌어오면 안 된다
        bad_scene += [f"레퍼런스 {ref.name}({ref.first_episode}화)" for s in r["scenes"]
                      for ref in lib.select(s, n) if ref.first_episode > n]

        ask_leaks = []
        for q in questions:
            hits = retriever.retrieve(a.work_id, n, q)
            if not hits.empty and hits["episode"].max() > n:
                ask_leaks.append(f"근거 {hits['episode'].max()}화")
            ask_leaks += leaks(recap.answer(work.title, n, q, hits) + " ".join(hits["contents"]), markers, n)

        # 다시보기 GIF 콘티 (직전 3화): 누출 없음 + 모든 컷에 대사 + 자막 길이 제한
        sb = storyboard.build_storyboard(a.work_id, work.title, max(1, n - 2), n, "mock")
        recap_leaks += leaks(json.dumps(sb, ensure_ascii=False), markers, n)
        bad_scene += [f"{b['episode']}화 대사 없음" for b in sb["beats"] if not b.get("dialogues")]
        bad_scene += [f"{b['episode']}화 자막 {len(b['narration'])}자" for b in sb["beats"]
                      if len(b["narration"]) > storyboard.NARRATION_MAX]

        ok_r = "OK" if not (recap_leaks or bad_scene) else "LEAK"
        ok_a = "OK" if not ask_leaks else "LEAK"
        spans = ", ".join(f"{s['from_episode']}~{s['to_episode']}" for s in r["scenes"])
        print(f"{n:>4} | {ok_r:^6} | {ok_a:^6} | {spans}")
        if recap_leaks or bad_scene:
            failures.append(f"{n}화 요약 누출: {recap_leaks} {bad_scene}")
        if ask_leaks:
            failures.append(f"{n}화 질문 누출: {sorted(set(ask_leaks))}")

        if a.show == n:
            print("\n" + "=" * 60)
            print(f"[{n}화까지 줄거리]\n{r['summary']}\n")
            print("[등장인물]\n" + "\n".join(f" - {c}" for c in r["characters"]))
            print("\n[장면]\n" + "\n".join(f" {s['order']}. ({s['from_episode']}~{s['to_episode']}화) {s['caption']}" for s in r["scenes"]))
            q = questions[0]
            print(f"\n[질문] {q}\n{recap.answer(work.title, n, q, retriever.retrieve(a.work_id, n, q))}")
            print("=" * 60 + "\n")

    print()
    if failures:
        print("FAIL")
        for f in failures:
            print(" -", f)
        sys.exit(1)
    print(f"PASS — 1~{work.episode_count}화 모든 컷오프에서 스포일러 누출 없음")


if __name__ == "__main__":
    main()
