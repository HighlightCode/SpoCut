"""작품별 라이선스 게이트.

data/raw/{work_id}/license.json 에 출처와 허용 범위를 적어 두고, AI 처리 전에 코드가 확인한다.

  {
    "source": "어디서 가져왔는지 (URL 또는 설명)",
    "license": "CC BY 4.0 / own work / 허락받음 ...",
    "credit": "표시해야 하는 크레딧 문구",
    "ai_image_generation": true,   // AI 로 새 컷 이미지를 그려도 되는가
    "ai_text_processing": true     // LLM/비전 모델로 글자 추출·요약·콘티를 만들어도 되는가
  }

license.json 이 없으면 "알 수 없음" 으로 보고 AI 처리를 막는다 (출처를 모르는 작품을 AI 에 넣지 않기 위해).
예) Pepper&Carrot 는 2026-10-08 부터 "AI derivation prohibited" 를 선언했으므로 둘 다 false 로 적는다.
"""
from __future__ import annotations

import json

from .settings import RAW_DIR


class LicenseBlocked(PermissionError):
    """license.json 이 없거나 요청한 AI 처리를 허용하지 않을 때."""


def load(work_id: str) -> dict:
    f = RAW_DIR / work_id / "license.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def require(work_id: str, capability: str, what: str) -> dict:
    lic = load(work_id)
    if not lic:
        raise LicenseBlocked(
            f"'{work_id}' 에 license.json 이 없습니다. 출처와 라이선스를 기록해야 {what}을(를) 할 수 있습니다 "
            f"(data/raw/{work_id}/license.json, 형식은 app/licensing.py 참고).")
    if not lic.get(capability, False):
        raise LicenseBlocked(
            f"'{work_id}' 는 license.json 에서 {capability}=false 입니다 (라이선스: {lic.get('license', '?')}). "
            f"{what}을(를) 할 수 없습니다.")
    return lic
