"""Export individual HTML files from episode notes and an explicit character mapping."""
import argparse
import base64
import html
import json
import mimetypes
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.settings import DATA_DIR  # noqa: E402
from app.store import episode_files, work_meta  # noqa: E402
from app.references import ReferenceLibrary  # noqa: E402


def page(title, body):
    return ('<!doctype html><html lang="ko"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(title)}</title><style>body{{font:17px/1.7 sans-serif;max-width:850px;margin:40px auto;padding:0 18px}}'
            'img{max-width:100%;height:auto} figure{margin:24px 0} .note{color:#634c20;background:#fff3cd;padding:12px}</style>'
            f'<body>{body}</body></html>')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('work_id')
    parser.add_argument('--characters', required=True, help='JSON object mapping episode numbers to character names')
    args = parser.parse_args()
    mapping = json.loads(Path(args.characters).read_text(encoding='utf-8'))
    lib = ReferenceLibrary(args.work_id)
    out = DATA_DIR / 'exports' / args.work_id
    out.mkdir(parents=True, exist_ok=True)
    title = work_meta(args.work_id).get('title', args.work_id)
    links = []
    for ep, source in episode_files(args.work_id):
        path = out / f'{ep:03d}.html'
        figures = []
        for name in mapping.get(str(ep), []):
            ref = lib.find(name)
            if ref is None or ref.first_episode > ep:
                raise ValueError(f'{ep}화에 사용할 수 없는 인물: {name}')
            selected = lib.appearance_at(ref, ep)
            image = lib.image_path(selected)
            if image is None:
                raise FileNotFoundError(f'{ep}화 {name} 이미지 없음')
            mime = mimetypes.guess_type(image.name)[0] or 'application/octet-stream'
            encoded = base64.b64encode(image.read_bytes()).decode('ascii')
            image_src = f'data:{mime};base64,{encoded}'
            figures.append(f'<figure><figcaption>{html.escape(name)} — 임시 해석 이미지</figcaption>'
                           f'<img src="{image_src}" alt="{html.escape(name, quote=True)}"></figure>')
        content = html.escape(source.read_text(encoding='utf-8')).replace('\n', '<br>')
        warning = ('원작 원문이 아닌 독서 메모입니다. 2~5회차는 일부 장면만 확인했습니다. '
                   '인물 이미지는 공식 얼굴이 아닌 임시 시안입니다.')
        body = (f'<p><a href="index.html">회차 목록</a></p><h1>{html.escape(title)} — {ep}회차</h1>'
                f'<p class="note">{warning}</p><p>{content}</p><h2>인물 레퍼런스</h2>{"".join(figures)}')
        path.write_text(page(f'{title} {ep}회차', body), encoding='utf-8')
        links.append(f'<li><a href="{ep:03d}.html">{ep}회차</a></li>')
    (out / 'index.html').write_text(page(title, f'<h1>{html.escape(title)}</h1><ol>{"".join(links)}</ol>'), encoding='utf-8')
    print(f'{len(links)} individual episode pages: {out}')


if __name__ == '__main__':
    main()
