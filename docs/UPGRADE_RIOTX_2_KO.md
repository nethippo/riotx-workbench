# RIOTX 2.0.0 업데이트 빌드

검증일: 2026-12-04.

## 반영 사항

- 공식 `redis/riotx-dist` 최신 안정 릴리스 v2.0.0(2026-11-20 게시)을 GitHub release API에서 조회했습니다.
- 공식 ZIP을 다운로드해 SHA256을 대조한 뒤 Dockerfile과 runtime.json을 1.15.4에서 2.0.0으로 갱신했습니다.
- ZIP SHA256: `24a0d6e79f76a5db7f18f0d1ba21cef136fa7b980980f7febcf4e9feeee26179`.
- 이미지 태그: `riotx-workbench:riotx-2.0.0`. 사용자 승인 후 `riotx-workbench:1.0.0`에도 최종 이미지를 지정하고 8088 Workbench만 교체했습니다. 기존 이미지는 롤백 태그로 유지했습니다.
- 최소 지원 기준은 기존 검증 기준인 1.15.1을 유지했습니다. 이는 2.0의 모든 고급 옵션이 1.15.1에도 있다는 뜻은 아닙니다. 옵션은 포함 런타임의 실제 도움말로 검증합니다.
- TLS 검증 옵션의 새 이름도 기존 관리 옵션 차단 대상에 추가했습니다. 고급 옵션에 NONE을 넣어 기존 TLS 보호를 우회하지 못하도록 회귀 테스트를 추가했습니다.
- 포함 버전 설명과 한국어 검증 문서를 갱신했습니다. 앞서 승인된 Redis Insight 기준 테마 변경도 함께 반영했습니다.

## 2.0 호환성 검토

기존 Workbench의 15개 RIOTX 명령과 자체 MongoDB 가져오기 경로를 포함한 16개 기능의 가용성을 확인했습니다. 명령 이름 `replicate`와 `compare`는 계속 지원합니다. 새 reactive `sync`를 기존 복제 구현 대신 자동 선택하지 않습니다.

| 이전 옵션/기능 | 2.0 변경과 조치 |
| --- | --- |
| `--verify`, `--source-verify`, `--target-verify` | `--tls-verify`, `--source-tls-verify`, `--target-tls-verify`. 모두 Workbench 관리 대상으로 차단 |
| 가져오기 `--max` | 대체로 `--count`로 변경. 기존 고급 옵션은 실제 명령 도움말 확인 후 수정 |
| `db-import`, `snowflake-import`의 `--rows` | `--max-rows` |
| `stream-import --block` | `--read-block` |
| `stream-import --count` | 이제 전체 처리 메시지 상한. 이전 읽기 배치 크기 의미는 `--read-count`. 자동 치환하지 않음 |
| 복제 메트릭 접두사 `riotx` | `riot`로 변경. 수집기가 기존부터 `riot`로 시작하는 샘플을 수집하므로 실제 수집이 계속 동작함을 검증 |
| `sync2`, 예전 `sync` 별칭 | 공식 릴리스의 명령 변경 참고. Workbench 저장 명령은 `replicate`이므로 이 별칭에 의존하지 않음 |

기존 운영 저장소에서 옵션 이름만 읽기 전용으로 확인한 결과, 위의 이름/의미 변경에 해당하는 저장 작업은 발견되지 않았습니다. 작업·옵션·실행 스냅샷을 자동으로 재작성하지 않았습니다. 다른 환경에 배포할 때는 그 환경의 저장 작업을 별도로 점검해야 합니다.

## 검증 결과

- 최종 이미지의 실제 RIOTX `--version`과 앱 시작 시 런타임 버전 검증: 2.0.0.
- Java 21로 universal ZIP 실행 성공.
- 최종 이미지에 포함된 backend 코드로 Python 단위 테스트 **59개 통과**.
- UI Node 테스트 **24개 통과**, Docker UI production build 성공. Vite의 기존 500kB 이상 chunk 경고는 남아 있습니다.
- 운영 Redis와 분리된 임시 Redis 두 대에서 실제 API/RIOTX 통합 **17개 통과**: LIVE 값·Hash·TTL 전파, 알림 on/off 및 변경 권한, 타깃 동시 쓰기 차단, 3개 동시 실행·큐·취소, 프로세스별 Prometheus 메트릭, 비교, 실행 로그, 파일 내보내기, CSV 숫자 변환·필터·HSET, 소개·업데이트 조회.
- 브라우저에서 상단/소개 2.0.0, 최소 지원 버전, 의존성과 현재 삭제 복원 진입점을 확인했습니다. 삭제 내역은 전체 설정으로 이동했습니다. favicon.ico 404 외 JavaScript 예외는 관측되지 않았습니다.
- SQL/Snowflake/Databricks 실서버, 인증·TLS 실접속 조합, Redis 4→Enterprise 재실증은 이번 빌드 검증에 포함하지 않았습니다. 이전 버전의 실증 결과를 2.0에 그대로 일반화하지 않습니다.

## 빌드와 운영 적용 구분

사용자 승인 후 **8088 서비스 운영 반영까지 완료**했습니다. 실행 중 작업이 없음을 확인하고 SQLite 일관 백업·암호화 키·업로드 파일을 보관한 뒤 Workbench만 교체했습니다. 기존 볼륨을 유지하고 작업·이력·로그·프로필·파일의 정규화 해시를 비교했습니다. 파일 점검 시각과 공식 릴리스 캐시의 점검 시각/업데이트 표시만 정상적인 동적 필드로 구분했습니다. Redis 서버를 재시작하거나 업무 키를 변경하지 않았습니다.

검증에 사용한 임시 Workbench/Redis 컨테이너·네트워크·볼륨은 종료 후 정리합니다. 빌드 이미지는 남겨 후속 배포에 사용할 수 있습니다.

## Deleted items 이동 완료

상단 버튼은 제거할 수 있으나 현재 복원의 유일한 UI 진입점입니다. [상단 메뉴 검토와 변경 승인안](DELETED_ITEMS_MENU_REVIEW_KO.md)에 따라 **전체 설정 → 작업 관리 → 삭제한 항목**으로 옮기고 복원 기능은 유지하는 범위를 반영했습니다. 사용자 승인 후 이번 배포 이미지에 포함했습니다.

## 증거와 공식 근거

- 로컬 증거 디렉터리: `../../riotx-update-20261204/`의 release.json, capability-diff.json, build-final.log, backend-tests-final-image.log, ui-tests.log, integration-results.json, runtime-version.txt, image-id.json, 화면 캡처.
- [공식 v2.0.0 릴리스](https://github.com/redis/riotx-dist/releases/tag/v2.0.0)
- [공식 최신 릴리스 API](https://api.github.com/repos/redis/riotx-dist/releases/latest)

## 소개의 redis 의존성 표기

`requirements.txt`의 redis==6.4.0과 이미지의 importlib.metadata 결과가 일치합니다. 이는 Python 클라이언트 **redis-py 6.4.0**이며 Redis 서버 버전이 아닙니다. 실제 설치 버전은 유지하고 한영 UI에 클라이언트 명칭과 설명을 추가했습니다.
