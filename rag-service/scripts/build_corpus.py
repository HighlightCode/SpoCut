"""data/raw/{work_id}/episodes/*.txt → data/processed/{work_id}/corpus.parquet (AutoRAG corpus 스키마)

사용:  python scripts/build_corpus.py sample-novel [--chunk 700 --overlap 100]

AutoRAG corpus 스키마: doc_id(str), contents(str), metadata(dict, last_modified_datetime 필수)
metadata.episode 를 넣어 두면 서비스에서 "N화까지" 컷오프 필터에 사용한다.
(AutoRAG 자체 parse/chunk 모듈을 쓰고 싶으면 autorag.parser / autorag.chunker 로 대체 가능)
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.store import episode_files, processed_dir  # noqa: E402


def chunk(text: str, size: int, overlap: int) -> list[str]:
    paras = [p.strip() for p in text.split("\n") if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        if cur and len(cur) + len(p) > size:
            chunks.append(cur)
            cur = cur[-overlap:] if overlap else ""
        cur = (cur + "\n" + p).strip()
    if cur:
        chunks.append(cur)
    return chunks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("work_id")
    ap.add_argument("--chunk", type=int, default=700)
    ap.add_argument("--overlap", type=int, default=100)
    ap.add_argument("--summaries", action="store_true", help="회차별 요약을 AutoRAG 코퍼스로 사용 (LLM_PROVIDER 설정 필요)")
    a = ap.parse_args()

    rows = []
    for ep, path in episode_files(a.work_id):
        if a.summaries:
            from app import licensing, llm, recap
            licensing.require(a.work_id, 'ai_text_processing', '회차 요약')
            if llm.is_mock():
                sys.exit('실제 요약에는 LLM_PROVIDER=ollama 또는 다른 실제 모델이 필요합니다.')
            content = recap.episode_summary(a.work_id, ep)
        else:
            content = path.read_text(encoding="utf-8")
        for i, c in enumerate(chunk(content, a.chunk, a.overlap)):
            rows.append(
                {
                    "doc_id": f"{a.work_id}-ep{ep:04d}-c{i:03d}",
                    "contents": c,
                    "metadata": {"episode": ep, "chunk": i, "last_modified_datetime": datetime.now()},
                }
            )
    if not rows:
        sys.exit(f"에피소드 없음: data/raw/{a.work_id}/episodes/*.txt")

    out = processed_dir(a.work_id) / "corpus.parquet"
    pd.DataFrame(rows).to_parquet(out, index=False)
    print(f"{len(rows)} chunks → {out}")


if __name__ == "__main__":
    main()
