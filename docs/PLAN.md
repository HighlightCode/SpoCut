# 정주행 요약 (Webtoon/Web-novel Recap) — 프로젝트 계획

> 목표: 사용자가 **"N화까지 읽었다"** 고 알려주면, **N화 이하 내용만으로**(스포일러 없이) 줄거리를 정리하고,
> 핵심 장면을 GPT Image 로 그려 **한 장의 세로 스트립 이미지**로 이어 붙여 보여준다.
> 추가로 "이 사람 누구였지?" 같은 질문에 스포 없이 답한다.

## 1. 아키텍처

```
[Browser] ⇄ SignalR ⇄ [Blazor Server (C#, .NET 9)]  ── HTTP/JSON ──▶  [rag-service (Python, FastAPI)]
                          │  RecapPipeline                                │  /works  /recap  /ask
                          │   ├─ AutoRagClient ──────────────────────────▶│   ├─ AutoRAG Runner (최적 파이프라인)
                          │   ├─ OpenAiImageGenerator ─▶ GPT Image API     │   ├─ 스포일러 컷오프 (episode ≤ N)
                          │   └─ SkiaImageStitcher (세로 이어붙이기)        │   └─ 계층 요약 (회차→아크→전체)
                          └─ wwwroot/recaps/{work}/{N}/recap.png           └─ data/processed, data/autorag
```

| 역할 | 위치 | 기술 |
|---|---|---|
| 웹 UI / 서버 | `src/WebtoonRecap.Web` | Blazor Web App, Interactive Server |
| 도메인·외부 연동 | `src/WebtoonRecap.Core` | HttpClientFactory, SkiaSharp(MIT) |
| RAG / 요약 | `rag-service/` | AutoRAG(그대로 사용), FastAPI, OpenAI |
| 데이터 | `data/raw` → `data/processed` → `data/autorag` | parquet (AutoRAG 스키마) |

### 왜 AutoRAG 를 이렇게 쓰나
AutoRAG 는 "QA 평가셋으로 여러 RAG 모듈 조합을 돌려보고 최적 조합을 고르는" 도구다.
- **오프라인**: `make_qa.py` 로 평가셋 생성 → `run_autorag.py` 로 최적 retrieval/prompt/generator 탐색 (`config/autorag_config.yaml`).
- **온라인**: `Runner.from_trial_folder()` 로 최적 파이프라인을 그대로 로드해 검색에 사용.
- **스포일러 방지**는 AutoRAG 가 모르는 도메인 규칙이라, 검색 결과에서 `metadata.episode > N` 을 반드시 제거하는 레이어를 우리 쪽(`app/retriever.py`)에 둔다. 검색 자체는 전부 AutoRAG 가 하고(대체 검색 없음), 컷오프 뒤에도 결과가 남도록 top_k 를 넉넉히 잡는다.
- **전체 줄거리 요약**은 검색(top-k)보다 "1~N화 전부를 계층 요약(map-reduce)"하는 편이 정확하므로 `app/recap.py` 에서 별도로 처리하고, 회차 요약은 캐시한다.

## 2. 단계별 계획

| 단계 | 내용 | 완료 기준 |
|---|---|---|
| **0. 골격** ✅ | 솔루션/서비스 구조, 샘플 데이터, 엔드투엔드 호출 경로 | 웹에서 작품·회차 선택 가능 |
| **1. 데이터** | 권리 문제 없는 장편(30~100화) 1~2개 수집 → `data/raw/{work}/episodes/NNN.txt` → `build_corpus.py` | corpus.parquet 생성 |
| **2. AutoRAG 최적화** | `make_qa.py`(100문항) → 20%는 사람이 검수 → `run_autorag.py` → `autorag dashboard` 로 결과 확인 | trial 폴더 로드, /ask 품질 확인 |
| **3. 요약 품질** | 회차/아크/전체 요약 프롬프트 튜닝, 인물 시트(이름·외형·관계) 추출, **스포일러 누출 테스트셋**(N화 기준 질문에 N+1화 이후 정보가 나오면 실패) | 누출률 0%, 요약 사람 평가 |
| **4. 이미지** | 인물 시트 → 캐릭터 레퍼런스 이미지 1장 생성 → 이후 컷은 images/edits 에 레퍼런스를 넣어 외형 일관성 유지. 컷 아래 한글 캡션(SkiaSharp + Pretendard) | 6컷 스트립에서 동일 인물 식별 가능 |
| **5. 웹툰 입력** | 컷 이미지 → OCR/비전 모델로 대사+장면 설명 텍스트화 → 같은 파이프라인 재사용 | 웹툰 1편 처리 |
| **6. 제품화** | 사용자별 읽은 위치 저장(EF Core + SQLite), 긴 작업은 백그라운드 큐 + 진행률, 비용 캐시, Docker compose(web + rag-service) | 배포 가능 |

## 3. 데이터는 어디서 얻나

> ⚠ 네이버웹툰·카카오페이지·리디·문피아 등 상용 플랫폼의 본문/이미지를 **크롤링해서 저장·가공·재배포하는 것은 저작권법 및 이용약관 위반** 소지가 크다. 공개 API 도 없다. 개발·데모는 아래처럼 권리가 확실한 데이터로 하고, 상용 작품은 제휴나 작가 허락을 받은 뒤 다룬다.

### 개발·평가용으로 바로 쓸 수 있는 것
1. **저작권 만료 한국 문학** — 공유마당(gongu.copyright.or.kr) 의 만료 저작물, 위키문헌(ko.wikisource.org). 장(章) 단위 연재 장편을 골라 회차로 쓰면 웹소설 구조와 비슷하다. 작품별로 만료 여부는 직접 확인할 것.
2. **Project Gutenberg** — 영어 장편(챕터 단위). 셜록 홈즈 연작처럼 "회차 + 등장인물 반복" 구조라 스포일러 컷오프 테스트에 좋다. 한국어 품질 확인은 1번으로.
3. **직접 쓰거나 생성한 데이터** — `data/raw/sample-novel` 처럼 테스트용 오리지널 텍스트. LLM 으로 30~50화짜리 오리지널 연재물을 생성해 스트레스 테스트하는 것도 방법.
4. **AI Hub(aihub.or.kr) 요약 데이터셋** — 도서·문서 요약 계열 데이터셋이 있어 요약 품질 평가 기준(정답 요약)으로 쓸 수 있다. 데이터셋별 이용 조건(내국인·연구 목적 등) 확인 필요.

### 정답/평가 보조
5. **팬 위키 회차별 줄거리** (예: 나무위키) — 상용 작품의 "N화까지 줄거리" 정답셋 역할을 하지만 라이선스가 CC BY-NC-SA 계열이라 **비상업·출처 표시** 조건. 서비스 데이터로 쓰기보다 내부 평가용으로만.

### 웹툰(이미지) 쪽
6. **권리를 가진 웹툰** — 직접 그린 작품, 협업 작가 작품, 자유이용 허락된 작품.
7. **Manga109** — 대사·말풍선 주석이 달린 학술용 만화 데이터셋(학술 목적 라이선스). 컷 → 텍스트 변환(OCR/비전) 파이프라인 연구용.
8. **텍스트화 도구** — PaddleOCR, Naver CLOVA OCR, 또는 GPT 비전 입력으로 "컷 설명 + 대사" 추출.

### 상용화 경로
- 플랫폼/에이전시와 **제휴**(공식 데이터 제공) 또는 **작가 직접 협업**(신작 홍보용 "지난 줄거리" 기능은 작가 쪽 수요가 있음).
- 또는 사용자가 **본인이 보는 페이지**에서 처리하고 결과를 저장·공유하지 않는 개인용 확장 프로그램 형태 — 이 경우에도 약관 검토 필요.

## 4. 비용·품질 메모
- 회차 요약은 한 번만 만들고 캐시(`episode_summaries.json`) → 이후 N 이 바뀌어도 상위 단계만 재계산.
- 이미지 컷은 `(작품, N, 컷 번호)` 로 파일 캐시. GPT Image 는 `quality: medium`, `1024x1024` 로 시작.
- 컷 간 그림체 일관성: 공통 `StylePreamble` + 인물 외형 문구 반복(현재) → 레퍼런스 이미지 기반 편집(4단계).
