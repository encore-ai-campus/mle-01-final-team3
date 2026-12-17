"""검토 흐름에서 쓰는 코드 값. DB에는 문자열로 저장한다 (models.py 참고)."""

# 실행 단계 (review_runs.stage)
AI_SCREENING = "AI_SCREENING"  # AI 심의 → 보고서
RA_SUGGEST = "RA_SUGGEST"  # AI 추천 문구 생성 → 추천 문구만 (판정 없음)
RA_RECHECK = "RA_RECHECK"  # 재심의: 확인한 추천 문구를 AI 심의와 같은 흐름으로 판정 → 보고서 (버전 +1)

# 실행 상태 (review_runs.status)
QUEUED = "QUEUED"
RUNNING = "RUNNING"
SUCCEEDED = "SUCCEEDED"
FAILED = "FAILED"
ACTIVE = (QUEUED, RUNNING)

# 판정
SUITABLE = "SUITABLE"
UNSUITABLE = "UNSUITABLE"
DECISION_LABEL = {SUITABLE: "적합", UNSUITABLE: "부적합"}

# 추천 문구 상태 (review_runs.suggestion.status)
SUGGESTION_PENDING = "PENDING"  # 확인 대기
SUGGESTION_RECHECKED = "RECHECKED"  # [재작성]
SUGGESTION_DISMISSED = "DISMISSED"  # [닫기]

# 추천 결과 (review_runs.suggestion.outcome). 시스템 오류는 여기가 아니라 runStatus=FAILED
SUGGESTED = "SUGGESTED"  # 추천 문구 1~3개
NEEDS_INFO = "NEEDS_INFO"  # 제품 정보 부족
SUGGESTION_UNSAFE = "SUGGESTION_UNSAFE"  # 검증을 통과한 문구 없음

# 강조할 내용. Agent에도 이 이름 그대로 보낸다
APPROVED_FUNCTION_EMPHASIS = "인정 기능성"  # 건강기능식품만

# 법무 처리 상태 (legal_submissions.status). 적합 보고서가 나오면 자동으로 PENDING 행이 생긴다
PENDING = "PENDING"  # 검토 대기
IN_REVIEW = "IN_REVIEW"  # 검토 중 ([검토 시작]으로 담당자 지정)
OPINION_SENT = "OPINION_SENT"  # 검토 의견 전송

# 끝 처리 (reviews.closed_type)
PUBLISHED = "PUBLISHED"  # 게시 및 완료
CANCELED = "CANCELED"  # 심의 취소

# 화면 버튼 (allowedActions)
RUN_RA = "RUN_RA"
RETRY_RUN = "RETRY_RUN"
PUBLISH = "PUBLISH"
CANCEL = "CANCEL"
RECHECK_SUGGESTION = "RECHECK_SUGGESTION"
DISMISS_SUGGESTION = "DISMISS_SUGGESTION"
START_LEGAL_REVIEW = "START_LEGAL_REVIEW"  # 법무 [검토 시작]
SEND_OPINION = "SEND_OPINION"  # 법무 검토 의견 [전송]

# 끝 처리 종류 → 필요한 버튼
CLOSE_ACTION = {PUBLISHED: PUBLISH, CANCELED: CANCEL}

# 재시도: 최초 실행별 최대 2회 → attempt는 최대 3
MAX_ATTEMPT = 3

# 백엔드가 붙이는 실패 코드 (설계서 7장 '실패 코드')
RUN_TIMEOUT = "RUN_TIMEOUT"
AGENT_UNAVAILABLE = "AGENT_UNAVAILABLE"
STOPPED_BY_USER = "STOPPED_BY_USER"  # 추천 문구 만드는 중 [중지]

# 완료 통지 schemaVersion 지원 값
SUPPORTED_SCHEMA_VERSIONS = {"1.0"}

# 위반 유형 코드 (별표 1 호-목, 설계서 부록 D)
VIOLATION_CODES = frozenset({
    "1-가", "1-나", "1-다", "1-라", "2-가", "2-나", "2-다", "2-라",
    "3", "4-가", "4-나", "4-다", "4-라", "4-마", 
    "5-가", "5-나", "5-다", "5-라", "5-마", "5-바", "5-사", "5-아", "5-자", "5-차", "5-카",
    "6", "7-가", "7-나", "8", "법8-1-10", "법8-1-9"
})  # fmt: skip
