# Windows에서 PostgreSQL 설치하기 (백엔드 로컬 DB)

백엔드를 내 컴퓨터에서 띄우려면 PostgreSQL 17과 `adguard` DB가 필요합니다. 이 문서는 Windows 기준으로 설치부터 백엔드 연결까지 설명합니다. macOS는 [백엔드 README](../../src/backend/README.md)를 보세요.

## 1. 설치

1. https://www.postgresql.org/download/windows/ 에서 **Download the installer**를 누르고 **17.x** 버전의 Windows x86-64 설치 파일을 받습니다.
2. 설치 프로그램을 실행하고 아래처럼 고릅니다. 나머지는 기본값 그대로 **Next**를 누르면 됩니다.

| 화면 | 선택 |
|---|---|
| Select Components | PostgreSQL Server, pgAdmin 4, Command Line Tools 체크 (Stack Builder는 꺼도 됨) |
| Password | `postgres` 계정 비밀번호를 정합니다. **잊지 않게 적어 두세요.** 3단계에서 `.env`에 넣습니다 |
| Port | `5432` 그대로 |
| Locale | Default locale 그대로 |

3. 마지막 화면에서 "Launch Stack Builder" 체크는 풀고 **Finish**를 누릅니다.

설치가 끝나면 PostgreSQL은 컴퓨터를 켤 때마다 자동으로 실행됩니다.

## 2. DB 만들기 (pgAdmin)

1. 시작 메뉴에서 **pgAdmin 4**를 엽니다.
2. 왼쪽 **Servers → PostgreSQL 17**을 누르고, 1단계에서 정한 비밀번호를 입력합니다.
3. **Databases**를 오른쪽 클릭 → **Create → Database...**
4. Database 칸에 `adguard`를 쓰고 **Save**를 누릅니다.

> 명령어로 하려면 시작 메뉴의 **SQL Shell (psql)**을 열고 Enter를 몇 번 누른 뒤 비밀번호를 입력하고 `CREATE DATABASE adguard;`를 실행해도 됩니다.

테스트용 DB(`adguard_test`)는 테스트를 처음 돌릴 때 자동으로 만들어지니 따로 만들지 않아도 됩니다.

## 3. `.env`에 주소 넣기

프로젝트 최상위 폴더의 `.env.example`을 같은 폴더에 `.env`로 복사하고, `DATABASE_URL`의 `비밀번호` 자리에 1단계에서 정한 비밀번호를 넣습니다.

```
DATABASE_URL=postgresql+psycopg2://postgres:내비밀번호@localhost:5432/adguard
```

비밀번호에 특수문자가 있으면 아래처럼 바꿔 적어야 합니다.

| 문자 | 바꿔 쓰기 |
|---|---|
| `@` | `%40` |
| `:` | `%3A` |
| `/` | `%2F` |
| `#` | `%23` |
| `%` | `%25` |

예: 비밀번호가 `pass@123`이면 `postgres:pass%40123@localhost...`

## 4. 연결 확인

`src/backend` 폴더에서 아래를 실행합니다. 오류 없이 끝나면 연결된 것입니다.

```
uv run alembic upgrade head
```

## 문제가 생기면

| 증상 | 원인과 해결 |
|---|---|
| `password authentication failed` | `.env`의 비밀번호가 틀렸습니다. 특수문자를 바꿔 썼는지도 확인하세요 |
| `UnicodeDecodeError: 'utf-8' codec can't decode` | 한국어 Windows에서 PostgreSQL의 오류 메시지가 깨져 나오는 것입니다. 대부분 비밀번호가 틀렸거나 `adguard` DB가 없을 때 생깁니다 |
| `Connection refused` / `could not connect` | PostgreSQL이 꺼져 있습니다. `Win + R` → `services.msc` → `postgresql-x64-17`을 오른쪽 클릭해 **시작**하세요 |
| `database "adguard" does not exist` | 2단계를 다시 하세요. 이름이 `adguard`(소문자)인지 확인하세요 |
| 설치 중 "포트 5432 사용 중" | 예전에 설치한 PostgreSQL이 남아 있습니다. 제어판에서 이전 버전을 지우거나, 다른 포트(예: 5433)를 쓰고 `.env` 주소의 `5432`도 같이 바꾸세요 |
