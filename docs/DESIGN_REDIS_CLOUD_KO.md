# Redis Cloud 기준 테마

2026-12-05 사용자 요청에 따라 Redis Insight 팔레트를 Redis Cloud 콘솔을 참고한 팔레트로 변경했습니다.

공식 화면의 남색 텍스트·흰 카드·파란 컨트롤·회색 경계·6~8px 모서리를 공통 토큰과 컴포넌트에 반영했습니다. 화면 구조·50% 모달·오른쪽/하단 서랍·System match/Dark·언어 설정은 유지합니다.

Light 주요 토큰은 배경 #f7f9fb, 패널 #fff, 텍스트 #16303d, 액션 #0067d9입니다. 액션 색은 흰 글자의 대비를 확보하도록 보정했습니다. Dark는 Midnight 계열 #0c1922/#132733와 #80b8ff 액션을 사용합니다. 공개 스크린샷은 완전한 공식 디자인 토큰이 아니므로 픽셀 단위 복제나 공식 UI 키트 적용이라고 주장하지 않습니다. Dark 색상은 동일한 역할·대비를 유지한 Workbench 대응값입니다.

- [공식 콘솔 데이터베이스 화면](https://redis.io/docs/latest/operate/rc/databases/view-edit-database/)
- [공식 Light/Dark 안내](https://redis.io/docs/latest/operate/rc/changelog/april-2025/)
- [참조한 콘솔 카드](https://redis.io/docs/latest/images/rc/database-details-configuration-tab-performance-availability-essentials.png)

변경 위치: ui/src/theme-tokens.css, ui/src/theme-components.css. 대비 역할은 theme-contrast.test.mjs로 검증하며 실제 화면도 별도 확인합니다.

검증 결과: Light/Dark 색상 대비 검사 통과, UI 검사 24개 통과. 두 테마 각각 7개 해상도(320×480~1600×1000)에서 모달 28개와 서랍/스크롤 동작을 확인했습니다. 모달은 화면 가로·세로 50%이고 제목·닫기는 유지하며 본문만 스크롤합니다.

- [Light 실화면](screenshots/ko/01-overview.png)
- [Dark 실화면](screenshots/ko/08-dark.png)

스크린샷은 별도 격리 테스트 서버의 데이터입니다. 운영 8088의 신규 이미지 재배포 여부와는 구분합니다.
