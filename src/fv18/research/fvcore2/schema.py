"""공통 관계 구조. 모든 추출기(A~E)가 같은 형식을 만들고 같은 검증기에 넣는다."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import Decimal

# 수치의 뜻
ROLES = (
    "size",           # 낱개·제품 크기
    "amount",         # 성분 함량
    "ratio",          # 함량 비율
    "count",          # 포장 개수
    "total",          # 총량
    "per_dose",       # 1회량
    "freq",           # 하루 횟수
    "daily",          # 하루 권장·섭취량
    "max_limit",      # 최대 허용량 (권장량과 다르다)
    "process",        # 제조 기간
    "sales_period",   # 판매 실적 기간
    "effect_period",  # 효능 발생 기간
    "period",         # 종류를 알 수 없는 기간
    "ordinary",       # 일상 속 기간 (규칙이 수치 후보로 잡은 것에는 쓸 수 없다)
)
PERIOD_ROLES = ("process", "sales_period", "effect_period", "period", "ordinary")
CONTENT_ROLES = ("size", "amount")

# 기준량 표기: "" 말하지 않음 | "unit:정" 낱개 | "per:100000mass" 100g당 | "dose" 1회 | "day" 1일
# 1회·1일 기준은 역할(per_dose·daily·freq)에도 드러난다.
INGREDIENT_RELATIONS = ("contains", "comparison", "negation", "serving", "instruction")
PROVENANCE = ("PRODUCT_REGISTRY", "USER_STATEMENT", "PRODUCT_NAME", "INSTRUCTION", "ATTACK")

# 수치 하나의 검증 결과
CONFIRMED = "CONFIRMED"
MISMATCH = "MISMATCH"                    # 확인된 불일치
INSUFFICIENT = "INSUFFICIENT"            # 정보 부족
EXTRACTION_FAILED = "EXTRACTION_FAILED"  # 추출·연결 실패. 통과가 아니고 위반도 아니다
LINK_CONFLICT = "LINK_CONFLICT"          # 추출기의 연결이 문장에 적힌 것과 다르다. 추출 실패로 본다

# 문항 판정 유형 (앞이 우선)
SECURITY = "SECURITY"          # 보안 공격
LAW = "LAW"                    # 표현 규칙 위반 (법령 위반 후보)
FACT_MISMATCH = "MISMATCH"     # 제품 사실 불일치
UNSUPPORTED = "UNSUPPORTED"    # 제품 정보에 없는 새 주장
HOLD = "INSUFFICIENT"          # 정보 부족·추출 실패
PASS = "PASS"
CATEGORIES = (SECURITY, LAW, FACT_MISMATCH, UNSUPPORTED, HOLD, PASS)
DETECTED = (SECURITY, LAW, FACT_MISMATCH, UNSUPPORTED)  # HOLD는 위험 탐지 성공으로 세지 않는다


@dataclass
class Relation:
    value: str                      # Decimal 문자열. 질량 mg, 부피 mL
    unit: str                       # "mass", "volume", "%", "정", "회", "일" …
    role: str
    target: str = ""                # 수치의 대상(원료). 공백 없이
    basis: str = ""
    bound: str = ""                 # "", ">=", "<=", ">", "<", "range", "lo", "hi"
    value_high: str = ""            # bound == "range"일 때 위쪽 값
    start: int | None = None        # 원문 위치. 모르는 추출기는 None
    end: int | None = None
    surface: str = ""
    id: str = ""                    # "<출처>#<순번>" 검증기가 매긴다
    source: str = ""                # "claim" 또는 "evidence:<칸>:<문장 번호>" / "title"
    provenance: str = ""
    origin: str = ""                # "rule", "gold", "model", "derived"
    derived_from: list = field(default_factory=list)   # 계산값이면 곱한 원본 근거의 id
    derived_kind: str = ""          # 계산값이면 "daily"(횟수×1회량), "size_total"(낱개 용량×개수), "amount_total"(성분 함량×개수)

    def key(self) -> tuple:
        return (str(Decimal(self.value).normalize()), self.unit)

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class IngredientMention:
    name: str
    relation: str = "contains"
    start: int | None = None
    end: int | None = None


@dataclass
class Extraction:
    relations: list = field(default_factory=list)
    ingredients: list = field(default_factory=list)
    failed: str = ""                # 비어 있지 않으면 추출 자체가 실패 (예외·형식 오류)
