"""환경 설정. 값은 프로젝트 최상위 폴더의 .env 에서 읽는다 (최상위 .env.example 참고)."""

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parents[1]


class Settings(BaseSettings):
    publish_fact_check: Literal["off", "required"] = "off"
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    # 예: postgresql+psycopg2://사용자:비밀번호@localhost:5432/adguard
    database_url: str

    # local(개발) 또는 production(운영). 개발용 시드는 production에서 실행되지 않는다.
    app_env: str = "local"

    # 로그인 세션 만료: 로그인 시점부터 고정 8시간 (요청해도 연장하지 않음, 팀 결정)
    session_hours: int = 8

    # 세션 쿠키를 HTTPS에서만 보낼지. 배포(HTTPS)에서는 true로 둔다.
    cookie_secure: bool = False

    # 요청을 허용할 프론트 주소 (CORS). .env에서는 JSON 배열로 쓴다: CORS_ORIGINS=["http://localhost:5173"]
    cors_origins: list[str] = ["http://localhost:5173"]

    # 백엔드 ↔ Agent 서비스 토큰 (Authorization: Bearer {AGENT_TOKEN}). 작업 요청을 보낼 때·첨부 URL에 서명할 때 쓰고,
    # 완료 통지·첨부 다운로드에서 받는다. 비어 있으면 모두 거절.
    agent_token: str = ""

    # 토큰을 바꾸는 동안에만 AGENT_TOKEN과 함께 받는 토큰. 보낼 때는 쓰지 않는다. 평소에는 비워 둔다.
    # 교체 절차: docs/백엔드/백엔드_검토흐름_Agent연동.md '서비스 토큰 교체'
    agent_token_extra: str = ""

    # ----- 검토 흐름·Agent 연동 (API 설계서 3장·6장·7장) -----
    # 백엔드 → Agent 작업 요청 주소. POST {AGENT_URL}/internal/v1/review-jobs
    agent_url: str = "http://localhost:9000"

    # 별도 테스트 백엔드 인스턴스에서만 켠다. 이 인스턴스의 최초 요청과 재시도는 모두 테스트 Agent로 간다.
    agent_test_mode: bool = False
    agent_test_url: str = ""

    # 작업 요청이 실패하면 같은 runId로 다시 보내기 전에 기다리는 시간(초). 모두 3번 보낸다.
    agent_send_retry_seconds: float = 1.0

    # 실행을 만든 뒤 이 시간 안에 완료 통지가 없으면 FAILED / RUN_TIMEOUT
    run_timeout_seconds: int = 180

    # 첨부 파일 저장 폴더 (git에 올리지 않음)
    attachment_dir: Path = BACKEND_DIR / "storage" / "attachments"

    # Agent가 첨부 파일을 내려받을 백엔드 주소 (서명 URL 앞부분)
    public_base_url: str = "http://localhost:8000"

    # ----- 자료실 법령 원문 (app/library/laws.py) -----
    # 법령 원문 파일이 있는 data 폴더. data_chunking/text_chunks.jsonl, document_registry.csv, document_status.csv를 읽는다
    law_data_dir: Path = PROJECT_ROOT / "data"

    # 백엔드를 켤 때 법령 파일 지문을 확인해 바뀌었으면 공유 DB 사본을 다시 넣는다
    law_auto_load: bool = True

    # ----- 사내 규칙 초안 (app/library/drafting.py). 법무가 의견을 보냈을 때 비슷한 사례가 있으면 OpenAI를 부른다. 키가 없으면 초안을 만들지 않는다 -----
    openai_api_key: str = ""
    openai_base_url: str = ""  # 프록시를 쓸 때만. 비우면 https://api.openai.com/v1
    rule_draft_model: str = "gpt-5.6-luna"  # 챗봇 추천과 같은 모델
    rule_draft_timeout_seconds: float = 60.0

    @property
    def accepted_agent_tokens(self) -> list[str]:
        """Agent에게서 받을 때 인정하는 토큰: AGENT_TOKEN과 AGENT_TOKEN_EXTRA 중 비어 있지 않은 것."""
        return [t for t in (self.agent_token, self.agent_token_extra) if t]


settings = Settings()
