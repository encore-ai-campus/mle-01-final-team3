"""FV-07.0 공통 관계 구조와 검증기. 운영 코드가 아니다.

CP49.1 코드(tmp/fv05_1/trees/A)와 근거 기준표(tmp/fv05_poc)는 읽기만 한다.
"""
import os
import sys
from pathlib import Path

SCHEMA_VERSION = "fv07.0-rel-1"
VERIFIER_VERSION = "fv07.0-verifier-1+fv08-rulefix-1"

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT.parent.parent
TREE = ROOT
REGISTRY = ROOT / "data" / "agent_contract" / "evidence_registry.json.gz"

sys.dont_write_bytecode = True
os.environ.pop("FV_FEATURES", None)
if str(TREE) not in sys.path:
    sys.path.insert(0, str(TREE))

from fvsrc.guardrail import evidence_registry  # noqa: E402
from fvsrc.guardrail import grounding  # noqa: E402

evidence_registry.REGISTRY = REGISTRY
assert evidence_registry.load_registry().facts, "근거 기준표를 읽지 못했다"

