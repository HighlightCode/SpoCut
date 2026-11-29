"""레퍼런스 기반 장면 이미지 생성 CLI (Codex CLI / OpenAI API / mock).

예시
  # 어떤 백엔드가 잡히는지 확인
  python scripts/imagegen.py backend

  # 레퍼런스 목록 (6화까지 쓸 수 있는 것만)
  python scripts/imagegen.py refs list sample-novel --up-to 6

  # 내가 가진 이미지 폴더를 레퍼런스로 등록 (characters/하윤.png, locations/해월.jpg ...)
  python scripts/imagegen.py refs import sample-novel --dir D:/my_refs

  # 한 장만 등록
  python scripts/imagegen.py refs add sample-novel --kind character --name 하윤 --image D:/hayun.png

  # 3화까지 등장한 인물·장소 레퍼런스 시트를 미리 생성 (이미 있으면 건너뜀)
  python scripts/imagegen.py refs build sample-novel --up-to 3 --backend codex

  # 8화까지 요약 장면 4컷 생성 → data/renders/sample-novel/8_4_codex/recap.png
  python scripts/imagegen.py render sample-novel --up-to 8 --scenes 4 --backend codex

  # 6~8화 다시보기 GIF (원문 대사 말풍선 + 자막 + 타이틀/기억할 것 카드)
  python scripts/imagegen.py gif sample-novel --from 6 --to 8 --backend codex
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from app import imagegen, store  # noqa: E402
from app.references import ReferenceLibrary  # noqa: E402
from app.settings import DATA_DIR  # noqa: E402


def say(msg: str) -> None:
    print(f"  · {msg}", flush=True)


def cmd_backend(a):
    print("codex 실행 파일:", imagegen.find_codex() or "(없음)")
    print("기본 백엔드   :", imagegen.get_backend(a.backend).name)


def cmd_refs_list(a):
    lib = ReferenceLibrary(a.work_id)
    refs = lib.visible(a.up_to) if a.up_to else list(lib.refs.values())
    for r in sorted(refs, key=lambda r: (r.kind, r.first_episode)):
        parts = [f"사용자: {r.image}"] if r.image else []
        parts += [f"{b}: {p}" for b, p in r.generated.items()]
        state = " | ".join(parts) or "이미지 없음 (처음 쓰일 때 생성)"
        print(f"[{r.kind:9}] {r.name:12} {r.first_episode:>3}화~  {state}")


def cmd_refs_add(a):
    r = ReferenceLibrary(a.work_id).add(a.kind, a.name, Path(a.image), a.desc, a.first_episode)
    print(f"등록: {r.kind}:{r.name} → {r.image}")


def cmd_refs_import(a):
    refs = ReferenceLibrary(a.work_id).import_dir(Path(a.dir), a.kind)
    for r in refs:
        print(f"등록: {r.kind}:{r.name} → {r.image}")
    print(f"{len(refs)}개 등록")


def cmd_refs_build(a):
    names = a.names.split(",") if a.names else None
    refs = imagegen.build_references(a.work_id, a.up_to, imagegen.get_backend(a.backend), say, names, a.force)
    print(f"{len(refs)}개 레퍼런스 준비 완료")


def cmd_render(a):
    w = store.get_work(a.work_id)
    res = imagegen.render(w.work_id, w.title, min(a.up_to, w.episode_count), a.scenes,
                          imagegen.get_backend(a.backend), say, a.force)
    print(json.dumps({k: v for k, v in res.items() if k != "scenes"}, ensure_ascii=False))
    for s in res["scenes"]:
        print(f"  {s['panel']}  {s['from_episode']}~{s['to_episode']}화  참고: {', '.join(s['references']) or '-'}  | {s['caption']}")
    print("결과:", (DATA_DIR / res["dir"] / res["stitched"]))


def cmd_gif(a):
    from app import animation, llm

    if a.llm:
        llm.set_provider(a.llm)
    w = store.get_work(a.work_id)
    to_ep = min(a.to_ep, w.episode_count)
    meta = animation.make_recap_gif(w.work_id, w.title, a.from_ep, to_ep, imagegen.get_backend(a.backend), say,
                                    a.force, a.llm)
    for b in meta["storyboard"]["beats"]:
        print(f"  {b['episode']}화 | {b['narration']}")
        for d in b.get("dialogues", []):
            print(f"        {d['speaker']}: \"{d['line']}\"")
    print("결과:", DATA_DIR / meta["gif"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("backend", help="사용할 이미지 백엔드 확인")
    b.add_argument("--backend", choices=["codex", "openai", "mock"])
    b.set_defaults(fn=cmd_backend)

    refs = sub.add_parser("refs", help="레퍼런스 라이브러리").add_subparsers(dest="refs_cmd", required=True)
    p = refs.add_parser("list")
    p.add_argument("work_id")
    p.add_argument("--up-to", type=int)
    p.set_defaults(fn=cmd_refs_list)

    p = refs.add_parser("add")
    p.add_argument("work_id")
    p.add_argument("--kind", choices=["character", "location", "prop"], required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--image", required=True)
    p.add_argument("--desc", help="영어 외형 묘사 (선택)")
    p.add_argument("--first-episode", type=int, help="처음 등장 회차 (스포일러 방지용)")
    p.set_defaults(fn=cmd_refs_add)

    p = refs.add_parser("import")
    p.add_argument("work_id")
    p.add_argument("--dir", required=True)
    p.add_argument("--kind", default="character", choices=["character", "location", "prop"],
                   help="하위 폴더 이름으로 종류를 알 수 없을 때 기본값")
    p.set_defaults(fn=cmd_refs_import)

    p = refs.add_parser("build")
    p.add_argument("work_id")
    p.add_argument("--up-to", type=int, required=True)
    p.add_argument("--names", help="쉼표로 구분한 이름만 생성")
    p.add_argument("--backend", choices=["codex", "openai", "mock"])
    p.add_argument("--force", action="store_true", help="자동 생성된 레퍼런스를 다시 생성 (사용자 이미지는 유지)")
    p.set_defaults(fn=cmd_refs_build)

    p = sub.add_parser("render", help="N화까지 장면 컷 생성 + 이어붙이기")
    p.add_argument("work_id")
    p.add_argument("--up-to", type=int, required=True)
    p.add_argument("--scenes", type=int, default=4)
    p.add_argument("--backend", choices=["codex", "openai", "mock"])
    p.add_argument("--force", action="store_true", help="이미 있는 컷도 다시 생성")
    p.set_defaults(fn=cmd_render)

    p = sub.add_parser("gif", help="회차 구간 다시보기 GIF (말풍선·자막·카드 포함)")
    p.add_argument("work_id")
    p.add_argument("--from", dest="from_ep", type=int, required=True)
    p.add_argument("--to", dest="to_ep", type=int, required=True)
    p.add_argument("--backend", choices=["codex", "openai", "mock"])
    p.add_argument("--llm", choices=["openai", "codex", "mock"],
                   help="콘티(내레이션·대사 선택·장면 구성)를 만들 LLM. codex 면 API 키 없이 동작")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_gif)

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
