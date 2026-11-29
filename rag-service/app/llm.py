"""LLM 호출 추상화.

LLM_PROVIDER=openai : OpenAI Chat API 사용 (OPENAI_API_KEY 필요)
LLM_PROVIDER=codex  : Codex CLI(`codex exec`)를 텍스트 LLM 으로 사용 — API 키 없이 ChatGPT 로그인으로 동작.
                      호출당 20~40초 걸리므로 결과는 각 호출부에서 캐시한다.
LLM_PROVIDER=mock   : 키 없이 파이프라인/스포일러 컷오프를 테스트하기 위한 추출식 목업
LLM_PROVIDER 미설정 : OPENAI_API_KEY 가 있으면 openai, 없으면 mock
"""
from __future__ import annotations

import logging
import os
import re
import base64
import json
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from .settings import CHAT_MODEL

log = logging.getLogger(__name__)

_provider = os.getenv("LLM_PROVIDER") or ("openai" if os.getenv("OPENAI_API_KEY") else "mock")
if _provider == "mock":
    log.warning("LLM_PROVIDER=mock — 실제 LLM 없이 추출식 목업 요약을 사용합니다.")

_client = None


def mode() -> str:
    return _provider


def set_provider(name: str) -> None:
    """CLI 등에서 실행 중에 LLM 공급자를 바꿀 때 사용 (openai | codex | mock)."""
    global _provider
    if name not in ("openai", "codex", "ollama", "mock"):
        raise ValueError(name)
    _provider = name


def is_mock() -> bool:
    return _provider == "mock"


def chat(system: str, user: str, json_mode: bool = False, provider: str | None = None,
         images: list | None = None) -> str:
    """provider 를 주면 이 호출만 해당 공급자로 (서버 전체 설정을 바꾸지 않고 요청별로 고를 때).
    images: 이미지 파일 경로 목록 (비전 입력). 지금은 codex 공급자만 지원한다."""
    p = provider or _provider
    if p == "mock":
        raise RuntimeError("mock 모드에서는 chat() 대신 각 호출부의 목업 경로를 사용해야 합니다.")
    if p == "ollama":
        return _ollama_chat(system, user, json_mode, images or [])
    if images and p != "codex":
        raise NotImplementedError("이미지 입력은 codex 또는 ollama 공급자에서만 지원합니다.")
    if p == "codex":
        return _codex_chat(system, user, json_mode, images or [])
    global _client
    if _client is None:
        from openai import OpenAI

        _client = OpenAI()
    res = _client.chat.completions.create(
        model=CHAT_MODEL,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format={"type": "json_object"} if json_mode else None,
        temperature=0.3,
    )
    return res.choices[0].message.content or ""


def _ollama_chat(system: str, user: str, json_mode: bool, images: list) -> str:
    model = os.getenv("OLLAMA_VISION_MODEL", "qwen2.5vl:7b") if images else os.getenv("OLLAMA_CHAT_MODEL", "qwen2.5:7b")
    message = {"role": "user", "content": user}
    if images:
        message["images"] = [base64.b64encode(Path(p).read_bytes()).decode("ascii") for p in images]
    payload = {"model": model, "stream": False, "messages": [{"role": "system", "content": system}, message],
               "options": {"temperature": 0.1}}
    if json_mode:
        payload["format"] = "json"
    url = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/") + "/api/chat"
    request = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=int(os.getenv("OLLAMA_TIMEOUT", "600"))) as response:
            result = json.load(response)
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError(f"로컬 Ollama 모델 '{model}' 호출 실패: {e}") from e
    return result["message"]["content"]


def _codex_chat(system: str, user: str, json_mode: bool, images: list) -> str:
    from .imagegen import find_codex  # 순환 import 방지

    exe = find_codex()
    if not exe:
        raise RuntimeError("LLM_PROVIDER=codex 인데 codex 실행 파일을 찾을 수 없습니다 (CODEX_PATH 지정).")
    prompt = (f"{system}\n\n{user}\n\n"
              + ("Read the attached image(s) directly. " if images else "Answer directly from the text above. ")
              + "Do not run shell commands or read files."
              + ("\nRespond with ONLY one valid JSON object. No code fences, no commentary." if json_mode else ""))
    with tempfile.TemporaryDirectory(prefix="codex-llm-") as work:
        last = Path(work) / "last.txt"  # codex CLI 프로세스가 직접 쓰는 파일이라 샌드박스 ACL 영향 없음
        proc = subprocess.run(
            [exe, "exec", "--skip-git-repo-check", "--ephemeral", "-s", "read-only", "-C", work,
             "--color", "never", "-o", str(last), *[f"--image={p}" for p in images], "-"],
            input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=int(os.getenv("CODEX_LLM_TIMEOUT", "300")),
        )
        if not last.exists():
            raise RuntimeError(f"Codex LLM 호출 실패 (exit {proc.returncode}): {(proc.stdout or '')[-500:]}")
        text = last.read_text(encoding="utf-8").strip()
    if json_mode:  # 코드펜스나 앞뒤 설명이 붙어도 JSON 본문만
        m = re.search(r"\{.*\}", text, re.S)
        text = m.group(0) if m else text
    return text


_SENT_RE = re.compile(r"(?<=[.!?。])\s+|\n+")


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_RE.split(text) if s.strip()]
