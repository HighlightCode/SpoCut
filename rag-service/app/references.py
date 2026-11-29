"""인물·장소·소품 레퍼런스 라이브러리.

  data/references/{work_id}/
    references.json            레퍼런스 목록 (아래 Ref 스키마)
    characters/하윤.png         인물 레퍼런스 시트
    locations/해월.png          장소 레퍼런스
    props/물길잡이 나침반.png    소품 레퍼런스

레퍼런스 이미지를 넣는 세 가지 방법
  1) 자동 생성: 처음 등장한 인물/장소는 레퍼런스 시트를 한 번 생성해 저장 → 이후 모든 컷에 첨부
  2) 폴더 지정: scripts/imagegen.py refs import --dir <경로>  (파일명 = 이름, 하위 폴더 = 종류)
  3) 단건 추가: scripts/imagegen.py refs add --kind character --name 하윤 --image <파일>
사용자가 넣은 이미지(source=user)는 자동 생성으로 덮어쓰지 않는다.

장면에 붙일 레퍼런스 고르기 (select)
  - 장면 카드의 characters / location 이름을 aliases 로 매칭
  - 캡션·프롬프트·해당 회차 원문에 aliases 가 등장하면 추가
  - 장소가 하나도 안 잡히면 레퍼런스 설명에 대해 BM25 검색으로 보충
  - first_episode > 읽은 회차 인 레퍼런스는 절대 쓰지 않음 (스포일러 방지)
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from .settings import DATA_DIR
from .store import read_episode, work_meta

KINDS = {"character": "characters", "location": "locations", "prop": "props"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
MAX_REFS = {"character": 3, "location": 1, "prop": 1}


@dataclass
class Ref:
    kind: str                      # character | location | prop
    name: str
    aliases: list[str] = field(default_factory=list)
    description: str = ""          # 영어 외형 묘사 (프롬프트에 그대로 들어감)
    first_episode: int = 1
    image: str | None = None       # 사용자가 넣은 이미지 (라이브러리 기준 상대 경로) — 모든 백엔드가 우선 사용
    source: str | None = None      # user (사용자 이미지가 있을 때)
    generated: dict[str, str] = field(default_factory=dict)  # 백엔드별 자동 생성 레퍼런스 {codex: path, mock: path}
    appearances: list[dict] = field(default_factory=list)  # {from_episode, to_episode?, image, description?}

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.name}"


class ReferenceLibrary:
    def __init__(self, work_id: str):
        self.work_id = work_id
        self.root = DATA_DIR / "references" / work_id
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest = self.root / "references.json"
        self.refs: dict[str, Ref] = {}
        if self.manifest.exists():
            for d in json.loads(self.manifest.read_text(encoding="utf-8")):
                r = Ref(**d)
                self.refs[r.key] = r
        self._seed_from_bible()

    @property
    def style(self) -> str | None:
        """작품별 그림체 (work.json 의 image_style). 없으면 imagegen.STYLE 기본값."""
        return work_meta(self.work_id).get("image_style")

    def register_unknown(self, names: list[str], episode: int, up_to: int, progress=None) -> list[Ref]:
        """라이브러리에 없는 인물은 새로 등록한다 (이미 있는 인물은 건드리지 않고 기존 레퍼런스를 그대로 쓴다).
        외형 설명은 AutoRAG 검색으로 읽은 회차(up_to) 안에서만 찾는다 → 스포일러가 섞이지 않는다.
        등록 후에는 레퍼런스 시트가 한 번 생성되어 저장되고, 이후 모든 컷에서 같은 인물로 재사용된다."""
        from . import retriever
        added = []
        for name in dict.fromkeys(n for n in names if n and n != "?"):
            if self.find(name):
                continue
            desc = ""
            try:
                hits = retriever.retrieve(self.work_id, up_to, f"{name} 외모 생김새 복장 인물", k=4)
                sents = [x.strip() for t in hits["contents"].tolist() for x in re.split(r"(?<=[.!?다])\s+", t) if name in x]
                desc = " ".join(sents[:2])
            except Exception as e:  # noqa: BLE001  (AutoRAG 결과가 없는 작품이면 이름만으로 등록)
                if progress:
                    progress(f"{name}: 외형 검색 실패({e.__class__.__name__}) — 이름만으로 등록")
            ref = Ref("character", name, [name],
                      f"A character named {name} in this story. Description from the story (Korean): {desc}"
                      if desc else f"A character named {name} in this story.", episode)
            self.refs[ref.key] = ref
            self.save()
            added.append(ref)
            if progress:
                progress(f"새 인물 등록: {name}")
        return added

    # ---------- 저장/조회 ----------
    def save(self) -> None:
        data = [asdict(r) for r in sorted(self.refs.values(), key=lambda r: (r.kind, r.first_episode, r.name))]
        self.manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def image_path(self, ref: Ref, backend: str | None = None) -> Path | None:
        """사용자 이미지가 있으면 그것, 없으면 해당 백엔드가 만든 레퍼런스.
        (mock 자리표시 이미지가 codex 레퍼런스로 쓰이지 않도록 백엔드별로 분리)"""
        candidates = [ref.image] + ([ref.generated.get(backend)] if backend else list(ref.generated.values()))
        for rel in candidates:
            if rel and (self.root / rel).exists():
                return self.root / rel
        return None

    def target_path(self, ref: Ref, ext: str = ".png", backend: str | None = None) -> Path:
        d = self.root / KINDS[ref.kind]
        d.mkdir(parents=True, exist_ok=True)
        return d / (f"{ref.name}{ext}" if backend is None else f"{ref.name}.{backend}{ext}")

    def set_image(self, ref: Ref, path: Path, source: str, backend: str | None = None) -> None:
        rel = path.relative_to(self.root).as_posix()
        if source == "user":
            ref.image, ref.source = rel, "user"
        else:
            ref.generated[backend or "unknown"] = rel
        self.save()

    def find(self, name: str) -> Ref | None:
        for r in self.refs.values():
            if name == r.name or name in r.aliases:
                return r
        return None

    def visible(self, up_to: int) -> list[Ref]:
        return [r for r in self.refs.values() if r.first_episode <= up_to]

    def appearance_at(self, ref: Ref, episode: int) -> Ref:
        """Choose a manually verified appearance for the scene's episode, never a future version."""
        options = [a for a in ref.appearances if int(a['from_episode']) <= episode
                   and (a.get('to_episode') is None or episode <= int(a['to_episode']))]
        if not options:
            # A versioned character must not silently borrow a future image.
            return replace(ref, image=None, generated={}) if ref.appearances else ref
        version = max(options, key=lambda a: int(a['from_episode']))
        image = version.get('image')
        path = (self.root / image).resolve() if image else None
        if not path or not path.is_relative_to(self.root.resolve()) or not path.is_file():
            raise ValueError(f"레퍼런스 이미지가 없거나 경로가 잘못되었습니다: {image}")
        return replace(ref, image=image, source='user', generated={},
                       description=version.get('description', ref.description), appearances=[])

    # ---------- 입력 ----------
    def _seed_from_bible(self) -> None:
        bible = work_meta(self.work_id).get("visual_bible", {})
        changed = False
        for kind, section in (("character", "characters"), ("location", "locations"), ("prop", "props")):
            for e in bible.get(section, []):
                key = f"{kind}:{e['name']}"
                desc = e.get("appearance") or e.get("look") or ""
                if key not in self.refs:
                    self.refs[key] = Ref(kind, e["name"], e.get("aliases", []), desc, e.get("first_episode", 1))
                    changed = True
                else:  # 설정이 바뀌면 설명/별칭은 따라가되 이미지는 유지
                    r = self.refs[key]
                    if (r.description, r.aliases, r.first_episode) != (desc, e.get("aliases", []), e.get("first_episode", 1)):
                        r.description, r.aliases, r.first_episode = desc, e.get("aliases", []), e.get("first_episode", 1)
                        changed = True
        if changed:
            self.save()

    def add(self, kind: str, name: str, image: Path, description: str | None = None,
            first_episode: int | None = None) -> Ref:
        if kind not in KINDS:
            raise ValueError(f"kind 는 {list(KINDS)} 중 하나")
        ref = self.refs.get(f"{kind}:{name}") or Ref(kind, name, [name], description or "", first_episode or 1)
        if description:
            ref.description = description
        if first_episode:
            ref.first_episode = first_episode
        self.refs[ref.key] = ref
        dst = self.target_path(ref, image.suffix.lower())
        if image.resolve() != dst.resolve():
            shutil.copyfile(image, dst)
        self.set_image(ref, dst, "user")
        return ref

    def import_dir(self, folder: Path, default_kind: str = "character") -> list[Ref]:
        """folder/characters/하윤.png, folder/locations/해월.jpg ... 또는 folder/하윤.png (default_kind)."""
        out = []
        for f in sorted(folder.rglob("*")):
            if f.suffix.lower() not in IMAGE_EXTS:
                continue
            kind = next((k for k, d in KINDS.items() if d in f.parent.name or k in f.parent.name), default_kind)
            existing = self.find(f.stem)
            out.append(self.add(existing.kind if existing else kind, existing.name if existing else f.stem, f))
        return out

    # ---------- 장면별 선택 ----------
    def select(self, scene: dict, up_to: int) -> list[Ref]:
        scene_episode = min(up_to, int(scene.get('from_episode', up_to)))
        pool = [self.appearance_at(r, scene_episode) for r in self.visible(scene_episode)]
        named = [*scene.get("characters", []), scene.get("location") or "", *scene.get("props", [])]
        text = " ".join([scene.get("caption", ""), scene.get("image_prompt", "")])
        try:
            eps = range(int(scene["from_episode"]), int(scene["to_episode"]) + 1)
            source_text = " ".join(read_episode(self.work_id, e) for e in eps if e <= up_to)
        except (KeyError, ValueError):
            source_text = ""

        def is_named(r: Ref) -> bool:
            return any(n and (n == r.name or n in r.aliases) for n in named)

        def score(r: Ref) -> int:
            s = 100 if is_named(r) else 0                      # 장면 카드에 명시
            s += sum(text.count(a) for a in r.aliases) * 10    # 캡션/프롬프트에 등장
            s += sum(source_text.count(a) for a in r.aliases)  # 해당 회차 원문 등장 빈도
            return s

        # 장면 카드가 인물/장소를 명시했으면 그것만 쓴다 (원문 빈도로 엉뚱한 인물이 끼지 않도록)
        # location 키가 있으면(null 포함) 콘티가 판단한 것 → 원문 빈도/BM25 로 덮어쓰지 않는다
        explicit = {"character": "characters" in scene, "location": "location" in scene,
                    "prop": "props" in scene}
        chosen: list[Ref] = []
        for kind, limit in MAX_REFS.items():
            cands = [r for r in pool if r.kind == kind and (is_named(r) if explicit[kind] else score(r) > 0)]
            chosen += sorted(cands, key=score, reverse=True)[:limit]

        if not explicit["location"] and not any(r.kind == "location" for r in chosen):
            loc = self._bm25_location(pool, text + " " + source_text)
            if loc:
                chosen.append(loc)
        return chosen

    @staticmethod
    def _bm25_location(pool: list[Ref], query: str) -> Ref | None:
        locs = [r for r in pool if r.kind == "location"]
        if not locs or not query.strip():
            return None
        from rank_bm25 import BM25Okapi

        def tok(s: str) -> list[str]:
            words = s.lower().split()
            return words + [w[i : i + 2] for w in words for i in range(max(len(w) - 1, 0))]

        bm = BM25Okapi([tok(" ".join([r.name, *r.aliases, r.description])) for r in locs])
        scores = bm.get_scores(tok(query))
        best = max(range(len(locs)), key=lambda i: scores[i])
        return locs[best] if scores[best] > 0 else None
