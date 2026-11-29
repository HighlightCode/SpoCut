"""AutoRAG 로 작품별 최적 검색 파이프라인 탐색 (AutoRAG 를 그대로 사용).

사용:  python scripts/run_autorag.py sample-novel [--config config/autorag_config.yaml] [--fresh]

선행: build_corpus.py → make_qa.py (corpus.parquet, qa.parquet)
결과: data/autorag/{work_id}/0/  ← app/retriever.py 가 Runner.from_trial_folder 로 로드
      (--fresh 를 주면 기존 data/autorag/{work_id} 를 지우고 0번부터 다시 만든다)
대시보드: autorag dashboard --trial_dir data/autorag/{work_id}/0
"""
import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
from app.settings import AUTORAG_PROJECT_DIR, PROCESSED_DIR  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("work_id")
    ap.add_argument("--config", default=str(ROOT / "config" / "autorag_config.yaml"))
    ap.add_argument("--fresh", action="store_true", help="기존 최적화 결과를 지우고 다시 시작")
    a = ap.parse_args()

    from autorag.evaluator import Evaluator

    project_dir = AUTORAG_PROJECT_DIR / a.work_id
    if a.fresh and project_dir.exists():
        shutil.rmtree(project_dir)
    project_dir.mkdir(parents=True, exist_ok=True)

    evaluator = Evaluator(
        qa_data_path=str(PROCESSED_DIR / a.work_id / "qa.parquet"),
        corpus_data_path=str(PROCESSED_DIR / a.work_id / "corpus.parquet"),
        project_dir=str(project_dir),
    )
    evaluator.start_trial(a.config)
    trials = sorted((p for p in project_dir.iterdir() if p.is_dir() and p.name.isdigit()), key=lambda p: int(p.name))
    print(f"완료 → {trials[-1] if trials else project_dir}")


if __name__ == "__main__":
    main()
