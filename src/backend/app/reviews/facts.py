"""제품 사실 확인 상태. Agent가 보낸 상태를 그대로 믿지 않고 저장할 문구·근거와 맞는지 본다.

- VERIFIED: 읽은 주장이 하나 이상이고, 모두 확인된 제품 사실의 ID에 묶여 있다.
- NO_CLAIM: 확인할 사실 주장을 찾지 못했다. 근거로 확인했다는 뜻이 아니다. 게시에 쓰려면 문구 전체를 절마다 분석해 주장이 아니라고 본 기록(analysis)이 함께 있어야 한다.
- DRAFT 중 등록 정보와 일치하는 것: 접수자가 등록한 정보와 모두 일치하면 확인할 말의 목록(open)을 함께 남긴다.
  법무가 그 문구의 말마다 증빙을 적어 확인하면(confirmation) 게시할 수 있다. 등록 정보에 없거나 어긋난 말이 하나라도 있으면 목록을 만들지 않는다.
- DRAFT: 근거 없는 주장이 있거나, 근거의 위치·자료 버전이 문구와 맞지 않거나, 확인한 문구가 저장할 문구와 다르거나, 기록이 없다. 게시할 수 없다.
"""

import hashlib

from app.core.config import settings
from app.reviews import registered
from app.reviews.leftover import explained, looks_checkable, names_of
from app.reviews.schemas import Claim, ClaimRecord, FactVerification

VERIFIED, NO_CLAIM, DRAFT = "VERIFIED", "NO_CLAIM", "DRAFT"
PASSED = (VERIFIED, NO_CLAIM)
PENDING_RULE = "PRODUCT_FACT_PENDING"


def text_hash(text: str) -> str:
    """Agent의 src/supervisor/suggestion.py text_hash와 같은 방법."""
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()


# 제품 사실을 하나도 조회하지 못했을 때의 자료 버전 (Agent의 src/supervisor/retrieval_evidence.py fact_version([])과 같은 값)
NO_FACTS = hashlib.sha256(b"[]").hexdigest()


def tied(text: str, claim: Claim, version: str) -> bool:
    """근거가 붙은 주장이 이 문구의 말이고, 근거를 조회한 자료에서 나왔는가.

    근거 ID가 가리키는 원문은 백엔드에 없다. 원문과의 대조는 Agent가 조회한 레코드로 하고, 여기서는 앞뒤가 맞는지만 본다.
    """
    said = "".join(claim.text.split())
    if not claim.evidence or version == NO_FACTS or said not in "".join(text.split()):
        return False
    if claim.span is None:
        return True
    if len(claim.span) != 2:
        return False
    start, end = claim.span
    return 0 <= start < end <= len(text) and "".join(text[start:end].split()) == said


def accounted(text: str, a: int, b: int, claims: list[Claim], rest: list, names: list[str]) -> bool:
    """확인한 절의 글자마다 근거가 있거나, 주장이 아니라고 본 자리로 적혔는가. 적힌 이유는 믿지 않고 그 말을 여기서 다시 읽는다."""
    proved = {i for c in claims if c.span and c.evidence for i in range(*c.span)}
    told: set[int] = set()
    for part in rest:
        start, end = part.span
        if not a <= start < end <= b or proved & set(range(start, end)):
            return False
        told.update(range(start, end))
    if not all(i in proved or i in told or not text[i].isalnum() for i in range(a, b)):
        return False
    here = [c for c in claims if c.span and c.evidence and c.span[0] < b and a < c.span[1]]
    for part in rest:
        proved |= quoted(text, part, here)
    return explained(text, a, b, proved, any(c.role.startswith("daily") for c in here), any(c.role == "total" for c in here), names)


def quoted(text: str, part, claims: list[Claim]) -> set[int]:
    """근거 문장에 이어 적힌 말이면 그 자리. 근거의 말과 이은 글이 보내온 근거 문장에 그대로 있어야 한다."""
    if part.quote:
        source = "".join(part.quote.split())
        for claim in claims:
            start, end = min(part.span[0], claim.span[0]), max(part.span[1], claim.span[1])
            if "".join(text[start:end].split()) in source:
                return set(range(*part.span))
    return set()


def whole(text: str, record: ClaimRecord, names: list[str]) -> bool:
    """문구의 모든 글자가 '확인한 사실'이나 '주장이 아닌 말'로 나뉘어 있고, 읽은 주장과 어긋나지 않는가."""
    if any(claim.span is None for claim in record.claims):
        return False
    seen: set[int] = set()
    previous_end = 0
    for clause in record.analysis.clauses:
        a, b = clause.span
        if not previous_end <= a < b <= len(text) or clause.verdict not in ("VERIFIED", "NOT_A_CLAIM"):
            return False
        previous_end = b
        read = any(c.span and c.span[0] < b and a < c.span[1] for c in record.claims)
        if read != (clause.verdict == "VERIFIED"):      # 확인됐다면서 근거가 없거나, 주장이 있는데 없다고 한 절
            return False
        if read and not accounted(text, a, b, record.claims, clause.rest, names):
            return False
        if not read and looks_checkable(text[a:b], names):
            return False
        seen.update(range(a, b))
    return all(i in seen or not char.isalnum() for i, char in enumerate(text))


def open_facts(text: str, proof: FactVerification | None, records: list[ClaimRecord] | None, review) -> list[dict] | None:
    """확인되지 않았지만 등록 정보와 일치하는 말. 법무가 증빙을 확인할 목록이다. 그 밖의 문제가 하나라도 있으면 None.

    Agent가 일치한다고 했는지는 보지 않는다. 저장된 제품 정보로 여기서 다시 읽는다.
    """
    record = records[0] if records else None
    if proof is None or record is None or record.analysis is None or record.text_hash != text_hash(text):
        return None
    if any(claim.evidence and not tied(text, claim, proof.version) for claim in record.claims):
        return None
    names = names_of(review.title, review.main_ingredients, review.product_category)
    pending, settled, seen, previous_end = [], [], set(), 0
    for clause in record.analysis.clauses:
        a, b = clause.span
        if not previous_end <= a < b <= len(text):
            return None
        previous_end = b
        seen.update(range(a, b))
        inside = [c.span for c in record.claims if c.span and c.evidence and c.span[0] < b and a < c.span[1]]
        if clause.verdict == "VERIFIED":
            if not inside or not accounted(text, a, b, record.claims, clause.rest, names):
                return None
            settled += inside
        elif clause.verdict == "NOT_A_CLAIM":
            if looks_checkable(text[a:b], names):
                return None
        else:
            pending.append((a, b))
    if not pending or any(char.isalnum() and i not in seen for i, char in enumerate(text)):
        return None
    reading = registered.read(text, registered.product_of(
        review.title, review.main_ingredients, review.additional_product_info, category=review.product_category,
        net_weight=review.net_weight, shelf_life=review.shelf_life, own_copy=review.text), settled)
    if any(s.relation != registered.MATCH for s in reading.statements) or any(x < b and a < y for x, y in reading.unread for a, b in pending):
        return None
    found: dict[str, dict] = {}
    for s in reading.statements:
        found.setdefault(s.text, {"text": s.text, "registered": s.registered, "needed": registered.EVIDENCE[s.needed]})
    return list(found.values()) or None


DRAFT_NOTE = "[확인 필요] 편집 초안입니다."      # Agent가 미검증 문구에 붙이는 안내 (src/supervisor/suggestion.py)


def only_draft_note(note: str | None) -> bool:
    """개선 안내에 미검증 안내 말고 다른 '확인 필요'가 없는가 (부족한 제품 정보, 최종 검사에 걸린 표현, 확인 실패)."""
    return "확인 필요" not in (note or "").replace(DRAFT_NOTE, "")


def evidence_flag(items: list[dict]) -> dict:
    return pending_flag("등록 정보와 일치하지만 증빙을 확인하지 않은 내용이 있습니다. 법무가 증빙을 확인하면 게시할 수 있습니다: "
                        + ", ".join(item["text"] for item in items))


def confirmed(report, check: dict | None) -> bool:
    """법무가 바로 이 보고서의 이 문구에서 확인할 말을 모두 증빙과 함께 확인했는가."""
    done = (check or {}).get("confirmation") or {}
    if not done or not check.get("open"):
        return False
    if settings.publish_fact_check == "required" and check.get("textHash") != text_hash(report.reviewed_text):      # 끈 상태의 목록은 문구를 읽어 오지 않는다
        return False
    return bool(check.get("textHash") and check["textHash"] == done.get("textHash")
                and done.get("reportRunId") == report.run_id and done.get("reportVersion") == report.version
                and {i["text"] for i in check["open"]} <= {i["text"] for i in done.get("items") or [] if i.get("evidence")})


def evidence_view(check: dict | None) -> dict | None:
    """법무·작성자 화면에 보일 확인 목록. 확인할 말이 없으면 None."""
    if not (check or {}).get("open"):
        return None
    done = check.get("confirmation") or {}
    noted = {i["text"]: i["evidence"] for i in done.get("items") or []}
    items = [{**item, "evidence": noted.get(item["text"])} for item in check["open"]]
    return {"items": items, "confirmed": all(i["evidence"] for i in items), "reportVersion": done.get("reportVersion"), "confirmedAt": done.get("at")}


def fact_states(texts: list[str], proof: FactVerification | None, records: list[ClaimRecord] | None, names: list[str]) -> list[str]:
    """문구마다 저장할 상태. names: 이 심의 건의 제품명과 원료명 (leftover.names_of)."""
    out = []
    for i, text in enumerate(texts):
        record = records[i] if records and i < len(records) else None
        if (proof is None or proof.states[i] != VERIFIED or record is None or record.text_hash != text_hash(text)
                or any(not tied(text, claim, proof.version) for claim in record.claims)
                or (not whole(text, record, names) if record.analysis else settings.publish_fact_check == "required")):
            out.append(DRAFT)
        else:
            out.append(VERIFIED if record.claims else NO_CLAIM)
    return out


def pending_flag(message: str) -> dict:
    return {"rule": PENDING_RULE, "message": message, "evidenceIds": []}


def open_places(text: str, records: list[ClaimRecord] | None) -> str:
    """게시를 보류한 문구에서 확인할 자리와 이유. 허위라고 단정하지 않는다."""
    analysis = records[0].analysis if records else None
    if analysis is None:
        return "문구 전체를 확인한 기록이 없어 게시할 수 없습니다. 다시 심의해 주세요."
    told = [f"'{text[slice(*c.span)].strip()}' ({c.reason}{'' if c.verdict == 'UNVERIFIED' else ', 제품 사실인지 정하지 못함'})"
            for c in analysis.clauses if c.verdict in ("UNVERIFIED", "UNCLEAR") and text[slice(*c.span)].strip()]
    return "제품 근거 미확인 또는 변경으로 게시할 수 없습니다." + (" 확인할 부분: " + ", ".join(told[:5]) if told else "")


def fact_check(state: str, proof: FactVerification | None, text: str, items: list[dict] | None = None) -> dict:
    """보고서를 만든 실행에 남기는 확인 결과. 게시 조건(may_publish)이 읽는다."""
    return {"state": state, "version": proof.version if proof else None, "textHash": text_hash(text), **({"open": items} if items else {})}


def may_publish(report, check: dict | None) -> bool:
    """제품 사실 쪽 게시 조건. 목록·상세·게시 요청이 모두 이 함수로 정한다. 법령 판정과 법무 의견은 따로 본다."""
    if settings.publish_fact_check == "off" and check is None:
        return True
    if only_draft_note(report.improvement_note) and confirmed(report, check):
        return True
    if any(f.get("rule") == PENDING_RULE for f in report.legal_check_flags or []) or "확인 필요" in (report.improvement_note or ""):
        return False
    if settings.publish_fact_check == "required":       # 예전 보고서처럼 확인 결과가 남아 있지 않으면 다시 심의해야 한다
        return bool(isinstance(check, dict) and check.get("state") in PASSED and check.get("version")
                    and check.get("textHash") == text_hash(report.reviewed_text))
    return True


def hold_after_change(report, made=None) -> None:
    """제품 정보가 바뀌면 앞서 확인한 결과는 그 제품의 것이 아니다. 다시 심의하기 전에는 게시할 수 없다."""
    if made is not None and (check := (made.suggest_request or {}).get("factCheck")):       # 증빙 확인도 앞선 정보에 대한 것이다
        made.suggest_request = {**made.suggest_request, "factCheck": {k: v for k, v in check.items() if k not in ("open", "confirmation")}}
    flags = report.legal_check_flags or []
    if report.decision == "SUITABLE" and not any(f.get("rule") == PENDING_RULE for f in flags):
        report.legal_check_flags = [*flags, pending_flag("제품 정보가 바뀌어 다시 확인해야 게시할 수 있습니다.")]
