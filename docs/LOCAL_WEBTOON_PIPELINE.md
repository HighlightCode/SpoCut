# 로컬 웹툰 분석과 다시보기

이 문서는 로컬 원본 및 그 처리에 필요한 권한이 확보된 작품에 적용한다. 이미지 생성기는 별도 백엔드이며 `codex`와 `openai`는 외부 서비스다. 로컬 OCR/요약/임베딩을 사용하더라도 이미지 생성까지 로컬이라는 의미는 아니다. `mock`은 테스트용 그림이다.

## 사전 준비

- Python 3.12 및 `.venv-autorag`, Ollama 서버가 필요하다. RTX 3070 8GB 환경에서는 모델을 순차적으로 사용하고 메모리가 부족하면 더 작은 모델을 선택한다.
- Ollama에서 `qwen2.5vl:7b` (비전), `qwen2.5:7b` (요약/콘티), `bge-m3` (한국어 포함 다국어 임베딩)를 다운로드한다. 모델 및 런타임 설치는 별도로 필요하다.
- 이 작업 공간에는 `tools/ollama/`에 실행 파일, `tools/ollama-models/`에 세 모델을 설치했다. 재부팅 후 서버를 켜려면 `rag-service` 폴더에서 `powershell -ExecutionPolicy Bypass -File scripts\start_local_ollama.ps1`을 실행한다.
- `data/raw/{work_id}/work.json`, `license.json`, `pages/001/*.jpg`부터 회차별 이미지를 준비한다. `license.json`의 처리 허용 값은 확인된 이용 범위를 반영한다. 공개 열람 또는 구입이 자동 수집, 외부 전송 및 이미지 생성까지 허용함을 뜻하지는 않는다.
- 시즌 1은 1~109화이며, 현재 본 저장소에 해당 원본은 없다. 원작이 이어지는 전체 작품은 완결되지 않았다.

## 처리 (PowerShell, rag-service 폴더)

```powershell
$env:PYTHONPATH = ''
$env:LLM_PROVIDER = 'ollama'
.\.venv-autorag\Scripts\python scripts\webtoon.py ingest WORK_ID --ocr ollama --workers 1
.\.venv-autorag\Scripts\python scripts\build_corpus.py WORK_ID --summaries
.\.venv-autorag\Scripts\python scripts\make_qa.py WORK_ID --llm ollama
.\.venv-autorag\Scripts\python scripts\run_autorag.py WORK_ID --config config\autorag_semantic_ollama.yaml
.\.venv-autorag\Scripts\python -m uvicorn app.main:app --port 8000
```

OCR은 눈에 보이는 대사와 추정 장면 설명을 구분해 저장한다. 인식 오류와 모델이 추측한 설명은 사람이 확인해야 한다. QA는 자동 생성이므로 평가 전에 검수한다. 기존 AutoRAG trial과 캐시를 재사용하면 변경 전 데이터가 남을 수 있으므로 별도 작업 ID로 실험한다.

웹의 `/replay`에서 시작 회차, 읽은 마지막 회차, 영상 길이, 로컬 Ollama를 선택한다. 현재 GIF 장면은 회차당 한 장이고 최대 10화다. 단순한 시간 비례 조절이므로 짧은 길이는 읽기 어려울 수 있다. 외부 이미지 백엔드로 전달되는 텍스트와 이미지 범위를 확인한다.

## 인물 외형 버전

`data/references/{work_id}/references.json`의 각 인물에 `appearances`를 추가한다. `image`는 해당 레퍼런스 폴더에 있는 이미지의 상대 경로이며, 이미지와 회차별 외형은 직접 확인해 등록해야 한다.

```json
{
  "kind": "character", "name": "인물", "aliases": ["인물"],
  "description": "", "first_episode": 1, "image": null, "source": null,
  "generated": {},
  "appearances": [
    {"from_episode": 1, "to_episode": 9, "image": "characters/person_early.png", "description": "early appearance"},
    {"from_episode": 10, "image": "characters/person_later.png", "description": "later appearance"}
  ]
}
```

장면 시작 회차에서 유효한 버전 중 가장 최근 버전을 사용한다. 없는 버전이나 파일은 오류로 처리한다. 임베딩은 텍스트 검색에 사용하며 얼굴 임베딩, 자동 인물 식별, 얼굴 동일성 보장은 구현되어 있지 않다. 생성 모델은 레퍼런스 이미지를 사용하더라도 얼굴을 완벽히 보존한다고 보장할 수 없다.
