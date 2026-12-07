# Workbench 디자인 테마 (이전 Redis Insight 기준)

Workbench 2.1의 현재 기준은 [ObsidianUI 테마](DESIGN_OBSIDIAN_KO.md)입니다. 1.0의 후속 팔레트는 [Redis Cloud 테마 기록](DESIGN_REDIS_CLOUD_KO.md)에 있습니다. 아래는 이전 스타일의 근거를 보존한 기록입니다.

## 기준과 파일 구성

2026-11-17 승인된 Light/Dark 시안을 실제 UI에 적용했습니다. 색상 기준은 Redis Insight **3.8.0**의 공식 소스입니다. 개발 중인 main 대신 태그를 고정해 변경 근거를 추적합니다.

- [Light](https://github.com/redis/RedisInsight/blob/3.8.0/redisinsight/ui/src/styles/themes/light_theme/_theme_color.scss)
- [Dark](https://github.com/redis/RedisInsight/blob/3.8.0/redisinsight/ui/src/styles/themes/dark_theme/_theme_color.scss)
- [폰트](https://github.com/redis/RedisInsight/blob/3.8.0/redisinsight/ui/src/styles/base/_fonts.scss)

| 파일 | 역할 |
| --- | --- |
| `ui/src/theme-tokens.css` | Light/Dark 의미별 색상과 기존 변수 별칭 |
| `ui/src/theme-components.css` | 버튼·입력·표·카드·로그·서랍·모달의 공통 시각 규칙 |
| `ui/src/styles.css` | 업무 화면 구조·반응형·50% 모달·서랍 배치 |
| `ui/src/theme.js` | System match / Dark 선택·저장·OS 변경 반영 |
| `ui/tests/theme-contrast.test.mjs` | 본문·버튼·상태·필수 입력 경계의 대비 검사 |

기존 기본 시각 속성 중 공통 컴포넌트 파일에서 덮어쓰는 129개 선언을 제거했습니다. 반응형과 레이아웃의 재정의는 유지합니다. 테마 수정은 각 역할의 토큰을 우선 변경하며 화면별 고정 색상 추가를 피합니다.

## 주요 매핑

| 역할 | Light | Dark |
| --- | --- | --- |
| 페이지 | `#ffffff` | `#121212` |
| 패널 | `#ffffff` | `#202020` |
| 보조 표면 | `#f6f7f9` | `#171717` |
| 본문 | `#173369` | `#dfe5ef` |
| 보조 본문 | `#415681` | `#b5b6c0` |
| 주요 액션 | `#3953c3` | `#8ba2ff` |
| 주요 버튼 글자 | `#ffffff` | `#121212` |
| 일반 구분선 | `#cdd7e6` | `#383838` |
| 입력 테두리 | `#8992b3` | `#6b6b6b` |
| 선택 행 | `#ebeffa` | `#212536` |

## 명시적 예외

- Graphik 대신 기존 Inter와 시스템 한글 폰트를 사용합니다. 코드·로그는 Source Code Pro입니다. 글리프까지 픽셀 단위로 동일하다고 가정하지 않습니다.
- 성공 상태는 Workbench의 의미를 유지하기 위해 녹색 계열로 매핑합니다. Light 글자는 대비를 확보한 `#246d4d`입니다.
- Light 경고 글자는 공식 `#9d6901`을 사용하며 배경을 `#fffaf0`로 밝게 해 대표 조합의 대비를 4.53:1로 맞췄습니다.
- Dark 주요 버튼은 밝은 배경에 어두운 글자를 사용합니다.
- 일반 구분선은 장식 역할입니다. 입력 테두리·포커스 등 필수 UI 경계는 별도로 대비를 확인합니다.
- 차트의 소스·타깃 구분색은 Workbench 확장 역할이며 라벨을 함께 표시합니다.

## 유지하는 동작

기본은 System match이고 Dark를 명시 선택할 수 있습니다. Light는 OS 밝은 모드에서 적용됩니다. 브라우저 저장·OS 변경 반응·English/Korean을 유지합니다.

모달의 화면 가로·세로 50%, 중앙 정렬, 제목 고정·본문 스크롤과 저해상도 보호 규칙을 유지합니다. 우측 서랍·하단 실행 이력·복제 하위 결과 비교·LIVE 키 수 표시 구조도 유지합니다.

예시 데이터·시안 배너·읽기 전용 API 등 미리보기 전용 요소는 실제 UI에 포함하지 않습니다. 운영 화면에는 실제 API가 반환한 데이터만 표시합니다.

## 검증 방법

```sh
node --test ui/tests/*.test.mjs
(cd ui && npm run build)
```

임시 검증 서비스에서 `ui/tests/layout.acceptance.js`를 Playwright의 browser_run_code_unsafe filename으로 실행합니다. 두 테마와 두 언어를 전환하고 대표 화면, 설정, 프로필, 중복 이벤트, 로그 및 실제 저장 동작을 확인합니다. 일반 텍스트 4.5:1, 필수 입력 경계 3:1을 대표 역할 쌍의 기준으로 검사합니다. 전체 앱 접근성 인증을 뜻하지 않습니다.
