# RIOTX Workbench 2.2.1

[English](README.md) | **한국어**

Redis 데이터 이전·실시간 복제·파일 import·결과 비교를 웹에서 실행하고 모니터링하는 English·Korean UI를 지원하는 워크벤치입니다. React UI, FastAPI, RIOTX를 하나의 Docker 이미지로 제공합니다.

Workbench의 메이저 번호는 내장 RIOTX의 메이저 번호를 따릅니다. 마이너·패치 번호는 Workbench의 자체 릴리스 순서를 따릅니다.

## 2.2 가져오기

**새 작업 → 작업 유형**에서 파일·DB·Redis·Stream 가져오기를 선택합니다. CSV, JSON, JSONL, SQLite, PostgreSQL, MySQL, RDB와 Stream 파일을 지원합니다. 최대 20행을 미리 보고 Redis 키와 값을 매핑한 뒤 실행합니다. [가져오기 상세 가이드](docs/IMPORTS_KO.md)에 파일 예시와 연결 설정, 중복 처리, Docker·ECS 배포 방법을 정리했습니다.

새 CSV·JSON·JSON Lines 작업의 **미리보기 및 매핑**에서 기본 키는 `record:{row}`입니다. 첫 레코드는 `record:1`이고, `id`를 키 필드로 선택하면 `record:{id}:{row}`가 됩니다. 필드만 쓰려면 **키 끝에 행 번호 추가**를 끄세요. **값에 행 번호 포함**을 켜면 저장할 필드 이름도 정할 수 있습니다. 매번 1부터 시작하므로 파일별로 키 접두사를 구분하세요. 기존 작업의 매핑은 유지됩니다.

**CSV 열 매핑**은 1부터 열 번호를 표시합니다. 키와 값에 각각 두 번째 열의 셀 값(`#2`), 번호 자체(`@2`) 또는 둘 다 선택할 수 있습니다. 공백이 있는 열 이름도 번호로 선택하면 원래 이름으로 저장합니다. 기본 자료형은 문자열이며 정수·실수·불리언·JSON 변환을 미리 보고 전체 행을 검사할 수 있습니다.

JSON 파일은 **미리보기 및 매핑 → JSON 가져오기 범위**에서 문서 전체, 선택한 필드 또는 객체 배열을 선택합니다. `$schema`와 `bom-ref` 같은 이름을 그대로 사용합니다. 중첩 구조는 `JSON.SET`으로 저장하고, 원본 바이트를 유지하려면 **값에 행 번호 포함**을 끄고 **문서 전체 · 키 1개**와 `SET`을 선택하세요.

**JSON 필드 트리**에서 경로를 검색하거나 객체를 펼쳐 `$.customer.region`, `$.customer.id`를 선택합니다. 접두사가 `orders:`이고 행 번호가 켜져 있으면 `orders:kr:101:1` 같은 키를 만듭니다. 화살표로 순서를 조정하고, 객체 배열은 **항목별 가져오기**를 선택해 분리할 수 있습니다. 입력 파일 선택 후 목록은 자동으로 접히며 **파일 변경**으로 다시 열 수 있습니다.

CSV·JSON·JSON Lines의 **전체 키 검사**에서 모든 입력 행의 중복과 누락을 확인하고, 추천 필드를 적용하거나 검사 내역을 CSV로 받을 수 있습니다. 기본 동작은 쓰기 전 중단입니다. JSON·JSON Lines에서는 중복 시 첫 행 또는 마지막 행을 유지하고 누락은 기본값이나 대체 필드를 사용하도록 설정할 수 있습니다.

## UI 주요 화면

2026년 12월 격리 환경에서 실제 RIOTX 실행 후 캡처한 최신 화면입니다. 고객 데이터는 포함하지 않습니다. 작업명·연결명은 사용자가 입력한 값이므로 언어를 바꾸어도 유지됩니다. 아래 화면은 한국어 UI이며 [영어 화면](README.md#screenshots)도 확인할 수 있습니다.

### 복제와 ObsidianUI 스타일

소스·타깃 DB 전체 키 수를 상단에 유지하고 데이터 흐름·관측 활동을 표시합니다. 넓은 화면에서는 키 수 표시줄 오른쪽에서, 태블릿에서는 화면 오른쪽에서 모니터 또는 로그를 열고, 제목줄을 끌어 보고 싶은 영역을 드러낼 수 있습니다. **패널 위치**에서 네 모서리를 선택하거나 오른쪽에 다시 고정할 수 있습니다. 마지막 위치는 브라우저가 기억합니다. 휴대폰에서는 실행 이력 옆에 모니터와 로그 버튼이 표시됩니다. 키 수는 비교 범위의 키 수와 다를 수 있습니다.

![복제 현황과 ObsidianUI 라이트 스타일](docs/screenshots/ko/01-overview.png)

**새 작업 만들기 → 업무 작업공간**에서 기존 작업공간을 선택할 수 있습니다. 처음에는 현재 작업의 작업공간이 선택됩니다. 새 이름을 쓰려면 목록에서 **＋ 새 작업공간 만들기**를 선택하세요. 첫 작업은 이름을 바로 입력할 수 있습니다. 파일이나 DB 가져오기로 작업 유형을 바꿔도 선택한 작업공간이 유지됩니다.

![새 작업의 업무 작업공간으로 기존 Inventory를 선택한 화면](docs/screenshots/ko/11-workspace-picker.png)

### DB 가져오기

**새 작업 만들기 → DB 가져오기**에서 PostgreSQL 또는 MySQL 연결을 고른 뒤 이 작업에 사용할 데이터베이스와 테이블을 선택합니다. 스키마가 여러 개면 스키마도 선택하세요. 저장된 연결 정보는 그대로 유지됩니다. SQLite는 백업 파일을 고릅니다. 테이블의 열 정보를 읽으면 **미리보기**가 활성화됩니다.

`Item` 테이블의 기본 키가 `Id`라면 Redis 키로 `db:Item:#{Id}`를 제안합니다. 접두사와 필드 순서, 열별 추천 자료형을 바꿀 수 있습니다. 고정 소수점과 날짜는 문자열로 추천합니다. 자료형을 유지한 문서가 필요하면 `JSON.SET`을 선택하세요. 자료형을 변환하는 작업은 변환된 행과 키 인덱스를 저장할 임시 디스크 공간이 필요합니다.

![Item 테이블의 Redis 키 템플릿과 열별 추천 자료형](docs/screenshots/ko/12-db-import.png)

### 비교 결과

**소스 기준 일치**는 선택한 소스 키가 해당 실행의 QUICK 또는 FULL 기준을 충족했다는 뜻입니다. 기본 결과에는 **타깃 전용 키 미확인**이 함께 표시됩니다. 상위 복제 설정에서 **타깃 전용 키 확인**을 켜면 하위 비교가 같은 범위의 타깃 키도 확인합니다. 실행 이력에는 당시의 검사 방향과 방식이 남습니다.

![소스 키 범위와 타깃 검사 여부](docs/screenshots/ko/02-comparison-same.png)

![양방향 검사에서 확인한 누락 키와 타깃 전용 키](docs/screenshots/ko/03-comparison-different.png)

누락 키와 타깃 전용 키는 따로 집계합니다. **양방향 일치**는 두 검사를 모두 마친 경우에 표시합니다. QUICK은 값 비교를 생략합니다. LIVE 중에는 두 검사가 진행되는 동안 데이터가 바뀔 수 있습니다. 역방향 검사는 읽기 전용이며 양쪽 프로필의 마스킹 설정에 따라 최대 10개의 샘플을 제공합니다.

### 알림 설정·로그·연결 관리

작업을 선택하고 **전체 설정 → 알림 및 입력 설정**을 열면 양쪽의 Keyspace 알림 탐지 상태가 표시됩니다. 버전과 의존성은 상단 **소개**에서 확인합니다. 활동 구독과 서버 설정 변경은 별개이며 서버 변경은 명시적으로 적용해야 합니다. 아래쪽 실행 이력에서 실행을 선택하면 해당 로그로 이동합니다.

![소스와 타깃의 Keyspace 알림 설정](docs/screenshots/ko/04-notifications.png)

![비교 로그와 아래쪽 실행 이력 서랍](docs/screenshots/ko/05-logs.png)

### Redis 연결 방식

**연결 관리 → 연결 추가**에서 제품 유형과 연결 방식을 선택합니다. 소스와 타깃에 같은 설정을 사용합니다.

| 제품 | 단일 엔드포인트 | 클러스터 연결 |
| --- | --- | --- |
| Redis Open Source | 단일 서버 또는 라우팅 프록시 | **클러스터**를 선택하고 시작 노드 주소 입력 |
| Redis Enterprise Software | 데이터베이스 엔드포인트 | [DB에 OSS Cluster API를 활성화](https://redis.io/docs/latest/operate/rs/databases/configure/oss-cluster-api/)한 뒤 **OSS Cluster compatible** 선택 |

**연결 테스트**는 입력한 설정으로 접속만 확인합니다. **연결 저장**을 누르면 같은 검사를 다시 합니다. Workbench는 `PING`을 보내고 클러스터 연결이 필요한지 확인합니다. 단일 엔드포인트에서 권한 등의 이유로 PING만 확인할 수 있으면 화면에 표시합니다. 검사에 실패하면 기존 설정과 활동 구독은 유지됩니다. 호스트, 포트 또는 TLS 방식을 변경하면 비밀번호를 다시 입력하세요.

![Redis Open Source 클러스터 접속 및 슬롯 검사 결과](docs/screenshots/ko/06-connections.png)

클러스터 방식은 DB 0을 사용합니다. `CLUSTER INFO`로 상태를 확인하고 `CLUSTER SLOTS`로 슬롯 16,384개가 모두 할당됐는지 검사합니다. Redis 클라이언트가 초기화 과정에서 `COMMAND`도 사용합니다. Workbench에서 각 기본 노드가 알려준 주소에 접속해 `PONG`을 받아야 합니다. 작업별 읽기·쓰기 권한은 별도로 확인하세요.

![다크 모드에서 Redis Enterprise의 OSS Cluster compatible 설정](docs/screenshots/ko/09-connections-dark.png)

Docker에서 `localhost`는 Workbench 컨테이너를 가리킵니다. 호스트의 6379 포트로 공개한 Redis라면 해당 환경에서 지원하는 경우 `redis://host.docker.internal:6379/0`을 사용하세요.

![Docker의 localhost 연결 실패 시 저장 창에 표시되는 Redis PING 안내](docs/screenshots/ko/10-connection-ping.png)

### 전체 설정과 Dark

전체 설정에서 English/Korean 및 System match/Dark를 선택합니다. 기본값은 Korean/System match이고 선택은 브라우저에 저장됩니다. 보조 모달은 화면 가로·세로 50%이며 본문만 스크롤합니다. 삭제한 항목은 전체 설정에서 복원합니다.

![전체 설정의 언어와 테마](docs/screenshots/ko/07-settings.png)

![ObsidianUI 다크 스타일](docs/screenshots/ko/08-dark.png)

## 문서

| 목적 | 문서 |
| --- | --- |
| 비교 결과 상태와 영어 대응 | [비교 결과 안내](docs/COMPARISON_RESULTS_KO.md) |
| ObsidianUI 테마·디자인 토큰 | [테마 설명](docs/DESIGN_OBSIDIAN_KO.md) |
| RIOTX 2 실행 엔진·Pub/Sub·생성 CDC | [기능 안내](docs/RIOTX_2_GUIDE_KO.md) · [검증 결과](docs/RIOTX_2_VALIDATION_KO.md) |
| MongoDB 일괄 가져오기·Enterprise·중복 감사 | [가져오기 가이드](docs/INGESTION_KO.md) |
| 처음 사용하기, 작업·파일·로그·테마 | [사용 가이드](docs/USER_GUIDE_KO.md) |
| 로컬 데모·운영 Docker 배포 | [Docker 배포 가이드](docs/DEPLOY_DOCKER_KO.md) |
| ECR·Terraform·AWS ECS 서비스 배포 | [AWS ECS 배포 가이드](docs/DEPLOY_ECS_KO.md) |
| 운영·보안·백업·업데이트 원칙 | [한국어 운영 가이드라인](docs/GUIDELINES_KO.md) |
| 구현 범위·API·기존 검증 상세 | [기술 설명](docs/TECHNICAL_NOTES_KO.md) |

## 빠른 시작: 로컬 데모

Docker Engine/Desktop와 Compose v2가 필요합니다.

```sh
git clone https://github.com/nethippo/riotx-workbench.git
cd riotx-workbench
docker compose up -d --build
```

브라우저에서 <http://127.0.0.1:8088>에 접속합니다.

| 서비스 | 로컬 접속 주소 |
| --- | --- |
| Workbench | `http://127.0.0.1:8088` |
| 테스트 Source Redis | `redis://127.0.0.1:6401/0` |
| 테스트 Target Redis | `redis://127.0.0.1:6402/0` |

기본 Compose는 전용 데모 Redis 2개와 데모 작업을 생성합니다. Docker 내부의 연결 주소는 `source:6379`, `target:6379`입니다. 실제 업무 Redis는 연결 관리에서 별도로 등록합니다.

## 운영 Docker 배포

데모 Redis 없이 애플리케이션만 실행하고, 접근 토큰을 설정합니다.

```sh
./scripts/deploy/docker.sh init
./scripts/deploy/docker.sh up
./scripts/deploy/docker.sh status
```

`deploy/docker/.env`에 생성된 `WORKBENCH_TOKEN`을 읽어 웹 로그인에 입력합니다. 토큰 파일은 Git에서 제외됩니다. 외부 접속, HTTPS와 백업은 [Docker 가이드](docs/DEPLOY_DOCKER_KO.md)를 확인하세요.

## AWS ECS 배포

Terraform과 AWS CLI v2, Docker Buildx로 ECR과 ECS 서비스를 배포합니다. AWS 리소스는 스크립트를 직접 실행할 때 생성되며 비용이 발생합니다.

```sh
cp infra/ecr/terraform.tfvars.example infra/ecr/terraform.tfvars
cp infra/ecs/terraform.tfvars.example infra/ecs/terraform.tfvars
# 두 설정 파일을 실제 리전·VPC·서브넷·ACM 인증서·Secret ARN으로 수정합니다.
./scripts/deploy/ecs.sh ecr-plan
./scripts/deploy/ecs.sh ecr-apply
./scripts/deploy/ecs.sh image
./scripts/deploy/ecs.sh plan
./scripts/deploy/ecs.sh apply
./scripts/deploy/ecs.sh status
```

구성은 **ECS on EC2 1대 + 단일 Workbench 태스크 + 암호화된 EBS + HTTPS ALB + Secrets Manager + CloudWatch Logs**입니다. 기존 VPC, 서브넷, ACM 인증서, 토큰 Secret을 사용합니다. 기본 ALB는 내부용입니다.

현재 앱의 SQLite WAL은 로컬 디스크를 전제로 하므로 EFS 공유 볼륨이나 태스크 수평 확장을 사용하지 않습니다. 배포 시 이전 태스크를 먼저 종료하므로 잠깐 중단될 수 있습니다. 구성 생성·정적 검증과 실제 AWS 배포 검증은 구분하며, 이 저장소의 추가 구성은 실제 계정에 apply하지 않았습니다. 자세한 사전 조건과 실행 순서는 [ECS 가이드](docs/DEPLOY_ECS_KO.md)에 있습니다.

## 주요 기능

- 업무 작업공간별 여러 잡 저장·설정 수정본·독립된 실행 이력
- Redis SCAN/LIVE 복제와 하위 메뉴의 QUICK/FULL 결과 비교
- MongoDB 커서·분할 청크·체크포인트 재개를 통한 일괄 가져오기
- Enterprise Proxy/Bloom 기본값, 정확한 기존 키 보호와 중복 키 대시보드·이벤트 로그
- 파일 기반 작업의 입력 레코드 집계, 메타데이터 감시, 교체 시 자동 재실행
- 선택한 Redis 소스·타깃 DB의 키 수를 2초마다 조회
- 양쪽 keyspace notifications 자동 탐지, 활동 구독과 서버 설정 변경의 분리
- 위치를 옮길 수 있는 모니터·로그 패널과 좌측 하단 실행 이력 서랍
- 작업·작업공간의 복구 가능한 삭제와 로그 보존
- 전체 설정의 English/Korean 언어 선택과 System match 기본 테마·Dark 선택
- 연결 프로필별 삭제 옵션, 사용 중인 실행 보호와 기존 이력 보존
- 공식 RIOTX 배포 저장소를 통한 안정 버전 업데이트 안내

## 구조와 의존성

```text
backend/            FastAPI, SQLite, Redis 관측, RIOTX 실행
ui/                 React 화면과 프런트엔드 테스트
scripts/            RIOTX 업데이트, 데모 데이터 생성
scripts/deploy/     Docker/ECR/ECS 배포 도구
deploy/docker/      운영 Compose와 환경변수 예시
infra/ecr/          ECR Terraform 스택
infra/ecs/          ECS/EC2/EBS/ALB/IAM Terraform 스택
docs/               한국어 사용·배포·운영 문서
tests/              Python 단위·데모 통합 테스트
```

포함 RIOTX는 **2.0.0**, 최소 지원 기준은 **1.15.1**입니다. ZIP 체크섬을 고정하여 빌드하고 실제 버전을 시작 시 확인합니다. 업데이트 원본은 [redis/riotx-dist](https://github.com/redis/riotx-dist)입니다.

신규 sync·Pub/Sub·CDC 폼과 인증 호환 경로는 [RIOTX 2 기능 안내](docs/RIOTX_2_GUIDE_KO.md)를 확인하세요.

RIOTX 2.0의 옵션 변경과 검증 범위는 [업데이트 가이드](docs/UPGRADE_RIOTX_2_KO.md)를 확인하세요.

Python 3.12, JRE 21, SQLite WAL, React 19, Vite 6을 사용합니다. 소개에 나오는 **redis-py 6.4.0**은 Python Redis 클라이언트 버전이며 Redis 서버 버전과 별개입니다. Python 의존성은 `requirements.txt`, UI 의존성은 `ui/package-lock.json`, 런타임 정보는 `runtime.json`과 UI의 소개 메뉴에서 확인합니다.

## 검증

```sh
(cd ui && npm ci && npm run build && node --test tests/*.test.mjs)
docker compose build workbench
docker run --rm --entrypoint python \
  -v "$PWD:/src:ro" -w /src -e DATA_DIR=/tmp/workbench-tests \
  riotx-workbench:2.2.1 -m unittest discover -s tests -p 'test_*.py'
./scripts/deploy/validate.sh
```

검증 결과와 제한은 [검증 기록](docs/VALIDATION_KO.md)에 정리했습니다.

단위 테스트는 임시 저장소를 사용합니다. `tests/integration.py`는 실제 데모 데이터·알림 설정을 변경하고 실행을 취소하므로 독립된 테스트 배포에서만 실행하세요.

## 데이터 보존과 한계

연결 프로필·암호화 키·SQLite·로그·업로드 파일은 `/data`에 함께 보관합니다. 백업할 때 이 디렉터리 전체를 보존해야 합니다. 실행 중인 RIOTX는 컨테이너 재시작 후 자동으로 이어지지 않습니다. keyspace Pub/Sub는 유실될 수 있으며, 키 수 일치나 정상 프로세스 종료만으로 데이터 일치를 보장하지 않습니다.

단일 운영자를 위한 도구입니다. SQL·SpEL을 입력할 수 있으므로 신뢰하는 운영자에게만 접근을 허용하세요. 다중 사용자 RBAC나 고가용성 제어 서버는 제공하지 않습니다.

## 라이선스

RIOTX 자체는 [배포 원본의 라이선스](https://github.com/redis/riotx-dist/blob/main/LICENSE.md)를 따릅니다. 사본은 [RIOTX-LICENSE.md](RIOTX-LICENSE.md)에 있습니다. JRE·Python/JavaScript 패키지와 글꼴에는 각각의 라이선스가 적용됩니다. RIOTX의 사용 범위와 라이선스 조건은 배포 전에 확인하세요.
