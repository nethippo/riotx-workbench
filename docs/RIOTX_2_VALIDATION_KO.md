# RIOTX 2 기능 및 Redis Cloud 스타일 검증

검증일: 2026-12-05. 승인 범위인 구현·격리 테스트·Docker 후보 빌드를 완료했습니다. 실제 Databricks/Snowflake 계정 검증은 포함하지 않습니다. 기능 검증 후 같은 날 사용자의 별도 지시에 따라 8090 서버를 기존 데이터 볼륨과 함께 8088로 이동했습니다.

## 빌드와 운영 상태

- 후보 태그: `riotx-workbench:features-2.0-cloud-20261205`
- 후보 이미지: `sha256:95e863170845c84208e32f7496435e770191e3600cec458372b3b915f11c866a`
- 현재 웹: `http://127.0.0.1:8088/`. 이전 8090의 동일 이미지·데이터 볼륨으로 재시작했으며 8090 포트는 닫았습니다. RIOTX 2.0.0, capabilities_ready=true 및 실제 브라우저 접근을 확인했습니다. 전환 전후 저장 데이터 스냅샷이 일치합니다.
- 운영 8088은 실제 stop→포트 닫힘 확인→같은 컨테이너 start를 수행했습니다. 재시작 전후 데이터·파일 정규화 스냅샷이 일치했습니다. 이후 포트 전환에서 해당 기존 컨테이너는 중지했으며 이미지 `450ea6e0764b…`와 원래 데이터 볼륨은 복구용으로 보존했습니다. 이전 8090의 데이터와 병합하지 않았습니다.
- 격리 Compose 프로젝트는 `riotx-features-20261205`이며 source/target Redis 8.2, 별도 Redis 4.0.14 및 새 데이터 볼륨을 사용했습니다. 운영 Redis 6379와 Enterprise 엔드포인트에는 테스트 데이터를 쓰지 않았습니다.

## 기능 변경

- 기존 replicate, 새 sync, 자체 중복 감사 실행을 명시적으로 구분하고 기존 작업의 엔진 추론을 보존합니다.
- sync 전용 옵션, 상위 비교 설정 상속/안전한 범위 변환, 위험 옵션 차단, 실행 스냅샷 및 요약 관측 API를 추가했습니다.
- Pub/Sub 채널/패턴/변환/종료 조건, 순환 방지, 마스킹과 실제 관측 범위를 제공합니다.
- Databricks/Snowflake 연결·CDC·생성 모드·작업별 출력/체크포인트 메타데이터 UI와 API를 추가했습니다. 실제 계정 검증과 생성 검증을 구분합니다.
- 기존 가져오기 옵션의 RIOTX 2 의미 검토/전환 폼과 한국어/영어 메시지를 반영했습니다.
- [Redis Cloud 스타일](DESIGN_REDIS_CLOUD_KO.md)을 공통 색상 토큰과 컴포넌트에 적용하고 README의 실화면 스냅샷을 갱신했습니다.

## 통과한 검사

| 검사 | 결과 |
| --- | --- |
| Python 백엔드 | 69개 통과 |
| UI Node 검사 | 24개 통과: 색상 대비, System match/Dark, 언어, 소스 수치, 탐색 및 Sites 포장 |
| 기존 실제 RIOTX 통합 | 17개 통과: LIVE·TTL·값·실제 메트릭·동시 실행/취소·비교·내보내기·변환/필터/HSET·소개 등 |
| 신규 통합 시나리오 | 7개 통과: 아래 세부 항목 |
| 추가 실패/보호 검사 | 타깃 접속 실패의 FAILED 판정, Pub/Sub 자기 자신/순환 차단, 사용 중인 CDC 식별자 변경 차단, JDBC 인증 URL 차단 및 기존 프로필 수정 가능 |
| 인증 호환 | 소스 Redis4/타깃 Redis8 양쪽 인증, username, 한글·공백·따옴표·역슬래시 암호. 명령행/로그에 비밀값 없음 |
| 구독 단절 | 격리 Pub/Sub 연결 강제 종료 후 best-effort/누락 가능 관측 범위와 검증 미실시 유지, 취소 완료 |
| 브라우저 | 한국어 Light/Dark 각각 7해상도×4모달, 영어 Light 7해상도×4모달, 총 84모달 검사 통과 |
| 화면과 빌드 | 가로 넘침 없음, 50% 중앙 모달·제목/닫기·본문 스크롤·서랍·페이지 끝 접근 확인. 새 기능 폼/다중 입력/영어 전환 확인. Vite 빌드 및 git diff --check 통과 |

신규 통합 7개 시나리오는 다음과 같습니다.

1. sync SCAN: 문자열·Hash·List·Set·Sorted Set·Stream, 약 540KiB 문자열, 1,100개 원소의 분할 컬렉션, Stream ID/값과 TTL 논리 비교, 실행 당시 엔진 스냅샷.
2. 소스 삭제와 TLS 검증 우회 옵션 차단.
3. Redis 4→Redis 8의 RESP2 문자열/Hash 이전과 값 검증.
4. sync LIVE: 초기 스캔 완료 확인 후 타입 변경, 만료, Stream XDEL/XTRIM/삭제/재생성 및 취소.
5. Databricks 생성 모드 12개 Redis Stream 레코드와 작업별 체크포인트 메타데이터.
6. Snowflake 생성 모드 12개 Redis Stream 레코드와 작업별 체크포인트 메타데이터.
7. Pub/Sub 패턴·채널 이름 변환·3개 메시지 종료 조건, 타깃 구독자의 실제 수신과 로그 마스킹.

명시적인 native 요약만 복사·일치·불일치/누락 수로 집계합니다. `0 notifications rejected, 0 gaps`를 누락 발생으로 오해하지 않는 회귀 검사도 포함합니다. exit 0이나 같은 DB 키 수를 검증 성공의 근거로 사용하지 않습니다.

## 발견하고 반영한 호환 차이

- 없는 명령의 help가 root Usage/exit 0을 반환하므로 정확한 Usage를 대조합니다.
- CDC의 가변 길이 `--table-keys`가 뒤의 테이블 이름을 삼킬 수 있어 테이블 위치를 조정했습니다. 생성 열은 쉼표로 합친 하나의 이름이 아닌 개별 인자로 전달합니다. 테이블은 정규 세 부분 이름으로 검사합니다.
- reactive sync/PubSub가 기존 RIOT_SOURCE_PASS 등 환경 기본값을 읽지 않아, 정식 Riotx 진입점을 상속하는 작은 Java 어댑터로 네 개의 인증 환경 기본값만 보완했습니다. 원래 CLI 변환/실행/로깅 전략을 사용하며 argv나 임시 파일로 비밀값을 옮기지 않습니다.

## 검증하지 않은 범위

- 실제 Databricks/Snowflake SQL warehouse/CDF·원본 보존 기간 만료·장기 CDC 중단/재개·소스 Stream 객체 운영 및 RDI 최종 Hash/JSON 반영.
- 실제 Enterprise/Cluster/Active-Active 쓰기 시험, 모든 Redis 모듈 및 Stream consumer group/pending 이전.
- 큐 포화·네트워크 장애의 모든 조합, 무손실 LIVE 보장, 장시간 성능/메모리 우월성. 이번 결과는 기능 검증이며 성능 배수의 근거가 아닙니다.

## 재현과 증거

로컬 작업 상위의 `riotx-2-feature-plan-20261205` 폴더에 Docker 빌드/테스트 로그, 격리 compose.json, 결과 JSON과 레이아웃 관측값을 보관했습니다. 운영 재시작 보존 증거는 `riotx-restart-20261205`에 있습니다. 백업·실행 데이터·자격 증명을 저장소에 추가하지 않습니다.

백엔드 검사는 `python -m unittest discover -s tests`, UI 검사는 `node --test ui/tests/*.test.mjs`입니다. `tests/integration.py`와 `tests/integration_runtime2.py`는 source/target/source4 별칭을 가진 **전용 격리 Compose에서만** 실행하세요. 실제 사용자 Redis로 향하도록 수정하면 안 됩니다.

포트 전환의 일관 백업과 데이터 보존 검증 결과는 로컬 `riotx-port-switch-20261205` 폴더에 보관합니다. 백업에는 자격 증명이 포함될 수 있어 비공개 권한으로 보관하며 Git에 추가하지 않습니다.

후속 비교 결과 구분과 English/Korean 문서·스냅샷 갱신은 [비교 결과 안내](COMPARISON_RESULTS_KO.md)에 기록했습니다. 해당 변경의 코드는 저장소에 반영하며, 추가 8088 운영 재배포는 별도 승인 전까지 보류합니다.
