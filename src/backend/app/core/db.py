"""DB 연결과 모델의 공통 부모(Base)."""

import logging
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import MetaData, create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings

# 제약 조건 이름을 규칙대로 붙인다. 이름이 고정돼야 나중에 마이그레이션으로 고치거나 지울 수 있다.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


logger = logging.getLogger(__name__)

# 화면 하나가 요청을 여러 개 동시에 보낸다. 연결을 새로 만드는 데 1초쯤 걸리므로 10개까지는 닫지 않고 다시 쓴다.
# 몰릴 때는 5개까지 더 연다. 공유 DB 한도가 100개라 백엔드 1개가 최대 15개만 쓰게 한다.
engine = create_engine(settings.database_url, pool_size=10, max_overflow=5)
SessionLocal = sessionmaker(bind=engine, autoflush=False)

WARM_CONNECTIONS = 5


def warm_pool() -> None:
    """서버가 켜질 때 DB 연결을 미리 만들어 첫 로그인·첫 화면이 기다리지 않게 한다. 실패해도 서버는 그대로 뜬다."""
    try:
        with ThreadPoolExecutor(WARM_CONNECTIONS) as pool:
            connections = list(pool.map(lambda _: engine.connect(), range(WARM_CONNECTIONS)))
        for connection in connections:
            connection.close()
    except Exception as exc:  # noqa: BLE001 - 미리 연결하지 못하면 첫 요청이 직접 연결한다
        logger.warning("DB 연결을 미리 만들지 못했습니다: %s", type(exc).__name__)
