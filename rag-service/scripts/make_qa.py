"""corpus.parquet → qa.parquet (AutoRAG 평가용 QA 셋) 을 LLM 으로 자동 생성.

사용:
  python scripts/make_qa.py sample-novel --llm codex --per-chunk 1     # API 키 없이 Codex CLI 로
  python scripts/make_qa.py sample-novel --llm openai --per-chunk 2    # OpenAI 키가 있을 때

AutoRAG QA 스키마: qid, query, retrieval_gt(list[list[doc_id]]), generation_gt(list[str])

질문 품질 규칙 (BM25/임베딩 평가가 의미 있으려면 필수)
  - 질문만 읽고도 누구/무엇인지 알 수 있어야 함 ("그 사람", "이 장소" 같은 지시어 금지)
  - 해당 덩어리만으로 정답이 나와야 함
  - 독자가 실제로 할 법한 말투 ("~는 누구야?", "~는 왜 ~했어?")
※ 자동 생성 QA 는 일부를 사람이 검수하세요. 평가 품질 = 최적화 품질.
호출 횟수를 줄이려고 BATCH 개 덩어리를 한 번에 요청한다 (Codex 는 호출당 30~60초).
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
from app import llm  # noqa: E402
from app.store import load_corpus, processed_dir, work_meta  # noqa: E402

BATCH = 10


def ask_batch(rows, per_chunk: int, title: str, names: list[str], provider: str) -> list[dict]:
    chunks = "\n\n".join(f"[doc_id={r.doc_id}] (episode {r.episode})\n{r.contents}" for r in rows)
    data = json.loads(llm.chat(
        "당신은 검색 시스템 평가용 질문을 만드는 사람입니다. 반드시 유효한 JSON 만 출력합니다.",
        f"""작품: {title}
등장인물: {names}

아래 본문 조각마다 독자가 물어볼 법한 한국어 질문 {per_chunk}개와 정답을 만드세요.
- 질문만 읽고도 대상이 분명해야 합니다. "그 사람/이 장소/그것" 같은 지시어 금지, 인물·장소 이름을 쓰세요.
- 해당 조각의 내용만으로 답할 수 있어야 하고, 조각에 없는 사실을 묻지 마세요.
- 말투는 "~는 누구야?", "~는 왜 ~했어?", "~에서 무슨 일이 있었어?" 처럼 자연스럽게.
- 본문 문장을 그대로 베끼지 말고 조금 바꿔 물으세요 (검색이 단순 문자열 일치로 풀리지 않게).

{chunks}

출력: {{"qa": [{{"doc_id": "...", "query": "...", "answer": "..."}}]}}""",
        json_mode=True, provider=provider,
    ))
    return data["qa"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("work_id")
    ap.add_argument("--llm", choices=["codex", "openai", "ollama"], default="codex")
    ap.add_argument("--per-chunk", type=int, default=1)
    ap.add_argument("--max-chunks", type=int, default=0, help="0 이면 전체 덩어리")
    a = ap.parse_args()

    corpus = load_corpus(a.work_id)
    if a.max_chunks:
        corpus = corpus.sample(min(a.max_chunks, len(corpus)), random_state=42)
    meta = work_meta(a.work_id)
    names = [c.split(" - ")[0] for c in meta.get("characters", [])]
    valid = set(corpus["doc_id"])

    rows = list(corpus.itertuples())
    out = []
    for i in range(0, len(rows), BATCH):
        part = rows[i : i + BATCH]
        print(f"[{i // BATCH + 1}/{-(-len(rows) // BATCH)}] {len(part)}개 덩어리 → 질문 생성 ({a.llm})", flush=True)
        for qa in ask_batch(part, a.per_chunk, meta.get("title", a.work_id), names, a.llm):
            if qa.get("doc_id") in valid and qa.get("query") and qa.get("answer"):
                out.append(qa)
                print(f"   {qa['doc_id'][-9:]}  {qa['query']}", flush=True)

    df = pd.DataFrame(
        [{"qid": f"q{n:03d}", "query": q["query"].strip(), "retrieval_gt": [[q["doc_id"]]],
          "generation_gt": [q["answer"].strip()]} for n, q in enumerate(out, 1)]
    )
    path = processed_dir(a.work_id) / "qa.parquet"
    df.to_parquet(path, index=False)
    print(f"{len(df)} QA → {path}")


if __name__ == "__main__":
    main()
