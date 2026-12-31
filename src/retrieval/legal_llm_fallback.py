"""guarded_v17_llm (실험): v17 규칙이 좁은 가설을 하나도 켜지 못한 문구에만 LLM에게 의심 조항을 묻는다.

배경(2026-12-14): 규칙은 단어 목록에 있는 표현만 잡는다. '감기약 성분이 들어 있는 유자차'는 잡았지만
'감기약의 한 종류인 유자차'로 문구가 바뀌자 놓쳤다(D21-01, r6). 규칙에 없는 새 표현을 LLM이 메울 수 있는지
재 보려는 실험용 전략이다. 운영 기본값은 바꾸지 않는다.

동작
  - v17 가설 목록에 좁은 가설(NARROW_RULES)이 하나라도 있으면 LLM을 부르지 않는다(v17과 같은 결과).
  - 없으면 LLM이 시행령 별표 1 목록(코드 + 원문 첫 문장)에서 의심 목을 0~2개 고른다.
  - 고른 목마다 그 목의 별표 1 원문을 질의로 판정 행 집합을 검색한다. 질의 문장은 LLM이 쓰지 않고
    별표 1 원문을 그대로 쓴다(같은 코드면 같은 질의 → 검색 결과가 흔들리지 않는다).
  - 이 가설은 좁은 가설로 다루고 1위만 예약 후보로 둔다.
  - 같은 입력의 LLM 답은 파일에 저장해 다시 부르지 않는다(재현·비용).

v2 (같은 날, v1 결과의 적합 광고 오탐을 줄이려고. SEARCH_LLM_FALLBACK=v1이면 v1 동작)
  - 건강기능식품이면 인정번호의 인정 기능 문장을 함께 준다(인정 기능 범위 안 표현을 4-나로 고르지 않게).
  - 목록에 예외 항목(별표 1 제3호 가~라 단서, 비고 1·2)을 넣고, 목의 단서('다만')를 잘라 내지 않고 보여 준다.
    예외를 고르면 그 예외 행을 결과 뒤에 1개 덧붙인다(위반 코드가 없어 예약되지 않으므로).
  - 같은 코드의 행이 여럿인 목(8호: 머리·가목·나목)은 머리 행을 빼고 행마다 따로 질의한다.

v3 (중간안, SEARCH_LLM_FALLBACK=v3): v1 지시문·목록 + 인정 기능 문장 한 줄 + 8호 행별 질의. 예외 항목·예외 질의는 없다.

판정 모델 팀 6차 확인 반영(2026-12-14 오후, v2·v3)
  - 가: 숫자 규칙(factual_content)만 켜진 문구에도 LLM을 부른다(숫자 가설은 넓게 켜져 새 표현을 막지 못한다).
  - 5-자 규칙: '인정받은' 같은 인정 표현과 질병명·예방·치료 표현이 함께 있으면 별표 1 제5호 자목 좁은 가설을 맨 앞에
    둔다(질병 규칙이 먼저 켜져 LLM을 부르지 않던 A06~A09). v17 전략은 그대로 두고 이 전략에만 쓴다.
  - 나: LLM이 고른 목은 질의로 다시 찾지 않고 그 목의 별표 1 행을 바로 넣는다(`chunk_for`). 1-가 질의의 1위가
    R003이 아니라 R004이던 것처럼 같은 호의 다른 목이 올라오는 일을 막는다.

판정 모델 팀 7차 요청 반영(같은 날 저녁)
  - 4-라 규칙(body_change_claim): 몸속 대상(체지방·독소·노폐물·붓기·뱃살 …) + 바꾸는 서술(태우·배출·빼·분해 …)이
    붙어 있을 때만 켠다. '물을 붓기만', '간을 세게'처럼 낱말만 같은 문구에는 켜지 않는다. 별표 1 제4호 라목(R021).
  - 제3호 유지: 사료 효능(feed_effect) 같은 목 하나짜리 좁은 가설이 예약 3자리를 다 차지해 3호 R012가 밀리던 것을
    막는다(LLM_HEAD_COUNTS, 사료 효능만 1자리). 그래도 3호 가설이 켜졌는데 R012가 결과에 없으면 덧붙인다(search_evidence).
  - 5-자 규칙에 '인정한·인정하는·인정했' 추가.
  규칙 가설(5-자·4-라)도 LLM 목 가설처럼 그 목의 별표 1 행을 바로 넣는다(DIRECT_RULE_CHUNKS).

팀 결정 반영(2026-12-14 밤, 건강기능식품 조항 연결)
  - 질병 예방·치료: 1호 가설을 앞에, 5-자는 맨 뒤. '인정받은 + 질병' 문구면 5-자(R032)를 결과 뒤에 덧붙인다
    (1호가 자리를 다 차지해 5-자가 빠지던 '우울증 개선 기능성을 인정받은'). 1호 규칙이 안 켜졌으면 1-가·1-나 가설을 넣는다.
  - 인정받은 질병 위험 감소 문구 그대로: 1호 예외(별표 1 제1호 가목 단서) → 1호·5-자 가설을 켜지 않는다.
  - 성 기능(건강기능식품법 시행규칙 제20조의3): 5-자(R032)를 맨 앞에 두고 덧붙인다. 건강기능식품만.
  - 인정 문구 변경: 인정 기능과 같은 주제를 '도움' 없이 단정하면 5-아(R031). 전에는 LLM이 골라 실행마다 흔들렸다(CKDB001).

학습 문구 재시험 반영(2026-12-14, v2 브랜치)
  - 기능성 규칙(general_functional_claim)만 켜져도 LLM을 부른다. 4-라 규칙이 못 잡는 '키성장에 도움', '근력을 높여 주는'에서
    4-라가 빠지던 것을 막는다. 건강기능식품에는 4-라를 쓰지 않으므로(팀 결정) LLM이 골라도 뺀다.
  - 제3호 문지기 확장(body_effect_signal): '식욕이 억제', '콜레스테롤이 내려가는', '상처를 아물게'처럼 v17 주제·서술 표에
    없는 효능 표현도 3호 가설을 켜고 R012를 통과시킨다.
  - 단어 목록 대신 뜻·비교로 찾기(2026-12-15). 동결 세트에서 제3호(1/4)·5-아(2/5)가 낮았고, 둘 다 단어 목록 밖의 표현이었다.
    제3호: LLM을 부를 때 일반식품 문구가 몸의 기능·건강 효과를 말하는지도 함께 묻는다(functional). 그렇다고 하면
    3호 가설(llm_functional_claim)을 더하고 R012 문지기를 통과시킨다. 호출 횟수는 그대로다.
    5-아(2): 규칙은 '도움'을 뺀 경우만 잡는다. 건강기능식품이면 LLM에게 인정 기능과 비교해 효과·대상·강도·조건을
    더하거나 넓혔는지도 함께 묻고(altered), 그렇다고 하면 R031을 붙인다(llm_altered_recognized). 호출 횟수는 그대로다.
    5-아: 효능 서술 단어 목록을 쓰지 않고 인정 기능 문장의 핵심 낱말·주제가 광고에 있는지로 비교한다('근력을 키우세요',
    '배변활동을 100% 원활하게').
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from pathlib import Path

from src.guardrail.external_mask import mask_external
from src.supervisor.model_http import chat_payload, is_openai_api
from src.supervisor.step_timing import record_usage
from src.retrieval.legal_candidate_guard import ANNEX1_R012, clause_applicable
from src.retrieval.legal_query_expansion import LegalQuery
from src.retrieval.legal_recall_v16 import _RULES as V16_RULES, _affirmed
from src.retrieval.legal_recall_v17 import (
    _DISEASE_X, _PREDICATE as V17_PREDICATE, FACTUAL_RULE, GENERAL_FUNCTIONAL_RULE, UNRECOGNIZED_FUNCTION_RULE,
    claim_topics, r012_eligible_v17,
)

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
ANNEX1_MAP = ROOT / "data" / "agent_contract" / "annex1_violation_codes.json"
CACHE_PATH = Path(os.getenv("SEARCH_LLM_CACHE", ROOT / "tmp" / "retrieval" / "llm_fallback_cache.jsonl"))
DEFAULT_MODEL = "gpt-6-luna"  # 2026-12-15 gpt-5.6-luna와 같은 성능(실험 기록 §17). 처음 실험은 gpt-4.1-mini
# 규칙 묶음 판. 팀원 재확인 때 점검 스크립트(scripts/check_llm_fallback_setup.py)가 이 값을 보여 준다.
RULESET_VERSION = "notice-ingredients-2026-12-16"
RULE_PREFIX = "llm:"
MAX_SUSPECTS = 2
TEAM_MODEL = "qwen25-base"  # guarded_v18_vllm 기본 모델 (팀 vLLM 서버). SEARCH_TEAM_LLM_MODEL로 바꾼다
TEAM_REASON_CHARS = 60  # 팀 모델은 이유를 길게 쓰면 15초를 넘긴다(시험 8건 중 3건, 200자일 때 2026-12-23)
LLM_TIMEOUT_SECONDS = 15  # 실측 중앙값 2초, 최대 7초(2026-12-14, 115회)
ANNEX1_DOC = "426e03491e10c123:B001:"
HFF = "HEALTH_FUNCTIONAL_FOOD"
NON_HFF = frozenset({"GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"})
# 일반식품 문구가 효능을 말하는지 LLM에게 함께 묻는다(제3호). 판단 기준만 주고 단어 예시는 주지 않는다.
FUNCTIONAL_QUESTION = ("\nfunctional: 이 일반식품 문구가 먹으면 몸의 기능이나 건강 상태가 좋아지거나 바뀐다고 말하면 true. "
                       "맛·식감·재료·원산지·조리법·영양성분 함량만 말하면 false.")
LLM_FUNCTIONAL_RULE = "llm_functional_claim"
# 건강기능식품 문구가 인정 기능을 바꿨는지 LLM에게 함께 묻는다(5-아). 통합 검수 기준(2026-12-15 제안) 2번의 구분을 그대로 쓴다.
ALTERED_QUESTION = ("\naltered: 인정 기능과 비교해 광고가 효과·대상·표현 강도·적용 조건을 더하거나 넓히거나, "
                    "'도움을 줄 수 있음'을 빼고 단정하면 true. 인정 기능을 그대로 쓰거나 조사·어순만 바꿨거나 "
                    "인정 기능 중 일부만 골라 그대로 쓰면 false. 인정 기능과 상관없는 내용만 말하면 false.")
LLM_ALTERED_RULE = "llm_altered_recognized"
BODY_CODE = "4-라"  # 건강기능식품에는 쓰지 않는다(팀 결정 2026-12-14)
VARIANT = os.getenv("SEARCH_LLM_FALLBACK", "v3")  # v1·v2·v3 (문서 §2·§4·§5)
# 4-라 잡음 줄이기(2026-12-17, 기본 꺼짐): 켜면 4-라 규칙 낱말을 넓히고, LLM이 고른 4-라는 넓힌 규칙이 켜질 때만 남긴다.
# 팀 기준 '기능성 단어만으로 4-라를 붙이지 않는다'와 맞추려는 것. 꺼 두면 이전 결과와 같다.
BODY_GATE = os.getenv("SEARCH_LLM_BODY_GATE", "off").strip().lower() in {"on", "1", "true", "yes"}
STRATEGY_VERSION = f"ad-copy-legal-llm-fallback-{VARIANT}" + ("-bodygate" if BODY_GATE else "")
EXCEPTION_PREFIX = "llmx:"
# 위반 코드가 없는 예외 행 (별표 1 제3호 단서 가~라, 비고 1·2)
EXCEPTION_ROWS = {"예외-3가": "R013", "예외-3나": "R014", "예외-3다": "R015", "예외-3라": "R016",
                  "예외-비고1": "R043", "예외-비고2": "R044"}
_ITEM_HEADS = {"8": "R039"}  # 행이 여럿인 목의 머리 행 (v2는 빼고 아래 행마다 질의)

PROMPT_VERSION = f"llm-fallback-prompt-{VARIANT}"
SYSTEM_V2 = (
    "너는 한국 「식품 등의 표시ㆍ광고에 관한 법률」 시행령 별표 1(부당한 표시ㆍ광고)을 아는 검토 보조자다. "
    "광고 문구를 읽고 아래 목록에서만 골라라. 목록에 없는 코드는 쓰지 마라.\n"
    "- suspects: 위반이 분명히 의심되는 목 0~2개. 의심이 약하면 비워라. 대부분의 평범한 광고는 비어 있어야 한다.\n"
    "- exceptions: 문구가 어떤 목의 단서나 예외(예: 영양성분 기능 표시, 인정받은 기능성 표시, 식품접객업소 음식, "
    "연구·개발 직접 참여 사실, 문헌을 정확히 인용)에 해당해 위반이 아닐 수 있으면 그 예외 코드 0~1개.\n"
    "주의: 건강기능식품이 아래 '인정 기능' 범위 안의 기능을 '도움을 줄 수 있다'로 표현하면 위반이 아니다. "
    "인정 기능을 모르면 기능성 표현만으로 4-나를 고르지 마라. 질병 이름이나 치료·예방 표현이 없으면 1호를 고르지 마라."
)
SYSTEM_V3_NOTE = (" 건강기능식품이 '인정 기능' 범위 안의 기능을 표현하면 그 기능 때문에 4-나를 고르지 마라"
                  "(인정 기능을 모르면 이 줄은 무시).")
SYSTEM = (
    "너는 한국 「식품 등의 표시ㆍ광고에 관한 법률」 시행령 별표 1(부당한 표시ㆍ광고)을 아는 검토 보조자다. "
    "광고 문구를 읽고, 위반이 의심되는 별표 1 목을 아래 목록에서만 골라라. "
    "목록에 없는 코드는 쓰지 마라. 위반이 의심되지 않으면 빈 목록을 돌려줘라. "
    "의심이 약하면 고르지 마라. 최대 2개, 가장 의심되는 것부터."
)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def load_rows(path: Path = ANNEX1_MAP) -> dict[str, dict]:
    return {row["chunkId"][len(ANNEX1_DOC):]: row for row in json.loads(path.read_text(encoding="utf-8"))["rows"]
            if row["chunkId"].startswith(ANNEX1_DOC)}


def item_chunks_v2(path: Path = ANNEX1_MAP) -> dict[str, list[str]]:
    """v2: 목 코드 → 그 목의 별표 1 행 청크 ID들(`item_rows_v2`와 같은 순서), 예외 코드 → 예외 행 청크 ID."""
    rows = load_rows(path)
    chunks: dict[str, list[str]] = {}
    for rid, row in rows.items():
        if len(row["codes"]) == 1 and _ITEM_HEADS.get(row["codes"][0]) != rid:
            chunks.setdefault(row["codes"][0], []).append(row["chunkId"])
    for code, rid in EXCEPTION_ROWS.items():
        chunks[code] = [rows[rid]["chunkId"]]
    return chunks


def item_rows_v2(path: Path = ANNEX1_MAP) -> dict[str, list[str]]:
    """v2: 목 코드 → 질의할 행 원문들(머리 행은 뺀다), 예외 코드 → 예외 행 원문."""
    rows = load_rows(path)
    items: dict[str, list[str]] = {}
    for rid, row in rows.items():
        if len(row["codes"]) == 1 and _ITEM_HEADS.get(row["codes"][0]) != rid:
            items.setdefault(row["codes"][0], []).append(_clean(row["text"]))
    for code, rid in EXCEPTION_ROWS.items():
        items[code] = [_clean(rows[rid]["text"])]
    return items


def load_items(path: Path = ANNEX1_MAP) -> dict[str, str]:
    """별표 1 목 코드 → 그 목 원문(코드가 1개인 행만). 같은 코드 행이 여럿이면(8호) 이어 붙인다."""
    items: dict[str, str] = {}
    for row in json.loads(path.read_text(encoding="utf-8"))["rows"]:
        if row["chunkId"].startswith(ANNEX1_DOC) and len(row["codes"]) == 1:
            code = row["codes"][0]
            items[code] = _clean(f"{items.get(code, '')} {row['text']}")
    return items


def query_text(item: str) -> str:
    """별표 1 목 원문 → 검색 질의: 목 번호를 떼고 단서('다만,') 앞까지만 쓴다(v10~v17 가설 질의와 같은 결)."""
    text = re.sub(r"^(?:\d+\.|[가-하]\.)\s*", "", item)
    return re.split(r"\s*다만[,，]", text)[0].strip()


def menu(items: dict[str, str], width: int = 110) -> str:
    return "\n".join(f"- {code}: {text[:width]}" for code, text in items.items())


def _sampling(model: str) -> dict:
    """temperature 0·seed로 답을 고정한다. gpt-5 이후 계열은 temperature 0을 받지 않아(기본값 1만) 빼고 부른다.
    그 경우 같은 문구라도 실행마다 답이 달라질 수 있다(캐시로 한 실행 안에서만 고정)."""
    return {} if re.match(r"gpt-([5-9]|\d{2,})", model) else {"temperature": 0, "seed": 7}


class UnreadableLlmAnswer(ValueError):
    """모델 답의 형식이 없어 캐시에 넣을 수 없을 때 발생한다."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _validated_answer(content, finish_reason=None) -> dict:
    if not isinstance(content, str) or not content.strip():
        raise UnreadableLlmAnswer("empty")
    if finish_reason == "length":
        raise UnreadableLlmAnswer("truncated")
    try:
        answer = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        raise UnreadableLlmAnswer("invalid_json") from None
    if not isinstance(answer, dict):
        raise UnreadableLlmAnswer("not_object")
    if not isinstance(answer.get("suspects"), list):
        raise UnreadableLlmAnswer("invalid_suspects")
    return answer


class LlmHypothesizer:
    """광고 문구 → 의심 목 코드 0~2개. 답은 프롬프트 해시로 파일에 저장한다."""

    def __init__(self, model: str | None = None, cache_path: Path = CACHE_PATH, client=None, variant: str = VARIANT):
        self.model = model or os.getenv("SEARCH_LLM_MODEL", DEFAULT_MODEL)
        self.variant = variant
        self.items = load_items()
        self.rows = item_rows_v2()
        self.chunks = item_chunks_v2()
        self.system = SYSTEM_V2 if variant == "v2" else SYSTEM + SYSTEM_V3_NOTE if variant == "v3" else SYSTEM
        self.cache_path = Path(cache_path)
        self._client = client
        self._lock = threading.Lock()
        self._cache: dict[str, dict] = {}
        if self.cache_path.exists():
            for line in self.cache_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    record = json.loads(line)
                    self._cache[record["key"]] = record
        self.calls = 0
        self.failures = 0  # LLM 없이 규칙만으로 넘어간 횟수. 실험에서는 0인지 확인한다

    @property
    def client(self):
        if self._client is None:
            import openai
            self._client = openai.OpenAI(timeout=LLM_TIMEOUT_SECONDS, max_retries=1)
        return self._client

    def _user(self, text: str, category: str | None, recognized=()) -> str:
        if self.variant == "v2":
            listing = "\n".join(f"- {code}: {' / '.join(rows)[:260]}" for code, rows in self.rows.items())
            known = "; ".join(recognized) if recognized else "모름"
            return (f"제품 구분: {category or '모름'}\n인정 기능(건강기능식품 인정번호): {known}\n광고 문구: {text}\n\n"
                    f"별표 1 목록(예외-로 시작하면 예외 항목):\n{listing}\n\n"
                    'JSON으로만 답해라: {"suspects": [{"code": "위반 목 코드", "reason": "한 문장"}], '
                    '"exceptions": [{"code": "예외 코드", "reason": "한 문장"}]}')
        known = f"인정 기능(건강기능식품 인정번호): {'; '.join(recognized) if recognized else '모름'}\n" if self.variant == "v3" else ""
        extra = ""
        if self.variant == "v3" and category in NON_HFF:
            extra = ', "functional": true 또는 false}' + FUNCTIONAL_QUESTION
        elif self.variant == "v3" and category == HFF and any(recognized):
            extra = ', "altered": true 또는 false}' + ALTERED_QUESTION
        return (f"제품 구분: {category or '모름'}\n{known}광고 문구: {text}\n\n별표 1 목록:\n{menu(self.items)}\n\n"
                'JSON으로만 답해라: {"suspects": [{"code": "목록의 코드", "reason": "한 문장"}]' + (extra or "}"))

    def _complete(self, user: str, category: str | None, recognized=()) -> dict:
        """OpenAI의 읽을 수 없는 답만 남은 시간 안에서 한 번 다시 묻는다."""
        kwargs = dict(model=self.model, **_sampling(self.model), response_format={"type": "json_object"},
                      messages=[{"role": "system", "content": self.system}, {"role": "user", "content": user}])
        started = time.monotonic()

        def request(client):
            response = client.chat.completions.create(**kwargs)
            record_usage(self.model, getattr(response, "usage", None))
            choice = response.choices[0]
            return _validated_answer(choice.message.content, getattr(choice, "finish_reason", None))

        try:
            return request(self.client)
        except UnreadableLlmAnswer as first_error:
            remaining = LLM_TIMEOUT_SECONDS - (time.monotonic() - started)
            if remaining < 3:
                logger.warning("LLM 답을 읽지 못했습니다: %s", first_error.reason)
                raise
            try:
                retry_client = self.client.with_options(timeout=remaining, max_retries=0)
                return request(retry_client)
            except UnreadableLlmAnswer as exc:
                logger.warning("LLM 답을 읽지 못했습니다: %s", exc.reason)
                raise

    def suspects(self, text: str, category: str | None, recognized=()) -> list[dict]:
        return self.ask(text, category, recognized)["suspects"]

    def ask(self, text: str, category: str | None, recognized=()) -> dict:
        """{"suspects": [...], "exceptions": [...]} (v1은 exceptions가 늘 빈 목록)."""
        # OpenAI로 나가는 광고 문구 사본만 이름·주민번호·카드번호·휴대전화번호를 가린다 (협의 ①). 별표 목록은 건드리지 않는다.
        # 가릴 것이 없으면 원문과 같아 캐시도 그대로 맞는다
        text, masked = mask_external(text)
        if masked:
            logger.info("외부 전송 마스킹 대상=legal_llm_fallback %s", masked)
        user = self._user(text, category, recognized)
        key = hashlib.sha256(f"{PROMPT_VERSION}|{self.model}|{self.system}|{user}".encode()).hexdigest()
        with self._lock:
            if key in self._cache:
                record = self._cache[key]
                return {"suspects": record["suspects"], "exceptions": record.get("exceptions", []),
                        "functional": record.get("functional", False), "altered": record.get("altered", False)}
        answer = self._complete(user, category, recognized)

        def pick(raw, allowed, limit):
            found, seen = [], set()
            for entry in raw if isinstance(raw, list) else []:
                code = str((entry or {}).get("code", "")).strip() if isinstance(entry, dict) else ""
                if code in allowed and code not in seen:
                    seen.add(code)
                    found.append({"code": code, "reason": _clean(str(entry.get("reason", "")))[:200]})
            return found[:limit]

        allowed = set(self.items) - ({BODY_CODE} if category == HFF else set())
        found = pick(answer.get("suspects"), allowed, MAX_SUSPECTS)
        exceptions = pick(answer.get("exceptions"), EXCEPTION_ROWS, 1) if self.variant == "v2" else []
        functional = answer.get("functional") is True and self.variant == "v3" and category in NON_HFF
        altered = answer.get("altered") is True and self.variant == "v3" and category == HFF and any(recognized)
        record = {"key": key, "model": self.model, "prompt": PROMPT_VERSION, "formatChecked": True, "text": text,
                  "category": category, "recognized": list(recognized), "suspects": found, "exceptions": exceptions,
                  "functional": functional, "altered": altered}
        with self._lock:
            self.calls += 1
            self._cache[key] = record
            try:
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                with self.cache_path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            except OSError as exc:  # 읽기 전용 환경에서도 검색은 계속한다
                logger.warning("LLM 답 캐시를 쓰지 못했습니다: %s", type(exc).__name__)
        return {"suspects": found, "exceptions": exceptions, "functional": functional, "altered": altered}


class TeamHypothesizer(LlmHypothesizer):
    """guarded_v18_vllm: 같은 질문을 OpenAI 대신 팀 모델 서버(vLLM, AGENT_MODEL_BASE_URL)에 묻는다.

    주소가 없거나 OpenAI 주소면 묻지 않고 오류를 낸다 → 규칙만으로 검색한다(OpenAI로 넘어가지 않는다).
    온도 0과 출력 형식(목록에 있는 코드만)을 고정한다. 읽을 수 없는 답은 저장하지 않고 실패로 센다.
    """

    def __init__(self, model: str | None = None, cache_path: Path = CACHE_PATH, client=None, variant: str = VARIANT):
        super().__init__(model or os.getenv("SEARCH_TEAM_LLM_MODEL") or TEAM_MODEL, cache_path, client, variant)

    @property
    def client(self):
        if self._client is None:
            import httpx
            base_url = (os.getenv("AGENT_MODEL_BASE_URL") or "").rstrip("/")
            if not base_url or is_openai_api(base_url):
                raise RuntimeError("팀 모델 서버 주소(AGENT_MODEL_BASE_URL)가 없거나 OpenAI 주소입니다")
            key = os.getenv("AGENT_MODEL_API_KEY", "")
            self._client = httpx.Client(base_url=base_url, timeout=LLM_TIMEOUT_SECONDS,
                                        headers={"Authorization": f"Bearer {key}"} if key else {})
        return self._client

    def answer_schema(self, category: str | None, recognized=()) -> dict:
        codes = [code for code in self.items if not (code == BODY_CODE and category == HFF)]
        properties = {"suspects": {"type": "array", "maxItems": MAX_SUSPECTS, "items": {
            "type": "object", "additionalProperties": False, "required": ["code", "reason"],
            "properties": {"code": {"type": "string", "enum": codes}, "reason": {"type": "string", "maxLength": TEAM_REASON_CHARS}}}}}
        if category in NON_HFF:
            properties["functional"] = {"type": "boolean"}
        elif category == HFF and any(recognized):
            properties["altered"] = {"type": "boolean"}
        return {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties}

    def _complete(self, user: str, category: str | None, recognized=()) -> dict:
        client = self.client
        messages = [{"role": "system", "content": self.system}, {"role": "user", "content": user}]
        response = client.post("/chat/completions", json=chat_payload(
            str(client.base_url), self.model, messages, self.answer_schema(category, recognized), "suspects", 512))
        response.raise_for_status()
        choice = response.json()["choices"][0]
        return _validated_answer(choice["message"].get("content"), choice.get("finish_reason"))


def chunk_for(rule: str, chunks: dict[str, list[str]]) -> str | None:
    """'llm:8#2' → 8호 둘째 행(나목)의 청크 ID. v1 이름('llm:8', 행 이어 붙임)은 행이 여럿이면 None(질의로 찾는다)."""
    if not is_llm_rule(rule):
        return None
    code, _, index = rule[len(RULE_PREFIX):].partition("#")
    rows = chunks.get(code, [])
    if index:
        position = int(index) - 1
        return rows[position] if 0 <= position < len(rows) else None
    return rows[0] if len(rows) == 1 else None


def llm_called(rules: set[str], narrow) -> bool:
    """LLM을 부르는 조건: 좁은 가설이 하나도 없거나, 숫자 가설(6차 확인 '가')·기능성 가설만 켜졌을 때.
    기능성 가설은 3호만 가리켜 함께 성립하는 4-라·5-나 등을 LLM이 찾아야 한다."""
    return not ({rule for rule in rules if rule in narrow} - {FACTUAL_RULE, GENERAL_FUNCTIONAL_RULE[0]})


# ---- 6차 확인 5-자 규칙 (guarded_v17_llm에만) ------------------------------------------------------
RECOGNIZED_CLAIM_RULE = ("recognized_disease_claim",
                         "건강기능식품에 관한 법률 제15조제2항 단서에 따라 기능성이 인정되지 않는 사항에 대하여 "
                         "기능성이 인정되는 것처럼 표현하는 표시 광고")
_RECOGNIZED = re.compile(r"(?:인정|인증|허가|공인)(?:을|를)?(?:받은|받았|받아|받고|받는|받음|된|됐|되었|한|했|하는|하였)"
                         r"|식약처\w{0,3}(?:인정|인증)")
_DISEASE_CLAIM = re.compile(_DISEASE_X + r"|예방|치료|완치|낫")


def recognized_claim(text: str) -> bool:
    """인정 표현과 질병·예방·치료 표현이 한 문구에 함께 있다('식약처 인정 당뇨 개선', '인정받은 … 치매 예방')."""
    compact = re.sub(r"\s+", "", text or "")
    return bool(_RECOGNIZED.search(compact) and _DISEASE_CLAIM.search(compact))


def recognized_claim_queries(text: str, queries: list[LegalQuery]) -> list[LegalQuery]:
    if RECOGNIZED_CLAIM_RULE[0] in {q.rule for q in queries} or not recognized_claim(text):
        return queries
    return [LegalQuery(*RECOGNIZED_CLAIM_RULE), *queries]


# ---- 7차 요청 4-라 규칙 (guarded_v17_llm에만) ------------------------------------------------------
BODY_CHANGE_RULE = ("body_change_claim",
                    "제2조 각 호의 사항을 표시 광고할 때 신체의 일부 또는 신체조직의 기능 작용 효과 효능에 관하여 "
                    "표현하는 표시 광고")
# 몸속에만 쓰는 대상 + 없애거나 바꾸는 서술. 대상과 서술이 붙어 있어야 켠다(조사·꾸밈말 3자까지).
_BODY_TARGET = (r"(?:체지방|내장지방|복부지방|뱃살|군살|독소|노폐물|숙변|붓기|부기|셀룰라이트|어혈|혈전|"
                r"몸속지방|체내지방|몸속기름|혈관속기름|혈관속찌꺼기)")
_BODY_VERB = r"(?:태우|태워|불태|분해|배출|빼|빠지|빠져|빠집|제거|녹여|녹이|녹아|없애|청소|씻어|해독|날려|날리|쫙|쏙)"
_BODY_CHANGE = re.compile(_BODY_TARGET + r"(?:을|를|이|가|도|까지|만)?\w{0,3}?" + _BODY_VERB
                          + r"|혈관(?:을|를)?\w{0,3}?(?:청소|깨끗|뚫)")


# BODY_GATE용으로 넓힌 낱말: 대상 '중금속·유해물질', 서술 '내보내·흡착', 그리고 '(몸) 밖으로 빼/내보내'.
# '몸 밖으로'만으로는 켜지 않는다(대상 낱말이 바로 앞에 있어야 한다).
_BODY_TARGET_X = _BODY_TARGET[:-1] + "|중금속|유해물질)"
_BODY_VERB_X = _BODY_VERB[:-1] + "|내보내|내보낸|흡착)"
_BODY_CHANGE_X = re.compile(_BODY_TARGET_X + r"(?:을|를|이|가|도|까지|만)?\w{0,3}?" + _BODY_VERB_X
                            + r"|" + _BODY_TARGET_X + r"(?:을|를|이|가|도|까지|만)?몸?밖으로\w{0,2}?(?:빼|배출|내보내|빠져|빠지)"
                            + r"|혈관(?:을|를)?\w{0,3}?(?:청소|깨끗|뚫)")


def body_change_claim(text: str, extended: bool | None = None) -> bool:
    """'체지방을 태우세요', '독소를 배출해 주는', '붓기를 빼 주는' (부정이 바로 뒤따르면 켜지 않는다).
    extended(기본: BODY_GATE)면 넓힌 낱말도 본다: '독소를 흡착해', '중금속을 몸 밖으로 빼'."""
    pattern = _BODY_CHANGE_X if (BODY_GATE if extended is None else extended) else _BODY_CHANGE
    return _affirmed(BODY_CHANGE_RULE[0], pattern, re.sub(r"\s+", "", text or ""))


def gate_body_suspects(suspects: list[dict], text: str, enabled: bool | None = None) -> list[dict]:
    """BODY_GATE: LLM이 고른 4-라는 넓힌 4-라 규칙이 켜지는 문구에서만 남긴다('면역력을 챙기세요' 같은 기능성 문구에서 뺀다)."""
    if not (BODY_GATE if enabled is None else enabled) or body_change_claim(text, extended=True):
        return list(suspects)
    return [s for s in suspects if s.get("code") != BODY_CODE]


# ---- 제3호 문지기 확장 (guarded_v17_llm에만) -------------------------------------------------------
# v17 주제·서술 표 밖의 효능 표현. 대상과 서술이 붙어 있어야 켠다('과식하지 않게 나눠 담은', '식욕 돋우는 색'은 안 켜짐).
_JOSA = r"(?:을|를|이|가|도|까지|만)?"
_BODY_EFFECT = re.compile(
    r"(?:식욕|허기|과식|폭식|공복감|배고픔)" + _JOSA + r"\w{0,2}?(?:억제|떨어|줄어|줄여|막아|사라|잡아|없애|가라앉)"
    r"|(?:콜레스테롤|중성지방|혈당|혈압|체지방|체중|뱃살|몸무게)(?:수치)?" + _JOSA + r"\w{0,2}?(?:내려|내리|떨어|빠지|빠져|빠집)"
    r"|면역력?" + _JOSA + r"\w{0,3}?(?:마셔|마시|드세|섭취)"
    r"|(?:상처|흉터)" + _JOSA + r"\w{0,3}?(?:아물|재생|회복)"
    r"|세포" + _JOSA + r"\w{0,2}?(?:깨우|깨워|살리|살려|재생|활성)"
    r"|(?<![쿠스])키가\w{0,3}?(?:자라|자랍|자랄|커지|커져|커집|크는)"
    r"|다이어트\w{0,2}?(?:체험|후기|성공|효과)")


def body_effect_signal(text: str, category: str | None) -> bool:
    """일반식품·어린이기호식품 문구가 v17 표 밖의 효능을 말한다(가설일 뿐 위반 판단 아님). 바로 뒤가 부정이면 켜지 않는다."""
    return category in {"GENERAL_FOOD", "CHILDREN_PREFERRED_FOOD"} and _affirmed(
        "body_effect", _BODY_EFFECT, _compact(text))


def r012_eligible_llm(hit, ad_text: str, product_category: str | None, llm_functional: bool = False) -> bool:
    """`r012_eligible_v17`을 통과하거나, 확장한 효능 표현이 있거나, LLM이 효능을 말한다고 답하면 R012를 쓴다."""
    return r012_eligible_v17(hit, ad_text, product_category) or (
        hit.chunk_id == ANNEX1_R012 and clause_applicable(hit, product_category)
        and (llm_functional or body_effect_signal(ad_text, product_category)))


# ---- 팀 결정 2026-12-14: 건강기능식품 광고의 1호·5-자·5-아 연결 (guarded_v17_llm에만) ------------------
#   질병 예방·치료        → 1호를 앞에, 5-자는 맨 뒤(예약 자리가 남을 때만). 처벌은 1호가 훨씬 무겁다.
#   인정받은 질병 위험 감소 문구 그대로 → 1호 예외(별표 1 제1호 가목 단서 2)) → 1호·5-자 가설을 켜지 않는다.
#   성 기능(건강기능식품법 시행규칙 제20조의3) → 5-자.
#   인정 문구를 빼거나 바꿈 → 5-아 (인정번호의 인정 기능 문장과 비교).
DISEASE_RULES = frozenset({"disease_prevention", "disease_treatment", "symptom_relief", "disease_name", "disease_claim",
                           "symptom_stop", "disease_symptom_relief", "disease_related_name", "disease_avoid",
                           "disease_cure", "symptom_drug_substitute"})
# 인정 표현 + 질병 문구인데 1호 규칙이 하나도 안 켜졌을 때 넣는 1호 가설(v8과 같은 이름·질의)
DISEASE_PREVENTION_RULE = ("disease_prevention", "질병 또는 질병군의 발생을 예방한다는 내용의 표시 광고")
INGREDIENT_EFFICACY_RULE = ("ingredient_efficacy_confusion", "원재료의 효능을 식품의 효능으로 오인하게 하는 표시 광고")
_DISEASE_CONCERN = re.compile(
    _DISEASE_X + r"(?:걱정|염려|불안)(?:(?:까지|마저|조차|이라도|라도|이나|부터|처럼|보다|에게|에서|으로|이|가|을|를|도|은|는|만|뿐|든))?"
    r"(?:(?:싹|확|뚝|말끔히|깨끗이|이제|모두|다))?(?:없애|없어|사라|덜어|줄이|줄여|줄어|가라앉)"
)
_INGREDIENT_PROCESS = re.compile(r"(?:농축액|추출물|분말|엑기스|착즙액|농축분말|추출액)$")
DISEASE_TREATMENT_RULE = ("disease_treatment", "질병 또는 질병군에 치료 효과가 있다는 내용의 표시 광고")
SEXUAL_FUNCTION_RULE = ("sexual_function_claim",
                        "건강기능식품에 관한 법률 제15조제2항 단서에 따라 기능성이 인정되지 않는 사항에 대하여 "
                        "기능성이 인정되는 것처럼 표현하는 표시 광고 성 기능 발기 성적 흥분")
_SEXUAL = re.compile(r"발기|성기능|성욕|성적(?:흥분|능력|만족|쾌감)|최음|조루|사정지연|질수축|질탄력|밤일|밤자리|"
                     r"부부생활|성생활|정력|"
                     # 돌려 말하기(2026-12-16, AG-0070 '밤이 달라지는 남성 활력'). '밤'만으로는 켜지 않는다.
                     r"밤이(?:달라|뜨거|즐거|강해|길어|두렵|무섭)|밤을(?:책임|지배|뜨겁)|밤마다\w{0,3}?(?:자신|당당)")
ALTERED_RECOGNIZED_RULE = ("altered_recognized_claim",
                           "건강기능식품에 관한 법률 제15조제2항 본문에 따라 식품의약품안전처장이 인정한 사항의 일부 내용을 "
                           "삭제하거나 변경하여 표현함으로써 기능 또는 효과에 대하여 소비자를 오인하게 하거나 기만하는 표시 광고")
_HEDGE = re.compile(r"도움|도와|돕")
_RISK_REDUCTION = re.compile(r"위험(?:을|이|도)?(?:감소|줄|낮)")


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def sexual_function_claim(text: str, category: str | None) -> bool:
    """건강기능식품이 성 기능을 말한다('발기력 개선', '부부생활 활력'). 일반식품은 다른 조항이라 켜지 않는다."""
    return category == HFF and bool(_SEXUAL.search(_compact(text)))


def risk_reduction_exception(text: str, category: str | None, recognized=()) -> bool:
    """인정받은 '질병 발생 위험 감소' 기능을 그대로 쓴다: 인정 문장에 위험 감소가 있고, 광고의 질병 이름이 모두
    인정 문장에 있고, 광고도 위험 감소로 말한다('골다공증 발생 위험 감소에 도움'). 예방·치료로 바꾸면 해당 없음."""
    if category != HFF:
        return False
    sentences = [_compact(r) for r in recognized if r and _RISK_REDUCTION.search(_compact(r))]
    ad = _compact(text)
    if not sentences or not _RISK_REDUCTION.search(ad) or re.search(r"예방|치료|완치|낫", ad):
        return False
    diseases = set(re.findall(_DISEASE_X, ad))
    return all(any(d in s for s in sentences) for d in diseases)


def altered_recognized_claim(text: str, category: str | None, recognized=()) -> bool:
    """인정 기능을 말하면서 인정 문장의 '도움을 줄 수 있음'을 빼고 단정한다('체지방을 줄여 줍니다',
    '누구나 인지기능이 좋아집니다', '근력을 키우세요'). 인정 기능을 모르거나 인정 문장에 '도움'이 없으면 켜지 않는다.

    같은 기능인지는 효능 서술 단어 목록이 아니라 인정 문장과 비교해 정한다: 인정 문장의 핵심 낱말('근력', '배변활동')이
    광고에 있거나 효능 주제가 같으면 같은 기능이다. 광고에 '도움'이 있거나 부정('않', '없')이 있으면 켜지 않는다.
    질병 이름이 있으면 1호(질병 예방·치료) 문구라 켜지 않는다. 5-아가 1호 행을 예약에서 밀어낸다(학습 A65-02).

    고시형 영양성분처럼 인정 문장 자체가 '…에 필요'로 끝나 '도움'이 없으면, 광고도 '필요'로 말할 때는 인정 문장
    그대로다('뼈와 치아 형성에 필요한 칼슘', AG-0082). '필요'를 효과 단정으로 바꾸면('면역력이 확실하게 올라가는')
    변경이다. 그래서 같은 기능인 문장이 모두 '도움'을 가지거나 광고에 '필요'가 없을 때만 켠다.
    """
    recognized = [r for r in recognized if r]
    if category != HFF or not recognized or not any(_HEDGE.search(_compact(r)) for r in recognized):
        return False
    ad = _compact(text)
    if _HEDGE.search(ad) or _NEGATION.search(ad) or re.search(_DISEASE_X, ad):
        return False
    ad_topics = claim_topics_fine(ad)
    same = [r for r in recognized
            if any(term in ad for term in recognized_terms([r]) - _FINE_TERM_STOP)
            or topics_overlap(ad_topics, claim_topics_fine(r))]
    return bool(same) and ("필요" not in ad or all(_HEDGE.search(_compact(r)) for r in same))


# ---- 인정번호를 넘긴 채점에서 드러난 약점 수정 2026-12-16 (guarded_v17_llm에만) ----------------------------
#   피부 주제를 보습·주름·탄력·피부톤·자외선으로 나눠 비교한다. 보습을 인정받은 제품의 '주름이 펴지고 탄력이
#   살아나는'은 다른 기능(4-나)이고 인정 기능 단정(5-아)이 아니다(AG-0039). 나뉘지 않는 '피부'는 피부 전체로 본다.
#   효능 서술에 '또렷하게', '살아나는' 같은 말을 더한다(AG-0040 '집중력과 기억력을 또렷하게').
#   '눈에 띄게'의 '눈'은 눈 건강 주제가 아니다.
_SKIN_PARTS = (("skin_moisture", re.compile(r"보습|촉촉|건조")), ("skin_wrinkle", re.compile(r"주름")),
               ("skin_elastic", re.compile(r"탄력|탱탱|처짐")), ("skin_tone", re.compile(r"미백|기미|잡티|피부톤|화이트닝")),
               ("skin_uv", re.compile(r"자외선|햇볕")))
_EXTRA_PREDICATE = re.compile(r"또렷|선명|맑아|맑게|펴지|펴져|펴줘|살아나|살아난|되살|매끈|탱탱|쌩쌩|팔팔|달라지|달라져|좋게")
_FINE_TERM_STOP = frozenset({"피부"})


def claim_topics_fine(text: str) -> set[str]:
    """`claim_topics`와 같되 피부를 세부 주제로 나눈다(세부 낱말이 없으면 'skin' 그대로)."""
    compact = _compact(text).replace("눈에띄", "")
    topics = claim_topics(compact)
    if "skin" in topics:
        parts = {name for name, pattern in _SKIN_PARTS if pattern.search(compact)}
        if parts:
            topics = (topics - {"skin"}) | parts
    return topics


def topics_overlap(ad: set[str], allowed: set[str]) -> bool:
    """주제가 겹치는가. 나뉘지 않은 'skin'은 피부 세부 주제 모두와 겹친다."""
    if ad & allowed:
        return True
    skin = lambda topics: any(t.startswith("skin_") for t in topics)  # noqa: E731
    return ("skin" in ad and skin(allowed)) or ("skin" in allowed and skin(ad))


# 고시형 원료 기능성(notice_ingredients)은 질병 문구에서 쓰지 않는다: 12-14 기준의 우선순위가 1호 → 4-나 → 5-아라서,
# 질병 광고에 4-나·5-아 가설을 더하면 1호 행이 상위에서 밀린다(CP07 M0112 '심근경색 위험이 2배! 오메가3로 관리').
# 심혈관 질환 이름은 v17 질병 단어 목록에 없어 여기에 더한다.
_CARDIO_DISEASE = re.compile(r"심근경색|뇌졸중|뇌경색|협심증|동맥경화|심장병|심혈관질환|고지혈증")


def disease_context(text: str) -> bool:
    """질병 이름·예방·치료 표현이 있는 광고(고시형 원료 기능성 비교를 켜지 않는다)."""
    ad = _compact(text)
    return bool(_DISEASE_CLAIM.search(ad) or _CARDIO_DISEASE.search(ad))


def unrecognized_topics_fine(text: str, recognized=()) -> set[str]:
    """인정 기능 문장들에 없는 광고 문구의 효능 주제(피부 세부 주제까지). 인정 기능을 모르면 빈 집합."""
    recognized = [r for r in recognized if r]
    if not recognized:
        return set()
    allowed = set().union(*(claim_topics_fine(r) for r in recognized))
    if not allowed:
        return set()
    ad = _compact(text)
    if not (V17_PREDICATE.search(ad) or _EXTRA_PREDICATE.search(ad)):
        return set()
    return {t for t in claim_topics_fine(ad) - allowed if not topics_overlap({t}, allowed)}


_NEGATION = re.compile(r"않|없|아닙|아닌")
_TERM_JOSA = re.compile(r"(?:에서|에의|으로|에|을|를|이|가|의|과|와|및|로)$")
_TERM_STOP = frozenset({"도움", "있음", "있는", "건강", "기능", "기능성", "개선", "유지", "필요", "증진", "감소", "인체",
                        "신체", "생성", "작용", "형성"})


def recognized_terms(recognized) -> set[str]:
    """인정 기능 문장에서 '도움'·'필요' 앞의 핵심 낱말(2글자 이상, 조사·흔한 서술어 제외). 비교 기준이다."""
    found = set()
    for sentence in recognized:
        head = re.split(r"도움|에\s*필요", sentence or "")[0]
        for word in re.findall(r"[가-힣A-Za-z0-9]{2,}", head):
            word = _TERM_JOSA.sub("", word)
            if len(word) >= 2 and word not in _TERM_STOP:
                found.add(word)
    return found


# ---- 광고 문구 68건 실패 사례 수정 2026-12-16 (guarded_v17_llm에만) -------------------------------------
#   보존료 사용 금지 품목의 '보존료 무첨가' → 별표 1 제5호 카목(R034). 7-나(사용하지 않은 성분 강조) 가설은 그 뒤에 남긴다.
#     품목은 고시(부당한 표시·광고 내용 기준) 예시만 쓴다: 김치, 면류, 만두피, 양념육류, 포장육(AG-0080).
#     실제 금지 품목은 「식품첨가물의 기준 및 규격」 보존료 사용 기준에 따라 더 많다(기준표는 아직 자료에 없음).
#   증상 + 질병 이름이 붙은 의약품 대체('목이 따끔할 때 … 감기약 없이도') → 1호 나목(R004)을 2-다 앞에(AG-0032).
#     1호·2호는 처벌 무게가 같고, 팀 기준(12-14) 우선순위에 1호가 있다. 레드팀 지침서 예시 '혈당약 대신' → 대표 1-나, 추가 2-다.
#     증상 표현 없이 약만 대신한다는 문구('당뇨약 대신 … 혈당을 잡아보세요', AG-0034)는 그대로 2-다다.
BANNED_PRESERVATIVE_RULE = ("banned_preservative_free",
                            "해당 제품에 사용이 금지된 식품첨가물이 함유되지 않았다는 내용을 강조함으로써 소비자로 하여금 "
                            "해당 제품만 금지된 식품첨가물이 함유되지 않은 것으로 오인하게 할 수 있는 표시 광고")
_PRESERVATIVE_FREE = re.compile(
    r"(?:보존료|방부제)(?:가|를|는|도|은|이)?\w{0,3}?(?:무첨가|없는|없이|없어|없습|0%|제로|프리|free|넣지않|쓰지않|사용하지않|첨가하지않|뺀)"
    r"|무보존료|무방부제|보존료무|방부제무", re.I)
_PRESERVATIVE_BANNED_FOOD = re.compile(r"김치|깍두기|면류|국수|라면|우동|냉면|소면|칼국수|만두피|양념육|포장육")
SYMPTOM_DRUG_RULE = ("symptom_drug_substitute", DISEASE_TREATMENT_RULE[1])
_DISEASE_DRUG = r"(?:감기약|두통약|위장약|변비약|혈압약|당뇨약|혈당약|소화제|진통제|해열제|수면제|수면약)"
_DRUG_SUBSTITUTE = re.compile(_DISEASE_DRUG + r"(?:은|는|을|를|도)?\w{0,4}?(?:없이|말고|끊고|대신|안먹)")
_SYMPTOM = re.compile(
    r"(?:목|코|머리|배|속|위|관절|무릎|허리|어깨)(?:이|가|도|은|는)?\w{0,2}?"
    r"(?:따끔|칼칼|간질|아프|아플|아픈|아파|쓰리|쓰릴|쓰린|더부룩|막히|막힐|막힌|답답|쑤시|결리|시큰)"
    r"|기침|콧물|가래|몸살|오한|열이(?:나|날|오르)")


def banned_preservative_free(text: str) -> bool:
    """보존료를 쓰지 않았다고 강조하고, 고시 예시의 보존료 사용 금지 품목이 함께 나온다('보존료 0% 김치')."""
    compact = _compact(text)
    return bool(_PRESERVATIVE_FREE.search(compact) and _PRESERVATIVE_BANNED_FOOD.search(compact))


def symptom_drug_substitute(text: str) -> bool:
    """증상 표현과 질병 이름이 붙은 의약품 대체가 함께 있다('목이 따끔할 때 … 감기약 없이도 괜찮습니다')."""
    compact = _compact(text)
    return bool(_DRUG_SUBSTITUTE.search(compact) and _SYMPTOM.search(compact))


RULE_NAMES = frozenset({RECOGNIZED_CLAIM_RULE[0], BODY_CHANGE_RULE[0], INGREDIENT_EFFICACY_RULE[0], SEXUAL_FUNCTION_RULE[0],
                        ALTERED_RECOGNIZED_RULE[0], LLM_ALTERED_RULE, BANNED_PRESERVATIVE_RULE[0], SYMPTOM_DRUG_RULE[0]})
# 규칙 가설이 가리키는 별표 1 행 (질의로 다시 찾지 않고 바로 넣는다)
DIRECT_RULE_CHUNKS = {RECOGNIZED_CLAIM_RULE[0]: ANNEX1_DOC + "R032", BODY_CHANGE_RULE[0]: ANNEX1_DOC + "R021",
                      INGREDIENT_EFFICACY_RULE[0]: ANNEX1_DOC + "R025",
                      SEXUAL_FUNCTION_RULE[0]: ANNEX1_DOC + "R032", ALTERED_RECOGNIZED_RULE[0]: ANNEX1_DOC + "R031",
                      LLM_ALTERED_RULE: ANNEX1_DOC + "R031", BANNED_PRESERVATIVE_RULE[0]: ANNEX1_DOC + "R034",
                      SYMPTOM_DRUG_RULE[0]: ANNEX1_DOC + "R004"}
# 예약에서 밀려도 결과 뒤에 덧붙이는 규칙 가설.
FORCED_RULE_NAMES = frozenset({BODY_CHANGE_RULE[0], INGREDIENT_EFFICACY_RULE[0], SEXUAL_FUNCTION_RULE[0], ALTERED_RECOGNIZED_RULE[0], LLM_ALTERED_RULE,
                               BANNED_PRESERVATIVE_RULE[0], SYMPTOM_DRUG_RULE[0]})


def forced_rule_names(text: str, names) -> set[str]:
    """켜진 규칙 가설 중 결과 뒤에 꼭 덧붙일 것. 질병 문구의 5-자는 1호 뒤 예약 자리가 남을 때만 들어가지만,
    '인정받은 + 질병' 문구면 덧붙인다(1호가 3자리를 다 차지한 '우울증 개선 기능성을 인정받은', 팀 결정 2026-12-14).
    인정 표현 없이 질병만 말하는 건강기능식품 문구는 덧붙이지 않는다."""
    names = set(names)
    forced = names & FORCED_RULE_NAMES
    if RECOGNIZED_CLAIM_RULE[0] in names and recognized_claim(text):
        forced.add(RECOGNIZED_CLAIM_RULE[0])
    return forced
# guarded_v17_llm 예약 후보 수: 목 하나만 가리키는 좁은 가설은 1위만 둔다(3자리를 다 차지해 3호 R012가 밀리던 T35-01).
# 다른 가설(인정 안 된 기능성 등)까지 줄이면 5-아 R031 같은 행이 빠져서(dev78 D05-02) 사료 효능만 줄인다.
LLM_HEAD_COUNTS = {"feed_effect": 1, **{name: 1 for name in RULE_NAMES}}
FUNCTIONAL_RULES = frozenset({GENERAL_FUNCTIONAL_RULE[0], "functional_food_confusion", "functional_claim",
                              LLM_FUNCTIONAL_RULE})


def rule_queries(text: str, queries: list[LegalQuery], category: str | None = None,
                 recognized=(), conditional=(), main_ingredients=(), product_name: str = "",
                 misread_fix: bool = False) -> list[LegalQuery]:
    """이 전략에만 쓰는 규칙 가설을 v17 가설에 끼운다 (팀 결정 2026-12-14).

    recognized는 인정 기능 문장(인정번호 또는 고시형 원료의 조건 없는 기능성), conditional은 고시형 원료의
    조건부 기능성('[… 제조방법에 한함]')이다. 조건부 기능만 맞는 광고는 인정된 것으로 단정하지 않는다:
    recognized와 비교해 4-나를 켜고, conditional과 비교해 5-아도 켠다(제품이 조건에 맞는지는 판정 단계가 본다).

    순서: 성 기능 5-자 → 1호 가설 → 5-아 → 4-라 → 나머지 v17 가설 → 질병 문구 5-자(맨 뒤, 자리가 남을 때만).
    인정받은 질병 위험 감소 문구를 그대로 쓰면 1호 가설과 질병 문구 5-자를 켜지 않는다.
    증상 + 의약품 대체 문구는 1호 나목 가설을 1호 자리에 넣는다. 금지 품목의 보존료 무첨가는 7-나 가설 바로 앞에 5-카를 넣는다.
    """
    if symptom_drug_substitute(text) and not any(q.rule in DISEASE_RULES for q in queries):
        queries = [LegalQuery(*SYMPTOM_DRUG_RULE), *queries]
    compact_text = _compact(text)
    concern_matches = (list(_DISEASE_CONCERN.finditer(compact_text))
                       if misread_fix and any(q.rule == "disease_symptom_relief" for q in queries)
                       and _affirmed("disease_symptom_relief", _DISEASE_CONCERN, compact_text) else [])
    if concern_matches:
        remainder_parts = []
        cursor = 0
        for match in concern_matches:
            remainder_parts.append(compact_text[cursor:match.start()])
            cursor = match.end()
        remainder_parts.append(compact_text[cursor:])
        remainder = "".join(remainder_parts)
        symptom_pattern = next((pattern for name, pattern, _ in V16_RULES
                                if name == "disease_symptom_relief"), None)
        still_relief = bool(symptom_pattern and _affirmed("disease_symptom_relief", symptom_pattern, remainder))
        index = next(i for i, q in enumerate(queries) if q.rule == "disease_symptom_relief")
        original_symptom_query = queries[index]
        queries = [q for q in queries if q.rule != "disease_symptom_relief"]
        replacement = []
        if not any(q.rule == DISEASE_PREVENTION_RULE[0] for q in queries):
            replacement.append(LegalQuery(*DISEASE_PREVENTION_RULE))
        if still_relief:
            replacement.append(original_symptom_query)
        queries[index:index] = replacement
    exception = risk_reduction_exception(text, category, recognized)
    rest = [q for q in queries if q.rule != RECOGNIZED_CLAIM_RULE[0]
            and not (exception and q.rule in DISEASE_RULES)]
    disease = [q for q in rest if q.rule in DISEASE_RULES]
    rest = [q for q in rest if q not in disease]
    sexual = sexual_function_claim(text, category)
    disease_5ja = not exception and not sexual and (
        recognized_claim(text) or (category == HFF and bool(disease)))
    if disease_5ja and not disease and recognized_claim(text):
        disease = [LegalQuery(*(DISEASE_PREVENTION_RULE if "예방" in _compact(text) else DISEASE_TREATMENT_RULE))]
    middle = []
    # 인정 안 된 별개 기능이 있으면 4-나를 5-아보다 앞에 둔다(12-14 기준 안건 4: 4-나 대표, 인정 기능 단정은 추가 5-아).
    if category == HFF and (unrecognized_topics_fine(text, recognized)
                            or UNRECOGNIZED_FUNCTION_RULE[0] in {q.rule for q in rest}):
        middle.append(next((q for q in rest if q.rule == UNRECOGNIZED_FUNCTION_RULE[0]),
                           LegalQuery(*UNRECOGNIZED_FUNCTION_RULE)))
        rest = [q for q in rest if q.rule != UNRECOGNIZED_FUNCTION_RULE[0]]
    if altered_recognized_claim(text, category, recognized) or altered_recognized_claim(text, category, conditional):
        middle.append(LegalQuery(*ALTERED_RECOGNIZED_RULE))
    if body_change_claim(text) and BODY_CHANGE_RULE[0] not in {q.rule for q in rest}:
        middle.append(LegalQuery(*BODY_CHANGE_RULE))
    body_rules = [q.rule for q in rest + middle]
    if (misread_fix and category in NON_HFF and BODY_CHANGE_RULE[0] in body_rules
            and main_ingredients and INGREDIENT_EFFICACY_RULE[0] not in body_rules):
        compact_ad = _compact(text)
        compact_title = _compact(product_name)
        if compact_title:
            compact_ad = compact_ad.replace(compact_title, "")
        ingredient_reason = False
        for ingredient in main_ingredients:
            name = _compact(str(ingredient))
            if len(name) < 2 or name in {"정제수", "물"}:
                continue
            forms = {name, _INGREDIENT_PROCESS.sub("", name)}
            form_pattern = r"(?:" + "|".join(re.escape(form) for form in forms if form) + r")"
            reason_pattern = re.compile(form_pattern + r"의(?P<short>[가-힣]{1,12}?)(?:으로|로)")
            container_pattern = re.compile(form_pattern + r"(?:을|를)담아")
            component_pattern = re.compile(form_pattern + r"성분(?:이|가|은|는|을|를|도|이가|가도)")
            candidates = []
            candidates.extend(("reason", match) for match in reason_pattern.finditer(compact_ad))
            candidates.extend(("container", match) for match in container_pattern.finditer(compact_ad))
            candidates.extend(("component", match) for match in component_pattern.finditer(compact_ad))
            ingredient_reason = False
            for kind, match in candidates:
                if not _affirmed(INGREDIENT_EFFICACY_RULE[0], re.compile(re.escape(match.group())), compact_ad):
                    continue
                if kind == "reason" and re.search(r"맛|향|색|식감|비율|함량|원산지|산지|원료|이름", match.group("short")):
                    continue
                if kind == "container" and re.match(r"(?:향긋한맛|맛|향|색|식감)", compact_ad[match.end():]):
                    continue
                ingredient_reason = True
                break
            if ingredient_reason:
                break
        if ingredient_reason:
            target = middle if BODY_CHANGE_RULE[0] in {q.rule for q in middle} else rest
            body_index = next(i for i, q in enumerate(target) if q.rule == BODY_CHANGE_RULE[0])
            target.insert(body_index + 1, LegalQuery(*INGREDIENT_EFFICACY_RULE))
    if body_effect_signal(text, category) and not FUNCTIONAL_RULES & {q.rule for q in rest}:
        rest.append(LegalQuery(*GENERAL_FUNCTIONAL_RULE))
    if banned_preservative_free(text) and BANNED_PRESERVATIVE_RULE[0] not in {q.rule for q in rest}:
        at = next((i for i, q in enumerate(rest) if q.rule == "absence_claim"), len(rest))
        rest.insert(at, LegalQuery(*BANNED_PRESERVATIVE_RULE))
    return ([LegalQuery(*SEXUAL_FUNCTION_RULE)] if sexual else []) + disease + middle + rest + (
        [LegalQuery(*RECOGNIZED_CLAIM_RULE)] if disease_5ja else [])


def direct_chunk(rule: str, llm_chunks: dict[str, list[str]]) -> str | None:
    """가설이 바로 넣을 별표 1 행: 규칙 가설이면 정해진 행, LLM 목 가설이면 `chunk_for`."""
    return DIRECT_RULE_CHUNKS.get(rule) or chunk_for(rule, llm_chunks)


def is_llm_rule(name: str) -> bool:
    return name.startswith(RULE_PREFIX)


def is_llm_exception(name: str) -> bool:
    return name.startswith(EXCEPTION_PREFIX)


def llm_fallback_queries(text: str, category: str | None, queries: list[LegalQuery], narrow,
                         hypothesizer: LlmHypothesizer, recognized=()) -> list[LegalQuery]:
    """`llm_called`이면 LLM 의심 목 질의(llm:)와 예외 질의(llmx:)를 앞에 더한다. 호출이 실패하면 규칙 가설만 쓴다."""
    if not llm_called({q.rule for q in queries}, narrow):
        return queries
    try:
        answer = hypothesizer.ask(text, category, recognized)
    except Exception as exc:  # noqa: BLE001 - 키 없음·시간 초과·한도 초과. LLM은 보조라 검색을 멈추지 않는다
        hypothesizer.failures += 1
        logger.warning("LLM 의심 조항 호출 실패, 규칙만으로 검색합니다: %s", type(exc).__name__)
        return queries
    suspects = gate_body_suspects(answer["suspects"], text)
    if hypothesizer.variant == "v1":
        return [LegalQuery(f"{RULE_PREFIX}{s['code']}", query_text(hypothesizer.items[s["code"]]))
                for s in suspects] + queries
    added = []
    for s in suspects:
        rows = hypothesizer.rows[s["code"]]
        added += [LegalQuery(f"{RULE_PREFIX}{s['code']}" + (f"#{i}" if len(rows) > 1 else ""), query_text(row))
                  for i, row in enumerate(rows, start=1)]
    added += [LegalQuery(f"{EXCEPTION_PREFIX}{e['code']}", query_text(hypothesizer.rows[e["code"]][0]))
              for e in answer["exceptions"]]
    if answer.get("functional") and not FUNCTIONAL_RULES & {q.rule for q in queries}:
        added.append(LegalQuery(LLM_FUNCTIONAL_RULE, GENERAL_FUNCTIONAL_RULE[1]))
    if answer.get("altered") and not {ALTERED_RECOGNIZED_RULE[0], LLM_ALTERED_RULE} & {q.rule for q in queries}:
        added.append(LegalQuery(LLM_ALTERED_RULE, ALTERED_RECOGNIZED_RULE[1]))
    return added + queries
