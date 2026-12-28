# tistory-hub · 안다미로의 머니 노트 아카이브

티스토리 블로그 **안다미로의 머니 노트**(`fintech-andamiro.tistory.com`)의 글 목록을 한곳에 모은 **구글 검색 색인 허브**입니다. GitHub Pages로 서빙되며, 티스토리 RSS와 사이트맵을 바탕으로 글이 하루 두 번(09:30·21:30 KST) 자동으로 갱신됩니다.

- 사이트 주소: <https://andamiro789-wq.github.io/tistory-hub/>
- 원문 블로그: <https://fintech-andamiro.tistory.com/>
- RSS: <https://fintech-andamiro.tistory.com/rss>
- 티스토리 사이트맵: <https://fintech-andamiro.tistory.com/sitemap.xml>

## 왜 필요한가요?

티스토리 블로그의 글을 제목·요약·카테고리·원문 링크와 함께 모은 정적 허브 페이지입니다. 구글 서치 콘솔에 이 허브를 등록해 두면, 구글봇이 허브를 방문해 각 글의 제목·요약을 따라 티스토리 원문 글로 들어올 수 있고, 별도로 티스토리 블로그 자체(`https://fintech-andamiro.tistory.com/`)의 `sitemap.xml`·`rss`도 서치 콘솔에 제출할 수 있습니다.

## 파일 구성

| 파일 | 설명 |
| --- | --- |
| `scripts/update_feed.py` | 티스토리 RSS·사이트맵을 읽어 `posts.json`·`index.html`·`sitemap.xml`·`robots.txt` 를 만드는 스크립트 (파이썬 표준 라이브러리만 사용) |
| `posts.json` | 현재 블로그 글 데이터(제목·발행일·카테고리·요약·태그·썸네일·원문 링크) |
| `index.html` | 반응형 글 아카이브 페이지(검색·카테고리 필터 포함) |
| `sitemap.xml` | 구글 서치 콘솔 제출용 허브 사이트맵 |
| `robots.txt` | 전체 허용 및 사이트맵 위치 안내 |
| `.github/workflows/sync-rss.yml` | 매일 09:30·21:30 KST 자동 갱신 워크플로 |

## 동작 방식

1. **RSS** (`fintech-andamiro.tistory.com/rss`) — 최신 10개 글의 제목·카테고리·태그·발행시각·요약을 가져옵니다.
2. **티스토리 사이트맵** (`fintech-andamiro.tistory.com/sitemap.xml`) — 전체 글 번호(현재 80개)를 확인해 RSS에 없는 오래된 글도 빠짐없이 목록에 넣습니다.
3. **글 페이지** (`fintech-andamiro.tistory.com/{번호}`) — 새 글·최신 글·대표 이미지 서명이 곧 만료되는 글은 글 페이지에서 제목·발행시각·수정시각·카테고리·태그·요약·대표 이미지를 보완합니다.
4. 기존 `posts.json` 과 글 번호 기준으로 병합하고 최신순으로 정렬해 `index.html`, `sitemap.xml`, `robots.txt` 를 다시 만듭니다.

- 요약은 본문 첫 문단을 150자 내외로 자릅니다.
- 입력이 같으면 결과물이 같게 만들어, 새 글이 없을 때는 커밋이 생기지 않습니다.

## 직접 갱신하기

```bash
python3 scripts/update_feed.py
```
