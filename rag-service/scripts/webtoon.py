"""웹툰 수집 CLI: 스트립 이미지 → 컷 분할 → 글자 추출 → 회차 텍스트 / 원본 컷 GIF.

  # 1) 수집 (컷 분할 + 글자 추출). data/raw/{work}/pages/001/*.png 가 있어야 함
  python scripts/webtoon.py ingest sample-webtoon --ocr codex      # 비전 모델로 글자 읽기 (license.json ai_text_processing=true 필요)
  python scripts/webtoon.py ingest sample-webtoon --ocr truth      # truth.json 정답을 그대로 (파이프라인 시험용)

  # 2) 글자 추출 정확도 (truth.json 이 있을 때)
  python scripts/webtoon.py eval sample-webtoon

  # 3) 원본 컷으로 다시보기 GIF (AI 이미지 생성 없음)
  python scripts/webtoon.py gif sample-webtoon --from 1 --to 2 --llm codex

이후 검색: build_corpus.py / make_qa.py / run_autorag.py 를 그대로 쓰면 컷 단위로 색인된다.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from app import webtoon  # noqa: E402
from app.settings import DATA_DIR  # noqa: E402


def cmd_ingest(a):
    res = webtoon.ingest(a.work_id, ocr=a.ocr, workers=a.workers)
    for e in res["episodes"]:
        print(f"\n== {e['episode']}화 ({len(e['panels'])}컷)")
        for p in e["panels"]:
            print(f"  컷{p['index']} {p['image']}")
            for t in p["texts"]:
                print(f"     [{t['kind']:9}] {t.get('speaker') or '-':8} {t['text']}")


def cmd_eval(a):
    r = webtoon.evaluate(a.work_id)
    print(f"항목 {r['items']}개")
    print(f"  글자 유사도(평균)   {r['char_similarity']:.3f}")
    print(f"  완전 일치           {r['exact_match']:.0%}")
    print(f"  종류(대사/내레이션) {r['kind_accuracy']:.0%}")
    if r["speaker_accuracy"] is not None:
        print(f"  화자 지정 정확도    {r['speaker_accuracy']:.0%}")
    for x in r["rows"]:
        if x["sim"] < 1.0 or (x["ocr"] and x["ocr"]["kind"] != x["truth"]["kind"]):
            print(f"  - {x['ep']}화 컷{x['panel']} 유사도 {x['sim']:.2f}\n      정답: {x['truth']['text']}\n      OCR : {x['ocr']['text'] if x['ocr'] else '(없음)'}")


def cmd_gif(a):
    from app import animation, llm

    if a.llm:
        llm.set_provider(a.llm)
    meta = animation.make_original_gif(a.work_id, a.from_ep, a.to_ep, a.llm, print)
    for b in meta["storyboard"]["beats"]:
        print(f"  {b['episode']}화 컷{b.get('panel')} | {b['narration']}")
        for d in b.get("dialogues", []):
            print(f"        {d.get('speaker') or '-'}: \"{d['line']}\"")
    print("결과:", DATA_DIR / meta["gif"], f"({meta['total_ms'] / 1000:.1f}초)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ingest")
    p.add_argument("work_id")
    p.add_argument("--ocr", choices=["codex", "ollama", "truth"], default="codex")
    p.add_argument("--workers", type=int, default=3)
    p.set_defaults(fn=cmd_ingest)
    p = sub.add_parser("eval")
    p.add_argument("work_id")
    p.set_defaults(fn=cmd_eval)
    p = sub.add_parser("gif")
    p.add_argument("work_id")
    p.add_argument("--from", dest="from_ep", type=int, required=True)
    p.add_argument("--to", dest="to_ep", type=int, required=True)
    p.add_argument("--llm", choices=["codex", "openai", "mock"])
    p.set_defaults(fn=cmd_gif)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
