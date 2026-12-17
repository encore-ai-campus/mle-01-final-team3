# 팀 공유 DB: GCP VM에 pgvector 띄우기

팀이 함께 쓰는 PostgreSQL 17 + pgvector DB를 GCP VM 한 대에 Docker로 띄우고, 팀원은 SSH 터널로 접속하는 방법입니다. 팀원 PC에는 Docker나 pgvector를 설치하지 않습니다.

> **상태:** 구현 완료(2026-12-07). 공유 DB에 색인을 적재했고, `.env`의 `DENSE_VECTOR_BACKEND=pgvector`로 켭니다. 기본값은 NumPy입니다. 결과·속도 비교는 [pgvector_연결_검증결과_2026-12-07.md](pgvector_연결_검증결과_2026-12-07.md)에 있습니다.

순서는 수업 자료 day78 **부록 01(GCP VM 준비)**과 같습니다. 이 문서는 프로젝트에서 달라지는 부분만 자세히 적고, 같은 부분은 부록의 절 번호를 적습니다.

## 왜 공유 DB인가

- 임베딩을 한 번만 적재하면 팀 전체가 같은 색인을 씁니다(지금은 사람마다 `embeddings.npy`를 따로 만들거나 받아야 함).
- PostgreSQL과 pgvector 버전이 이미지 태그로 고정되어 팀원 환경 차이가 없습니다.
- Windows에서 pgvector를 직접 빌드(Visual Studio Build Tools + `nmake`)하지 않아도 됩니다.

## 시작 전에 팀이 정할 것

| 항목 | 내용 | 결정 |
|---|---|---|
| VM 주인 | 누구의 GCP 계정에 만들지. 무료 등급은 결제 계정당 e2-micro 1대분이라, 그 계정에 수업용 `serving-vm`이 켜져 있으면 중지·삭제해야 합니다 | 백엔드 검토함·대시보드 담당 |
| 테스트 DB | 테스트는 `adguard_test`를 자동으로 만들어 씁니다. 공유 DB에서 두 명이 동시에 돌리면 데이터가 꼬이므로, 테스트를 CI에서만 돌릴지 사람마다 DB 이름을 나눌지 정합니다 | 미정 |
| 마이그레이션 담당 | `alembic upgrade`는 모두에게 적용됩니다. 누가 언제 실행할지 정합니다 | VM 주인 |
| 벡터 테이블 위치 | 백엔드 DB(`adguard`)에 둘지 에이전트 DB(`adguard_agent`)에 둘지 정합니다 | 에이전트 DB (`adguard_agent`) |

## 1~2. GCP 가입, 예산 알림, Compute Engine API

VM 주인만 합니다. 부록 01의 1~2절과 같습니다. 이미 한 계정이면 건너뜁니다.

## 3. VM 만들기

부록 01의 3절과 같은 화면에서 아래 값만 다르게 넣습니다.

| 설정 | 수업(serving-vm) | 프로젝트 |
|---|---|---|
| 이름 | `serving-vm` | `adguard-db` |
| 리전 | us-central1 | us-central1 그대로 (무료 등급 조건) |
| 머신 유형 | e2-micro | e2-micro |
| 부팅 디스크 | 표준 영구 디스크 30GB | 같음 |
| 네트워크 태그 | `serving-api` | 넣지 않음 |
| HTTP, HTTPS 트래픽 허용 | 선택하지 않음 | 선택하지 않음 |
| 외부 IP | 임시 | **고정 IP 예약** |

- **머신 유형:** 청크 약 2.4만 개 × 1024차원은 약 100MB라, e2-micro(1GB)에 스왑을 더하면 DB만 돌리기에는 충분합니다. 백엔드나 에이전트까지 이 VM에서 돌리려면 e2-small 이상이 필요하며 유료입니다(콘솔의 월별 예상 가격 확인).
- **고정 IP:** 임시 IP는 VM을 껐다 켜면 바뀌어 팀원 모두가 `~/.ssh/config`를 고쳐야 합니다. 네트워크 인터페이스의 외부 IPv4 주소 칸에서 "고정 외부 IP 주소 예약"을 고릅니다. VM에 붙어 있는 동안 요금은 임시 IP와 거의 같지만, VM을 삭제할 때 IP를 같이 해제하지 않으면 붙은 데 없이 남아 요금이 나옵니다.
- **리전:** us-central1은 한국에서 왕복 지연이 150ms 안팎입니다. 개발용으로는 괜찮습니다. 서울 리전은 무료 등급이 아닙니다.

## 4. 브라우저 SSH

비상용입니다. 부록 01의 4절과 같습니다.

## 5. 방화벽: 새 규칙을 만들지 않습니다

> ⚠️ **DB 포트 5432를 방화벽에서 열지 않습니다.** 인터넷 전체에 DB를 노출하면 무작위 비밀번호 대입 공격을 바로 받습니다.

기본 규칙 `default-allow-ssh`(tcp:22)만 있으면 됩니다. 팀원은 모두 SSH 터널(10절)로 DB에 접속합니다.

## 6. SSH 키와 접속 (팀원마다 한 번)

### 6-1. 각 팀원: 키 만들기

사용자 이름은 팀원마다 다르게 영문 소문자로 정합니다(아래 예시는 `minji`). `root`는 쓸 수 없습니다. 암호를 물으면 Enter를 두 번 누릅니다.

```powershell
ssh-keygen -t ed25519 -f $HOME/.ssh/adguard_db -C minji
```

```powershell
cat $HOME/.ssh/adguard_db.pub
```

출력된 `ssh-ed25519`로 시작하는 한 줄을 VM 주인에게 보냅니다. **개인 키 파일(`.pub`가 없는 파일)은 절대 보내지 않습니다.**

### 6-2. VM 주인: 공개 키 등록

Compute Engine > VM 인스턴스 > `adguard-db` > 수정 > SSH 키 > **항목 추가**에 팀원이 보낸 공개 키를 한 줄씩 붙여 넣고 저장합니다(부록 01의 6-2와 같은 화면). GCP가 공개 키 끝의 이름으로 VM에 사용자를 만듭니다.

팀원이 빠지면 그 사람의 키 줄을 지웁니다.

### 6-3. 각 팀원: SSH 설정 파일에 등록

VS Code 명령 팔레트에서 `Remote-SSH: Open SSH Configuration File...`을 열고 맨 아래에 붙여 넣습니다.

```text
Host adguard-db
    HostName <VM 고정 IP>
    User minji
    IdentityFile ~/.ssh/adguard_db
```

접속 확인:

```powershell
ssh adguard-db whoami
```

처음 접속할 때 호스트 지문을 기억할지 물으면 `yes`를 입력합니다. 자기 사용자 이름이 출력되면 됩니다.

## 7~8. 스왑 2GB, Docker 설치

VM 주인이 VM 터미널에서 한 번만 합니다. 부록 01의 7절(스왑 2GB)과 8절(8-1~8-3, Docker Engine과 compose 설치, docker 그룹 추가)을 그대로 따라 합니다.

## 9. pgvector 컨테이너 띄우기 (VM 주인, 한 번)

VM 터미널에서 실행합니다.

```bash
mkdir -p ~/adguard-db && cd ~/adguard-db
```

`~/adguard-db/.env` — 비밀번호는 길게 정하고, 팀원에게는 메신저 DM 같은 비공개 경로로만 전달합니다. 저장소에 올리지 않습니다.

```text
POSTGRES_PASSWORD=길고_복잡한_비밀번호
```

`~/adguard-db/compose.yml`

```yaml
services:
  db:
    image: pgvector/pgvector:pg17
    restart: unless-stopped
    environment:
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
      POSTGRES_DB: adguard
    ports:
      - "127.0.0.1:5432:5432"   # VM 안에서만 열림. 외부에 노출되지 않음
    volumes:
      - pgdata:/var/lib/postgresql/data
volumes:
  pgdata:
```

띄우고 확장을 켭니다.

```bash
docker compose up -d
docker compose exec db psql -U postgres -d adguard -c "CREATE EXTENSION IF NOT EXISTS vector;"
docker compose exec db psql -U postgres -d adguard -c "SELECT extversion FROM pg_extension WHERE extname='vector';"
```

버전 숫자가 출력되면 성공입니다.

- `ports`의 `127.0.0.1:`을 빼면 VM의 모든 네트워크에 열립니다. 꼭 붙여 둡니다.
- 데이터는 `pgdata` 볼륨에 남습니다. 컨테이너를 지우거나 VM을 재시작해도 사라지지 않습니다.
- `restart: unless-stopped` 덕분에 VM을 다시 켜면 DB도 자동으로 올라옵니다.
- `CREATE EXTENSION`은 DB마다 따로 해야 합니다. 테스트 DB처럼 자동으로 만들어지는 DB를 위해, 확장 생성은 나중에 alembic 마이그레이션에 넣습니다. 위 명령은 설치 확인용입니다.
- 이미지 버전을 고정하려면 Docker Hub의 `pgvector/pgvector` 태그 목록에서 `<pgvector 버전>-pg17` 형태의 태그를 확인해 씁니다.

## 9-1. Agent DB와 벡터 표 만들기 (VM 주인, 한 번)

Agent 전용 계정 `agent`, DB `adguard_agent`, pgvector 확장, 벡터 표 두 개를 [scripts/agent_db_pgvector_setup.sql](../../scripts/agent_db_pgvector_setup.sql) 하나로 만듭니다. 이 DB는 백엔드 alembic이 관리하지 않습니다(작업 큐 `review_jobs`도 Agent 코드가 직접 만듭니다).

내 PC의 프로젝트 최상위에서 파일을 VM으로 보냅니다.

```powershell
scp scripts/agent_db_pgvector_setup.sql adguard-db:~/adguard-db/
```

VM 터미널에서 실행합니다.

```bash
cd ~/adguard-db
docker compose exec -T db psql -U postgres < agent_db_pgvector_setup.sql
```

마지막에 pgvector 버전과, 표 두 개의 주인이 `agent`로 출력되면 성공입니다. 다시 실행해도 이미 있는 것은 건너뜁니다.

출력에 `CREATE ROLE`이 있을 때만(계정을 새로 만들었을 때만) 비밀번호를 정합니다. 입력해도 화면에 보이지 않습니다. 이미 있던 계정에 실행하면 비밀번호가 바뀌어, 그 계정을 쓰던 Agent가 접속하지 못합니다.

```bash
docker compose exec db psql -U postgres -c '\password agent'
```

| 표 | 내용 |
|---|---|
| `dense_index_versions` | 적재한 색인 버전과 그 `manifest.json`. 벡터를 다 넣은 뒤 마지막에 행을 넣으며, 행이 있는 버전만 검색에 씁니다 |
| `chunk_embeddings` | `(index_version, chunk_id)`당 벡터 하나(`vector(1024)`, 길이 1로 정규화). 청크 본문·문서 상태는 넣지 않고 지금처럼 파일에서 읽습니다 |

- 근사 인덱스(HNSW)는 만들지 않습니다. 2.4만 건은 전수 비교로도 충분히 빠르고, 결과가 NumPy 검색과 같습니다.
- 벡터가 정규화되어 있어 코사인 거리(`<=>`)와 내적(`<#>`)의 순위가 같습니다.

## 10. 팀원이 DB에 붙는 법 (각자 PC)

SSH 터널을 켭니다. 작업하는 동안 이 창은 열어 둡니다.

```powershell
ssh -N -L 5433:localhost:5432 adguard-db
```

프로젝트 최상위 `.env`의 주소를 바꿉니다. 내 PC에 PostgreSQL을 설치했다면 그쪽이 5432를 쓰므로 터널은 5433을 씁니다. 특수문자가 있는 비밀번호는 [로컬 설치 문서](../백엔드/백엔드_로컬DB_Windows설치.md) 3단계처럼 바꿔 적습니다.

```text
DATABASE_URL=postgresql+psycopg2://postgres:비밀번호@localhost:5433/adguard
```

연결 확인은 `src/backend` 폴더에서 실행합니다. 오류 없이 끝나면 됩니다. 단, 공유 DB에 마이그레이션이 적용되므로 담당자가 아니면 먼저 팀에 확인합니다.

```powershell
uv run alembic current
```

VS Code Remote-SSH로 `adguard-db`에 접속해 있는 동안에는 **Ports** 탭에서 5432를 포워딩해도 같은 효과입니다.

## 11. 운영 규칙

- **마이그레이션:** 정한 담당자만 `alembic upgrade`를 실행하거나, 실행 전에 팀에 공유합니다.
- **테스트 DB:** `DATABASE_URL`을 공유 DB로 바꾸면 테스트도 공유 DB의 `adguard_test`·`adguard_agent_test`를 씁니다. 테스트는 시작할 때 표를 지우므로 두 명이 동시에 돌리면 서로의 테스트가 깨집니다(실제 DB `adguard`·`adguard_agent`는 건드리지 않습니다). 내 PC의 PostgreSQL로 돌리려면 `TEST_DATABASE_URL`(백엔드 테스트)과 `AGENT_TEST_DATABASE_URL`(Agent 큐 테스트)을 환경 변수로 줍니다. 두 값은 `.env`에서는 읽지 않습니다.
- **Agent 작업 큐:** 공유 DB의 `adguard_agent`를 쓰면 작업 큐(`review_jobs`)도 팀이 함께 씁니다. 워커는 지정한 runId만 처리하므로 남의 작업을 가져가지 않지만, 남의 runId로 실행하면 완료 통지가 내 백엔드(`AGENT_BACKEND_BASE_URL`)로 가서 원래 백엔드는 실행 시간 초과가 됩니다.
- **백엔드 DB와 Agent DB는 세트로:** runId는 백엔드 DB가 `run_001`부터 뽑으므로, 로컬 백엔드 DB와 공유 Agent DB를 섞으면 다른 사람의 번호와 겹쳐 접수가 거절됩니다(12/7 `run_003`). 그래서 Agent 접수 서버·워커는 `DATABASE_URL`과 `AGENT_DATABASE_URL`이 다른 서버를 가리키면 시작하지 않습니다.
- **벡터 표 구조 변경:** alembic 밖이라 기록이 남지 않습니다. 바꿀 때는 9-1절 SQL을 함께 고치고 팀에 알립니다.
- **백업:** 색인 재적재 같은 큰 작업 전에 VM에서 백업합니다.
  ```bash
  cd ~/adguard-db && docker compose exec -T db pg_dump -U postgres adguard > backup_$(date +%Y%m%d).sql
  ```
- **VM 켜고 끄기:** 공유 DB라 끄면 팀 전체가 막힙니다. 끌 때는 팀에 알립니다. VM을 끄면 GCP 콘솔에서 중지합니다(부록 01의 10-1. '정지'가 아니라 '중지').
- **과정이 끝나면:** VM 삭제(부록 01의 10-2), 예약한 고정 IP 해제, 남은 스냅샷 삭제.

## 문제가 생기면

| 증상 | 원인과 해결 |
|---|---|
| `Permission denied (publickey)` | 공개 키가 VM에 등록되지 않았거나 `~/.ssh/config`의 `User`가 공개 키 끝의 이름과 다릅니다 |
| 터널 명령이 `bind: Address already in use` | 내 PC의 5433을 다른 프로그램이 쓰고 있습니다. 다른 포트(예: 5434)를 쓰고 `.env`도 같이 바꿉니다 |
| `Connection refused` (터널은 켜져 있음) | VM에서 컨테이너가 꺼져 있습니다. VM에서 `cd ~/adguard-db && docker compose ps`로 확인하고 `docker compose up -d` |
| `ssh: connect to host ... timed out` | VM이 중지되어 있거나 IP가 바뀌었습니다. 콘솔에서 상태와 외부 IP를 확인합니다 |
| `password authentication failed` | `.env`의 DB 비밀번호가 VM의 `POSTGRES_PASSWORD`와 다릅니다 |
| `extension "vector" is not available` | `pgvector/pgvector` 이미지가 아니라 일반 `postgres` 이미지로 띄웠습니다. `compose.yml`의 `image`를 확인합니다 |
