# Statistics Lab — 파이썬으로 배우는 통계학

통계학 입문 수업 자료. 주차마다 개요 쪽, 단계별 실습 쪽(브라우저에서 실행되는 Jupyter 노트북), 정리 쪽(핵심 정리·제출 실습·확인 문제)이 있다.

## 폴더

| 경로 | 내용 |
|---|---|
| `content/wNN.md` | 주차별 원고 (여기만 고치면 된다). 형식은 `content/AUTHORING.md` |
| `assets/` | 공통 CSS |
| `build.py` | 원고 → 노트북 실행 → HTML + JupyterLite 생성 |
| `docs/` | 생성된 사이트 (배포 대상) |
| `build/` | 중간 산출물·실행 캐시 (지워도 된다) |

## 빌드

```sh
uv venv .venv
uv pip install -p .venv numpy scipy matplotlib pandas nbformat nbclient ipykernel \
    jupyterlite-core jupyterlite-pyodide-kernel jupyter-server

.venv/bin/python build.py --check w03   # 3주차 노트북만 실행해 오류·경고 확인
.venv/bin/python build.py               # 전체 사이트를 docs/ 에 생성
```

## 미리 보기

노트북(JupyterLite)은 `file://` 로 열면 동작하지 않는다. 로컬 서버로 본다.

```sh
.venv/bin/python -m http.server 8000 -d docs    # http://localhost:8000
```

## 배포 (GitHub Pages)

저장소에 올린 뒤 Settings → Pages 에서 Branch `main`, 폴더 `/docs` 를 고른다.
