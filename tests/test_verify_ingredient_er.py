"""실DB 원료 연결 검증은 빈 보고서를 성공으로 처리하지 않는다."""

import pytest

from scripts.verify_ingredient_er import verify


def test_empty_mapping_report_cannot_pass():
    with pytest.raises(ValueError, match="empty"):
        verify(None, [])
