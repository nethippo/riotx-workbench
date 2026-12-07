# RIOTX 2 기능 사용 안내

기존 기능의 최소 런타임 기준은 1.15.1이며, 이 빌드는 RIOTX 2.0.0을 포함합니다. 새 reactive sync와 Databricks 커넥터는 2.0.0이 필요합니다. 실제 포함 바이너리의 명령별 Usage와 옵션을 검사하며, 루트 도움말과 exit 0만으로 명령 지원을 판정하지 않습니다.

## 복제 실행 엔진

새 작업/설정 편집에서 Redis 복제를 선택하고 **복제 실행 엔진**을 지정합니다.

| 엔진 | 동작 | 선택 시 주의 |
| --- | --- | --- |
| 기존 RIOTX 복제 | native `replicate` | 기존 struct/SpEL 경로 유지 |
| RIOTX 2 동기화 | native `sync` | 자료형별 분할 처리, JavaScript 변환, Stream 동기화 |
| Workbench 중복 감사 복제 | Workbench 자체 실행 | Bloom 양성은 실제 존재 검사로 재확인, 키별 감사 기록 |

엔진 필드가 없는 기존 작업은 원래 규칙을 유지합니다. 중복 정책 off는 기존 RIOTX, 나머지는 자체 감사 엔진입니다. 엔진을 바꾸어도 기존 옵션을 자동 삭제하지 않습니다. **선택한 엔진의 기본 옵션 적용**으로 새 기본값을 적용하거나 고급 옵션을 검토한 후 저장합니다.

새 sync는 SCAN/LIVE/LIVEONLY, 포함/제외 패턴, chunk, readers/writers, in-flight, pending-keys, max-streams, rate/retry/backoff, Stream 조회/대조 간격, QUICK/FULL/NONE과 TTL 허용 오차를 제공합니다. TTL 허용 오차는 ms/s/m을 받으며 실제 명령에 맞게 정규화합니다. Redis 4에는 RESP2를 사용하고 SCAN TYPE 필터를 사용하지 마세요.

Stream consumer group/consumer/pending 상태는 이전하지 않습니다. JSON이나 하나의 큰 요소가 항상 작은 바이트 단위로 나뉜다는 보장은 없습니다. LIVE는 알림 연결 단절 중 변경을 놓칠 수 있습니다. 전체 소스/타깃 키 수, 복사 건수, 프로세스 정상 종료와 검증 범위 내 일치를 구분하세요. 소스 삭제 옵션은 차단합니다. 최소 TTL 제외 정책은 이번 기능에 포함되지 않습니다.

## 결과 비교와 진행 관측

비교 메뉴는 복제의 하위에 유지됩니다. 내부 CLI는 정식 `diff`로 정규화합니다. 상위 sync의 verify와 include/exclude를 비교 설정으로 상속합니다. 키/TTL 변환, 부분 선택 등으로 동등 범위를 재현할 수 없으면 비교 실행을 막고 상위 설정을 검토하도록 안내합니다. 과거 실행 스냅샷은 변경하지 않습니다.

sync와 Pub/Sub에는 Prometheus 옵션을 넣지 않습니다. `/api/runs/{id}/progress`는 명시적 RIOTX 요약 또는 로그 관측을 반환합니다. 없는 수치는 0으로 만들지 않습니다. native 요약의 비교 키/일치/불일치와 알림 거절/누락 수를 분리해 읽습니다. 검증 MATCH는 실행 설정의 범위에 한정됩니다.

## Pub/Sub 중계

작업 유형에서 Pub/Sub 중계를 선택하고 소스/타깃, 채널 또는 채널 패턴을 지정합니다. 선택적으로 채널 이름의 JavaScript 변환, 메시지 수 한도, 유휴 종료 시간, 큐 및 탐색 간격을 설정합니다. 이름 변환 예: `'mirror:' + channel`.

타깃 소비자가 먼저 구독한 뒤 발행하세요. 메시지는 영속 저장되지 않으며 실행 전/연결 단절 중 발행한 메시지는 재생되지 않습니다. 중계 건수는 소비자 처리 완료 수가 아닙니다. 같은 서버/DB로의 중계와 설정된 중계 간 순환은 차단하며, 같은 타깃의 동시 쓰기 보호도 유지합니다. 두 프로필 중 하나라도 키 마스킹이 켜져 있으면 중계 원문 로그 전체를 해시로 마스킹합니다.

## Databricks / Snowflake CDC

연결 관리에서 제품 유형을 선택하고 자격 증명 없는 JDBC URL을 입력합니다. Databricks는 SQL warehouse HTTP path와 PAT, Snowflake는 사용자/비밀번호와 warehouse/role을 지정합니다. 비밀값은 기존 프로필 암호화 저장을 사용하며 API 응답과 명령 미리보기에 반환하지 않습니다.

CDC 작업에서 다음을 설정합니다.

1. `catalog.schema.table` 또는 `database.schema.table` 형식의 테이블 이름과 테이블별 키/조회 열.
2. Snapshot INITIAL/NEVER, poll, 연결 풀, Snapshot 페이지 크기 및 출력 Stream 길이 한도.
3. 테스트는 기본 **로컬 생성 데이터 검증**을 사용합니다. 실제 연결을 사용하려면 이를 끄고 해당 제품의 연결을 선택합니다.

출력은 **RDI용 Redis Streams**이며 Hash/JSON 최종 적재가 아닙니다. RDI 설치/파이프라인 실행은 별도입니다. 실제 Databricks에는 읽기 권한·활성 CDF·안정적인 non-null 키와 적절한 변경 보존 기간이 필요합니다. Snowflake는 원본 Stream 객체 관리의 명시적 허용이 필요합니다. 원본 CDF 자동 활성화와 offset-clear는 차단합니다. threads=1을 강제하고 JDBC 풀은 테이블 수+2 이상으로 제한합니다.

작업 ID별로 `wb:cdc:<job-id>:data:`, `offsets`, `checkpoint:` 범위를 고정합니다. 재실행에도 같은 범위를 쓰며, 이미 실행한 작업의 연결/테이블/키/조회 열 식별자를 변경하려면 새 작업을 만드세요. 체크포인트 미확인 구간은 재전달될 수 있습니다. `/api/runs/{id}/connector-state`는 키 존재/종류/항목 수만 읽고 원본 행/체크포인트 내용을 노출하지 않습니다. 체크포인트가 없다고 자동 초기화하지 않습니다.

**생성 데이터 검증은 실제 계정 검증이 아닙니다.** 소스 행 수나 CDC lag가 없으면 확인 불가로 표시합니다. 외부 계정의 CDF/보존 만료/장시간 중단 복구는 실제 테스트 계정으로 별도 검증해야 합니다.

## 가져오기 옵션과 인증 호환 어댑터

총 처리량은 count, Stream 읽기 배치는 read-count, 읽기 대기는 read-block, JDBC 조회 상한은 max-rows입니다. 저장된 옛 max/rows/block 및 버전이 없는 Stream count는 UI에서 검토 후 새 수정본으로 적용합니다. 버전이 불명확한 Stream count는 실행을 차단합니다.

RIOTX 2.0.0의 reactive 명령은 기존 RIOT_SOURCE_PASS/RIOT_TARGET_PASS 기본값을 읽지 않는 차이가 있습니다. Docker 빌드에 포함한 작은 Java 어댑터가 정식 RIOTX 진입점을 그대로 사용하며 네 개의 인증 환경변수 기본값만 parser에 제공합니다. 비밀값을 argv/임시 파일/로그로 옮기지 않습니다. 컴파일에만 JDK 21을 사용하며 실행 이미지는 기존 JRE 21을 유지합니다. 새 RIOTX 업그레이드 시 이 계약을 재검증하세요.

## 화면 스타일

[Workbench 2.1의 ObsidianUI 스타일](DESIGN_OBSIDIAN_KO.md)을 적용합니다. System match가 기본이고 Dark를 선택할 수 있습니다. 한국어/영어, LIVE DB 키 수 고정 표시, 오른쪽/하단 서랍과 화면 가로·세로 50% 모달을 유지합니다.

## CDC 연결을 변경한 경우

프로필 주소와 비밀번호는 연결 관리에서 편집할 수 있습니다. CDC 작업 실행 시 기존 체크포인트의 소스·타깃 식별 정보를 검증합니다. 비밀번호 교체 후에는 같은 체크포인트를 사용합니다. 주소가 달라졌거나 이전 버전의 실행이라 당시 주소를 확인할 수 없으면, 작업 편집에서 초기 적재 방식을 선택하고 **새 체크포인트로 작업 복사**를 누르세요. 새 작업은 독립된 오프셋과 스트림을 사용합니다.
