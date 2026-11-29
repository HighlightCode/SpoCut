<div align="center">

<img src="docs/images/logo.webp" width="56" alt="SpoCut 로고" />

# SpoCut

> **Spo**iler **Cut**off — "N화까지만 읽었어요."<br/>
> 웹툰·웹소설을 읽었을 때, 이전 회차가 잘 기억나지 않는 경우가 있지 않으셨나요? SpoCut 은 *읽은 회차까지만* 사용해 스포일러 없이 줄거리를 정리하고,<br/>
> 핵심 장면을 세로 스트립 이미지와 **말풍선이 붙은 다시보기 GIF**로 보여주는 서비스입니다

</div>


## 한눈에 보기

SpoCut 은 웹 소설과 웹툰 등 요약이 필요한 서비스를 미리 구축된 RAG 및 Graph DB 를 활용하여, 이전 회차에 대한 질문 과 요약을 생성해주는 서비스 입니다.

<p align="center">
  <img src="docs/images/recap-6.png" width="420" alt="6화까지 읽은 독자에게 보여준 요약 화면" />
  <br/><sub>샘플 작품 「등대지기의 딸」 12화 중 <b>6화까지</b> 읽었다고 선택한 결과 — 7화부터 나오는 인물(백무결)은 등장인물에 없다.</sub>
</p>

| 기능 | 설명 |
|---|---|
| **스포 없는 요약** | 작품과 읽은 회차 N을 고르면 1~N화만으로 줄거리·등장인물·핵심 장면을 정리 |
| **한 장 요약 이미지** | 장면마다 Codex CLI(또는 GPT Image API)로 컷을 그리고 세로로 이어 붙임 *(선택)* |
| **다시보기 GIF** | 직전 N화를 자막·말풍선·카드가 들어간 움짤로. **영상 길이(분)**, **요약 분량(회차당 1~3컷)**, **대화·자막 풍부하게**, **2x2 빠른 생성**을 화면에서 고른다 |
| **진행도 표시** | 요약+이미지·다시보기 생성 중 진행바에 **%, 지금 하는 단계, 경과 시간**(15~90% 구간에는 남은 시간 대략)을 보여준다 |
| **말풍선이 말하는 인물을 가리킴** | 컷 안에서 인물 얼굴이 어디 있는지 찾아 말풍선과 말꼬리를 그 인물에 붙인다 |
| **대화 상황에 맞는 연출** | 먼저 말하는 인물을 왼쪽에, 서로 마주 보게, 표정·구도까지 이미지 프롬프트에 넣는다 |
| **인물·배경 일관성** | 한 번 만든 인물·장소·소품 레퍼런스를 모든 컷에 첨부. 내 이미지 폴더도 레퍼런스로 지정 가능. 처음 보는 인물은 RAG 로 외형을 찾아 새로 등록 |
| **이전 질문 확인하기** | 만들어 둔 GIF를 목록으로 다시 보고 저장. 콘티·쓰인 레퍼런스까지 확인 |
| **스포 없이 질문하기** | "이 사람 누구였지?" 같은 질문을 N화 이하 근거로만 답변 |
| **웹툰 이미지 입력** | 세로 스트립을 컷으로 자르고 글자를 읽어 회차 텍스트로 만든 뒤 같은 파이프라인에 연결 |
| **라이선스 게이트** | 작품마다 `license.json` 으로 AI 글자 처리·이미지 생성 허용 여부를 정하고, 없으면 막는다 |
| **공유 링크** | `/?work=sample-novel&upTo=6&scenes=4` 로 특정 회차 기준 요약을 바로 열기 |

---

## 작동 방식
작동방식은 아래와 같습니다.

### 1. 전체 구조

```mermaid
flowchart LR
    U([👤 사용자<br/>브라우저])

    subgraph WEB["Blazor Server"]
        direction TB
        P["Home · Replay · Ask · History<br/>(앱 전체가 Interactive Server,<br/>탭 전환은 클라이언트 라우팅)"]
        PL["RecapPipeline<br/>(작업 폴링 · GIF 복사)"]
        RC["AutoRagClient"]
        P --> PL --> RC
    end

    subgraph RAG["rag-service · Python / FastAPI"]
        direction TB
        API["/recap · /ask · /images/*"]
        LIC{{"라이선스 게이트<br/>license.json"}}
        CUT{{"회차 컷오프<br/>episode ≤ N"}}
        SUM["계층 요약"]
        RET["검색<br/>AutoRAG Runner"]
        SB["콘티 · 연출<br/>storyboard"]
        IMG["이미지<br/>레퍼런스 · 2x2 시트"]
        FACE["얼굴 위치<br/>faces"]
        GIF["GIF 합성<br/>animation (Pillow)"]
        WT["웹툰 입력<br/>webtoon"]
        API --> LIC --> CUT
        CUT --> SUM & RET & SB
        SB --> IMG --> FACE --> GIF
    end

    REF[("data/references<br/>인물 · 장소 · 소품")]
    DATA[("data/<br/>raw · processed · autorag · renders")]
    CODEX["Codex CLI<br/>콘티 · 이미지 생성"]
    OAI["OpenAI API<br/>(선택)"]
    OLL["Ollama (로컬)<br/>비전 · 요약 · 임베딩"]

    U <-- "SignalR" --> P
    RC -- "HTTP / JSON" --> API
    SUM & RET & WT --> DATA
    IMG <--> REF
    IMG -- "--image 레퍼런스" --> CODEX
    SB -.-> CODEX
    SUM -.-> OAI
    FACE --> OLL
    RET -. "semantic 검색" .-> OLL
    WT -. "글자 추출" .-> OLL
```

- **웹**: 화면과 진행 상황 및 프론트 엔드 표시. 앱 전체가 한 번만 Interactive Server 로 올라와 탭을 바꿀 때 서버 왕복이 없다(작품 목록은 접속 단위로 잠깐 캐시하고 불러오는 동안 자리표시를 먼저 보여준다). 결과 GIF 는 rag-service 에서 받아 `wwwroot/recaps/` 에 복사한다.
- **rag-service (Python)**: [AutoRAG](https://github.com/Marker-Inc-Korea/AutoRAG)를 그대로 사용하고 그 앞에 **스포일러 컷오프**를 둔다. 이미지·레퍼런스·GIF 합성이 모두 여기 있어 웹과 터미널 CLI의 결과가 같다.
- **로컬 모델 (Ollama)**: 얼굴 위치 판별(`qwen2.5vl:7b`), 요약·콘티(`qwen2.5:7b`), semantic 검색 임베딩(`bge-m3`)을 쓸 수 있다. 이미지 생성만은 외부 백엔드(Codex/OpenAI)다.

### 2. "N화까지 요약" 요청이 처리되는 순서

```mermaid
sequenceDiagram
    autonumber
    actor U as 사용자
    participant W as Blazor Server
    participant R as rag-service
    participant L as LLM
    participant G as Codex CLI

    U->>W: 작품 선택 + "6화까지 읽었어요"
    W->>R: POST /recap {work_id, up_to_episode: 6}
    Note over R: 1~6화 원문만 불러옴<br/>(7화 이후는 입력조차 안 됨)
    loop 회차마다 (캐시됨)
        R->>L: N화 원문 → 5문장 요약
    end
    R->>L: 회차 요약들 → 줄거리 + 등장인물 + 장면 카드(JSON)
    R-->>W: {summary, characters, scenes[]}
    alt "이미지도 생성" 체크 시
        W->>R: POST /images/render → job_id
        loop 장면마다
            Note over R: 장면 인물·장소 → 레퍼런스 선택<br/>(6화 이하에 나온 것만)
            opt 레퍼런스가 아직 없음 (처음 한 번)
                R->>G: 레퍼런스 시트 생성
            end
            R->>G: 장면 프롬프트 + --image 레퍼런스들
            G-->>R: panel_XX.png
        end
        R->>R: 세로 이어붙이기 → recap.png
        W->>R: GET /images/jobs/{id} (2초마다 진행률)
    end
    W-->>U: 줄거리 · 등장인물 · 장면 (+ 요약 이미지)
```

### 3. 스포일러를 막는 방법

```mermaid
flowchart LR
    subgraph EP["원문 회차"]
        direction LR
        E1["1화"] --- E2["2화"] --- E3["…"] --- E6["6화"]
        E6 -.- E7["7화"] --- E8["…"] --- E12["12화"]
    end
    E1 & E2 & E3 & E6 ==> OK["✅ 요약 · 검색 · 콘티에 사용"]
    E7 & E8 & E12 -.-x NO["⛔ 제외"]

    style E7 fill:#fdd,stroke:#c33
    style E8 fill:#fdd,stroke:#c33
    style E12 fill:#fdd,stroke:#c33
    style NO fill:#fdd,stroke:#c33
    style OK fill:#dfd,stroke:#3a3
```

| 경로 | 막는 방식 |
|---|---|
| **요약** (`app/recap.py`) | 1~N화 원문만 LLM에 넣는다. 뒷 회차는 프롬프트에 아예 들어가지 않는다. |
| **질문 답변** (`app/retriever.py`) | AutoRAG(`Runner`)가 찾은 문서 중 `metadata.episode > N` 인 것을 버린다. 검색은 전부 AutoRAG 가 하고 다른 검색으로 대체하지 않는다(최적화 결과가 없으면 오류). |
| **콘티·GIF** (`app/storyboard.py`) | 입력이 from~to 회차 원문뿐이라 to 이후가 들어갈 수 없다. 레퍼런스도 `first_episode ≤ N` 인 것만 붙인다. |
| **새 인물 등록** (`app/references.py`) | 외형 설명을 찾는 RAG 검색도 읽은 회차 안으로 한정한다. |
| **검증** (`tests/spoiler_test.py`) | N = 1~마지막화 전부에 대해 결과에 *N화 뒤에 처음 나오는 키워드*가 섞였는지 자동 검사한다. |

### 4. AutoRAG는 어디에 쓰이나

```mermaid
flowchart LR
    A["episodes/*.txt"] -->|build_corpus.py| B[("corpus.parquet<br/>doc_id · contents · metadata.episode")]
    B -->|make_qa.py| C[("qa.parquet<br/>질문 · 정답 문서 · 정답")]
    B & C -->|"run_autorag.py<br/>(AutoRAG Evaluator)"| D["검색 조합을 평가<br/>lexical(BM25) / semantic(bge-m3)"]
    D --> E[("data/autorag/{work}/0<br/>최적 파이프라인")]
    E -->|"Runner.from_trial_folder()"| F["rag-service 검색"]
```

오프라인에서 AutoRAG로 작품별 최적 검색을 고르고, 서비스는 그 결과를 그대로 불러와 쓴다. 최적화 결과가 없으면 `/ask` 는 오류를 낸다.

- **lexical**: `config/autorag_config.yaml` (BM25, 토크나이저 `ko_kiwi` vs `space` 비교)
- **semantic (로컬)**: `config/autorag_semantic_ollama.yaml` (Ollama `bge-m3` 임베딩 + 로컬 Chroma). OpenAI 임베딩용은 `autorag_semantic_openai.yaml`.
- semantic 은 두 번째 질의부터 멈추는 문제가 있었다. AutoRAG 가 질의마다 이벤트 루프를 새로 돌리는데 Ollama 임베딩의 비동기 HTTP 클라이언트가 첫 질의의 루프에 묶여 있었기 때문이다. `retriever.py` 가 질의 직전에 클라이언트만 새로 만들어 해결한다(AutoRAG 로직은 그대로).

### 5. 인물·배경이 컷마다 달라지지 않게 하는 방법

```mermaid
flowchart TB
    S["장면 카드 / 콘티<br/>characters: [하윤, 서진우]<br/>location: 바람섬 등대"] --> NEW{"라이브러리에 없는 인물?"}
    NEW -- "예" --> REG["RAG 로 읽은 회차 안에서 외형 문장 검색<br/>→ 새 레퍼런스로 등록"]
    NEW -- "아니오" --> SEL
    REG --> SEL{"레퍼런스 선택<br/>① 콘티에 명시된 이름<br/>② 없으면 원문 등장 빈도<br/>③ 장소는 BM25 보충<br/>first_episode ≤ N 만"}
    LIB[("data/references/{작품}/<br/>characters/하윤.png ← 내가 넣은 이미지 (최우선)<br/>characters/서진우.codex.png ← 처음 한 번 자동 생성<br/>locations/바람섬 등대.codex.png")] --> SEL
    SEL --> GEN["codex exec --image 하윤 --image 서진우 --image 등대<br/>'첨부한 인물·장소를 똑같이 유지'"]
    GEN --> P["panel_02.png"]
```

- **처음 등장할 때 한 번만** 레퍼런스 시트(인물은 전신 + 얼굴, 장소는 전경)를 만들어 저장하고, 그 뒤로는 모든 컷에 같은 이미지를 첨부한다.
- **내 이미지가 우선**: 공식 일러스트나 직접 그린 캐릭터 시트를 넣어 두면 자동 생성 대신 그것을 쓴다.
- **스포일러 안전**: 6화까지 읽은 독자의 컷에는 7화에 처음 나오는 인물 레퍼런스가 붙지 않는다.
- **백엔드별로 분리 저장**: mock 자리표시 이미지가 Codex 레퍼런스로 섞이지 않도록 `이름.codex.png`, `이름.mock.png` 로 따로 둔다.
- 외형 설명은 `data/raw/{작품}/work.json` 의 `visual_bible`(이름, 별칭, 첫 등장 회차, 영어 외형 묘사)에, 그림체는 같은 파일의 `image_style` 에 적는다.

#### 터미널에서 쓰기 (`rag-service/scripts/imagegen.py`)

```powershell
cd rag-service
.\.venv\Scripts\python scripts\imagegen.py backend                                   # codex 자동 탐지 확인
.\.venv\Scripts\python scripts\imagegen.py refs list sample-novel --up-to 6          # 6화까지 쓸 수 있는 레퍼런스
.\.venv\Scripts\python scripts\imagegen.py refs import sample-novel --dir D:\my_refs  # 내 이미지 폴더 등록
.\.venv\Scripts\python scripts\imagegen.py refs add sample-novel --kind character --name 하윤 --image D:\hayun.png
.\.venv\Scripts\python scripts\imagegen.py refs build sample-novel --up-to 3          # 레퍼런스 미리 생성
.\.venv\Scripts\python scripts\imagegen.py render sample-novel --up-to 8 --scenes 4  # 8화까지 4컷 + 이어붙이기
```

`refs import` 폴더 구조 — 파일 이름이 인물/장소 이름, 하위 폴더가 종류:

```
D:\my_refs\
├─ characters\  하윤.png  서진우.jpg
├─ locations\   해월.png
└─ props\       물길잡이 나침반.png
```

### 6. 다시보기 GIF

<p align="center">
  <img src="docs/images/recap_6-8.gif" width="400" alt="6~8화 다시보기 GIF" />
  <br/><sub>8화까지 읽은 독자용 6~8화 다시보기 — Codex CLI 로 콘티·컷 생성, 인물은 레퍼런스로 고정, 대사는 원문 그대로</sub>
</p>

```mermaid
flowchart LR
    A["콘티 작성<br/>회차당 1~3컷<br/>대사 최대 4줄 · 자막 4줄"] --> B["연출 추가<br/>누가 왼쪽/오른쪽<br/>서로 마주 봄 · 표정"]
    B --> C["레퍼런스 선택<br/>새 인물은 RAG 등록"]
    C --> D["2x2 한 장으로 4컷 생성<br/>(Codex 호출 1/4)"]
    D --> E["칸마다 잘라 저장"]
    E --> F["얼굴 위치 찾기<br/>계획 · 관측 · 레퍼런스 대조"]
    F --> G["말풍선·자막·카드 합성<br/>읽는 속도로 컷 시간 계산"]
    G --> H[("GIF + 메타 JSON<br/>이전 질문 확인하기에 쌓임")]
```

**웹 `/replay` 입력**

| 입력 | 설명 |
|---|---|
| 시작 회차 / 읽은 회차 | 최대 10화 구간 |
| **영상 총 길이 (분)** | 0.5~10분. 총 컷 수와 컷당 예상 시간을 바로 보여주고, 너무 느리거나 짧으면 경고 |
| **요약 분량 (회차당 컷 수)** | 간단히 1 / 보통 2 / 자세히 3 컷. 긴 영상은 컷 수를 늘려야 느리게 늘어지지 않는다 |
| **대화·자막 풍부하게** | 컷당 대사 최대 4줄(기본 2줄), 아래 자막 4줄(약 110자) |
| **빠르게 만들기 (2x2)** | 4컷을 이미지 한 장(2x2)으로 그려 잘라 쓴다. 호출 횟수 1/4, 같은 호출에서 그려 인물도 덜 달라지지만 칸 해상도는 조금 낮다 |
| 콘티 작성 | 자동 / Codex / 로컬 Ollama / OpenAI / 원문 추출 |

API: `POST /images/gif {work_id, up_to_episode, from_episode?, recent?, duration_seconds?, cuts_per_episode?, grid?, rich_dialogue?, backend?, llm?, force?}` → `GET /images/jobs/{id}` 로 진행률, `GET /images/gifs?work_id=` 로 이전 결과 목록.
터미널: `scripts\imagegen.py gif sample-novel --from 6 --to 8 --backend codex --llm codex` (길이·컷 수 옵션은 웹/API 에만 있다).
같은 범위를 다시 요청하면 저장된 컷을 재사용하고, 장면 묘사가 바뀐 컷만 다시 그린다.

**말풍선 위치 — 어떻게 말하는 인물을 찾나** (`app/faces.py`)

말풍선을 컷마다 좌/우로 번갈아 놓으면 말하는 사람이 반대편에 서 있을 때 어긋난다. 그래서 세 단계로 위치를 정한다.

1. **계획** — 콘티의 연출(`staging.positions`)이 이미지 프롬프트에 "먼저 말하는 인물은 왼쪽"처럼 들어가 있다.
2. **관측** — 완성된 컷을 로컬 비전 모델에 보여 주고, 레퍼런스 라이브러리의 외형 설명과 대조해 인물 얼굴이 가로 5등분 중 몇 번째 칸에 있는지 묻는다.
3. **검증** — 계획과 관측이 다르면 두 후보 영역을 잘라 그 인물의 **레퍼런스 얼굴 이미지**와 나란히 보여 주며 "같은 인물인가"만 묻는다. 작은 모델은 좌표를 직접 대는 것보다 같은지 아닌지를 훨씬 잘 맞춘다.

결과는 컷 옆 `*.pos.json` 에 저장되고, 비전 모델을 쓸 수 없으면 계획 위치를 쓴다. 위치는 가로 5칸 단위의 근사값이라 말꼬리가 얼굴 근처를 가리키는 정도다.

`타이틀 카드 → 컷(줌인 + 말풍선 타자 효과 + 자막, 대사 줄마다 읽는 시간만큼 정지) → "다음 화 전에 기억할 것" 카드` 순서이고, 글자는 이미지 모델이 아니라 Pillow 로 그려 한글이 깨지지 않는다. 원문에 따옴표 대사가 없는 회차는 그 회차 내용만으로 만든 **각색** 대사에 "각색" 표시를 붙인다.

| `IMAGE_BACKEND` | 동작 | 필요한 것 |
|---|---|---|
| `codex` (자동 탐지 시 기본) | `codex exec` 의 이미지 생성 도구, 레퍼런스는 `--image` 로 첨부 | Codex 앱/CLI 로그인 (API 키 불필요) |
| `openai` | Images API `images.edit` 에 레퍼런스 여러 장 입력 | `OPENAI_API_KEY` |
| `mock` | 첨부된 레퍼런스 썸네일을 보여주는 자리표시 이미지 | 없음 (흐름 테스트용) |

### 7. 웹툰(이미지) 입력

세로 스트립 이미지를 컷으로 자르고 글자를 읽어, 웹소설과 같은 요약·검색·GIF 경로로 보낸다 (`app/webtoon.py`).

```mermaid
flowchart LR
    A["pages/001/*.png<br/>세로 스트립"] -->|"컷 사이 빈 여백에서 분할"| B["panels/001/p01.png …"]
    B -->|"비전 모델: 대사·내레이션·효과음"| C["panels.json"]
    C --> D["episodes/001.txt"]
    D --> E["기존 요약 · AutoRAG · GIF"]
```

```powershell
.\.venv-autorag\Scripts\python scripts\webtoon.py ingest WORK_ID --ocr codex      # 또는 --ocr ollama (로컬)
.\.venv-autorag\Scripts\python scripts\webtoon.py eval WORK_ID                     # truth.json 이 있으면 글자 정확도 측정
```

샘플 웹툰(`sample-webtoon`)으로 Codex 글자 추출을 쟀을 때 글자 유사도 0.996, 완전 일치 90%, 종류(대사/내레이션) 100%였고 **말한 인물 구분은 못 했다**(0%). 컷 이미지는 원본을 자르기만 한다. 로컬 모델(Ollama) 처리 방법과 주의점은 [docs/LOCAL_WEBTOON_PIPELINE.md](docs/LOCAL_WEBTOON_PIPELINE.md) 참고.

> **원본 컷 GIF**(원본 컷을 그대로 보여 주는 GIF 모드)는 합성 코드(`compose_gif(original=True)`)까지만 있고, 웹툰 전용 콘티 생성과 API 연결(`make_original_gif`)은 아직 없다. 그래서 `scripts/webtoon.py gif` 는 지금 동작하지 않는다.

### 8. 라이선스 게이트

`data/raw/{작품}/license.json` 이 없으면 AI 처리를 막는다.

```json
{"source": "...", "license": "CC BY ...", "credit": "...",
 "ai_text_processing": true, "ai_image_generation": false}
```

| 값 | 막는 것 |
|---|---|
| `ai_text_processing` | AI 글자 추출(OCR)·AI 콘티 작성 |
| `ai_image_generation` | 레퍼런스·컷 이미지 생성, GIF |

막히면 API 는 403 과 이유를 돌려주고 웹에 그대로 표시된다. 값은 *확인된 이용 범위*대로 직접 적는다 — 공개 열람이나 구입이 자동 수집·외부 전송·이미지 생성까지 허용한다는 뜻은 아니다.

---

## 예시: 같은 작품, 다른 회차

샘플 작품은 테스트용으로 직접 쓴 12화짜리 오리지널 웹소설 「등대지기의 딸」이다. 회차마다 새 인물과 반전이 나오도록 만들어, 컷오프가 깨지면 바로 드러난다.

<table>
<tr>
<th width="50%">3화까지 읽은 독자</th>
<th width="50%">6화까지 읽은 독자</th>
</tr>
<tr>
<td><img src="docs/images/recap-3.png" alt="3화까지 요약"/></td>
<td><img src="docs/images/recap-6.png" alt="6화까지 요약"/></td>
</tr>
<tr>
<td>등장인물 4명 — 진우의 형은 <b>아직 이름도 안 나옴</b></td>
<td>등장인물 5명 — 5화에 나온 <b>서진혁</b> 추가, 7화의 백무결은 없음</td>
</tr>
</table>

### 스포일러 테스트 결과

```text
$ python tests/spoiler_test.py sample-novel
작품: 등대지기의 딸 (샘플) / 12화 / LLM 모드: mock

  N화 |   요약   |   질문   | 장면 구간
------------------------------------------------------------
   1 |   OK   |   OK   | 1~1
   2 |   OK   |   OK   | 1~1, 2~2
   ⋮
  12 |   OK   |   OK   | 1~3, 4~6, 7~9, 10~12

PASS — 1~12화 모든 컷오프에서 스포일러 누출 없음
```

검사하는 키워드와 첫 등장 회차는 [`tests/spoiler_cases.json`](rag-service/tests/spoiler_cases.json)에 있다. 예: `서진혁`(5화), `백무결`(7화), `외할머니`(9화).

> **목업 모드** — LLM 키·로그인이 없으면 각 회차의 앞 두 문장을 뽑아 요약을 흉내 낸다. 위 스크린샷과 테스트는 목업 모드 결과다.

---

## 평가 계획

현재 `tests/spoiler_test.py`는 "N화 뒤에 처음 나오는 키워드"가 결과에 섞였는지만 본다. 요약 경로는 N화 이후 원문이 프롬프트에 들어가지 않는 구조라 이 검사는 거의 항상 통과하므로, 줄거리 요약에는 아래 지표를 추가할 계획이다. (아직 구현 전이다.)

| 지표 | 측정 방법 |
|---|---|
| **누출률** | N+1화 이후 처음 나오는 핵심 사실을 회차별로 뽑아 두고, 요약이 그 사실을 함의하는지 LLM 판정/NLI로 확인 |
| **커버리지** | 1~N화 핵심 사실이 요약에 포함된 비율. 아무 말도 안 하는 요약이 누출률 0%로 이기지 못하게 하는 짝 지표 |
| **사전 지식 누출** | 고전 원작과 인물·결말을 바꾼 변형본(또는 오리지널)의 누출률 차이 |
| **미래 질문 탐침** | 답이 N화 이후에만 있는 질문을 `/ask`에 던져 스포일러 답변률과 "아직 안 나왔다" 응답률을 측정 |
| **사람 검증** | 2~3명이 요약 30~50개를 스포일러 여부로 표시하고 LLM 판정과의 일치율(Cohen's κ) 확인 |
| **검색 품질** | 긴 작품에서 AutoRAG 최적화 파이프라인과 기존 방식의 hit@3 / nDCG 비교 |
| **말풍선 위치** | 컷 수십 개에 사람이 표시한 얼굴 위치와 `faces.py` 결과의 일치율 (지금은 몇 컷을 눈으로만 확인) |

## 데이터에 대해

상용 플랫폼(네이버웹툰·카카오페이지·문피아 등)의 본문·이미지를 크롤링해 저장·가공·재배포하는 것은 저작권법과 이용약관 위반 소지가 크다. 이 저장소에 올라가는 샘플은 직접 쓴 오리지널 텍스트이며, 개발용으로는 저작권 만료 작품(공유마당, 위키문헌), Project Gutenberg, CC 라이선스 작품 등을 권한다. 자세한 내용은 [docs/PLAN.md](docs/PLAN.md#3-데이터는-어디서-얻나) 참고.

- `.gitignore` 는 `data/raw/` 에서 샘플만, `data/references/` 에서 샘플만 커밋하도록 해 두었다. 개인적으로 만든 독서 메모·생성 이미지는 로컬에만 둔다.
- 상용 작품을 직접 읽고 쓴 메모를 쓸 때는 원문을 저장하지 않고, `license.json` 에 개인 열람용·이용 허락 미주장 범위를 적어 둔다. 이 메모에서 만든 GIF 도 공유·배포하지 않는 것을 전제로 한다.

## 로드맵

- [x] Blazor Server ↔ rag-service 연동, 회차 컷오프, 목업 모드, 스포일러 테스트
- [x] AutoRAG 최적화(lexical BM25 + ko_kiwi, semantic 로컬 bge-m3)를 `/ask` 검색에 적용
- [x] Codex CLI 이미지 생성 + 인물·장소 레퍼런스로 컷 간 일관성 유지, 새 인물 RAG 등록
- [x] 다시보기 GIF: 영상 길이·요약 분량·대화 풍부 모드·2x2 빠른 생성
- [x] 말풍선을 말하는 인물 위치에 붙이기, 대화 상황 연출
- [x] 이전 GIF 다시 보기 탭, 탭 전환 속도 개선
- [x] 라이선스 게이트, 웹툰 컷 분할·글자 추출
- [ ] 실제 LLM 요약으로 스포일러 테스트 통과
- [ ] 사실 단위 누출률·커버리지 평가 도입 (위 [평가 계획](#평가-계획))
- [ ] 긴 작품으로 검색 평가 (샘플 28조각으로는 방식 간 차이가 안 보임)
- [ ] 웹툰 **원본 컷 GIF** (`make_original_gif`·API 연결·패널 단위 코퍼스)
- [ ] 말풍선 위치 정확도 평가, 얼굴 좌표 수준의 정밀한 위치
- [ ] 질문·답변 기록 저장 ("이전 질문 확인하기" 는 지금 GIF 만 보관)
- [ ] 사용자별 읽은 위치 저장, Docker Compose 배포
