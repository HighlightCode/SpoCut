# SpoCut 상세 문서

README 에서 옮긴 상세 내용이다.

- [평가 계획](#평가-계획)
- [데이터에 대해](#데이터에-대해)
- [라이선스 게이트](#라이선스-게이트)
- [인물·배경이 컷마다 달라지지 않게 하는 방법](#인물배경이-컷마다-달라지지-않게-하는-방법)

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

상용 플랫폼(네이버웹툰·카카오페이지·문피아 등)의 본문·이미지를 크롤링해 저장·가공·재배포하는 것은 저작권법과 이용약관 위반 소지가 크다. 이 저장소에는 데이터를 올리지 않으며(샘플 포함), 개발용으로는 저작권 만료 작품(공유마당, 위키문헌), Project Gutenberg, CC 라이선스 작품 등을 권한다. 자세한 내용은 [docs/PLAN.md](PLAN.md#3-데이터는-어디서-얻나) 참고.

- `.gitignore` 는 `data/` 전체를 제외한다. 작품 원문·독서 메모·요약 캐시·AutoRAG 결과·레퍼런스·생성 이미지는 모두 로컬에만 둔다.
- 상용 작품을 직접 읽고 쓴 메모를 쓸 때는 원문을 저장하지 않고, `license.json` 에 개인 열람용·이용 허락 미주장 범위를 적어 둔다. 이 메모에서 만든 GIF 도 공유·배포하지 않는 것을 전제로 한다.

## 라이선스 게이트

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

## 인물·배경이 컷마다 달라지지 않게 하는 방법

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

### 터미널에서 쓰기 (`rag-service/scripts/imagegen.py`)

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
