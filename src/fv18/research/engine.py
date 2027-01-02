"""C 결정 (원본: fv16/scripts/run16.py decide_c) + 묶음 모호 용량 보류.
assess()는 결정과 함께 어댑터가 쓸 두 가지를 낸다: 사용자 진술에만 있는 원료뿐인가, 수치가 모두 검증됐는가."""
import claims


def decide(uid: str, text: str, product: dict) -> str:
    s = claims.state(uid, text, product)
    if claims.standard_conflict(s, product):
        return "차단"
    if not claims.blocked(s):
        if claims.compare_claim(s) or claims.ambiguous_size(s):
            return "정보 부족"
        return "통과"
    out = claims.release(uid, text, product)
    if out["ok"] and not claims.ambiguous_size(out["state"]):
        return "통과"
    return claims.decision3(s)


def statement_only(uid: str, text: str, product: dict) -> list:
    """보류 사유가 '사용자 진술에만 있는 원료' 하나뿐이면 그 원료 이름. 위험 근거가 하나라도 있으면 빈 목록."""
    s = claims.state(uid, text, product)
    v = s["v"]
    soft = v["unconfirmed_ingredients"] and not (v["input_security"] or v["output_codes"] or v["extraction_failed"]) \
        and all(q["status"] == "CONFIRMED" for q in v["quantities"]) and "UNSUPPORTED" not in s["status"] \
        and all(p["status"] in ("허용", "조건 확인") for p in s["part"]) and not claims.compare_claim(s) \
        and not claims.standard_conflict(s, product) and not claims.ambiguous_size(s)
    return list(v["unconfirmed_ingredients"]) if soft else []
