"""검색 품질 비교: 예전 방식(공백+2글자 BM25 직접 호출) vs 현재(AutoRAG 최적 파이프라인).

실제 사용 상황과 같게 평가한다: QA 의 정답 덩어리가 있는 회차 N 까지 읽었다고 가정하고(= 스포일러 컷오프 적용),
상위 k 개 안에 정답 덩어리가 들어오는지(hit@k)와 순위(MRR)를 본다.

사용:  python tests/retrieval_eval.py sample-novel [--k 3]
※ 예전 방식은 비교 기준(baseline)으로만 여기에 남겨 두었다. 서비스 코드(app/retriever.py)에는 없다.
"""
import argparse
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from app import retriever  # noqa: E402
from app.settings import PROCESSED_DIR  # noqa: E402
from app.store import load_corpus  # noqa: E402


def _tok_old(s: str) -> list[str]:
    words = s.split()
    return words + [w[i : i + 2] for w in words for i in range(max(len(w) - 1, 0))]


def baseline(allowed: pd.DataFrame, query: str, k: int) -> list[str]:
    from rank_bm25 import BM25Okapi

    bm = BM25Okapi([_tok_old(c) for c in allowed["contents"]])
    scores = bm.get_scores(_tok_old(query))
    return allowed.iloc[scores.argsort()[::-1][:k]]["doc_id"].tolist()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("work_id", nargs="?", default="sample-novel")
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--show-miss", action="store_true")
    a = ap.parse_args()

    corpus = load_corpus(a.work_id)
    ep_of = dict(zip(corpus["doc_id"], corpus["episode"]))
    qa = pd.read_parquet(PROCESSED_DIR / a.work_id / "qa.parquet")

    rows = []
    for r in qa.itertuples():
        gt = r.retrieval_gt[0][0]
        n = int(ep_of[gt])                                   # 이 질문의 정답이 나온 회차까지 읽은 독자
        allowed = corpus[corpus["episode"] <= n]
        old = baseline(allowed, r.query, a.k)
        new = retriever.retrieve(a.work_id, n, r.query, k=a.k)["doc_id"].tolist()
        rows.append({"query": r.query, "gt": gt, "ep": n, "old": old, "new": new})

    def metrics(key):
        hit = sum(r["gt"] in r[key] for r in rows) / len(rows)
        rr = [1 / (r[key].index(r["gt"]) + 1) if r["gt"] in r[key] else 0 for r in rows]
        return hit, sum(rr) / len(rr)

    print(f"질문 {len(rows)}개, 정답 회차까지 읽었다고 가정(컷오프 적용), k={a.k}")
    print(f"{'방식':<28}{'hit@'+str(a.k):>8}{'MRR':>8}")
    for name, key in [("예전: 공백+2글자 BM25", "old"), ("현재: AutoRAG 최적 파이프라인", "new")]:
        h, m = metrics(key)
        print(f"{name:<28}{h:>8.2f}{m:>8.2f}")

    only_new = [r for r in rows if r["gt"] in r["new"] and r["gt"] not in r["old"]]
    only_old = [r for r in rows if r["gt"] in r["old"] and r["gt"] not in r["new"]]
    print(f"\nAutoRAG 만 맞힘 {len(only_new)}개 / 예전 방식만 맞힘 {len(only_old)}개")
    for r in only_new[:5]:
        print(f"  + {r['ep']}화 | {r['query']}")
    for r in only_old[:5]:
        print(f"  - {r['ep']}화 | {r['query']}")
    if a.show_miss:
        for r in rows:
            if r["gt"] not in r["new"]:
                print(f"  MISS {r['ep']}화 | {r['query']} | 정답 {r['gt'][-9:]} / 결과 {[x[-9:] for x in r['new']]}")


if __name__ == "__main__":
    main()
