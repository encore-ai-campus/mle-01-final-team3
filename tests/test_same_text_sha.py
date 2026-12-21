import hashlib

import pytest

from src.retrieval.dense_index import _same_text_sha


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize(
    ("file_bytes", "original_bytes"),
    [
        (b"id,name\n1,example\n", b"id,name\r\n1,example\r\n"),
        (b"id,name\r\n1,example\r\n", b"id,name\n1,example\n"),
        (b"id,name\n1,example\n", b"id,name\n1,example\n"),
    ],
)
def test_same_text_sha_accepts_line_ending_changes(tmp_path, file_bytes, original_bytes):
    path = tmp_path / "document_registry.csv"
    path.write_bytes(file_bytes)

    assert _same_text_sha(path, sha(original_bytes))


def test_same_text_sha_rejects_content_changes(tmp_path):
    path = tmp_path / "document_registry.csv"
    path.write_bytes(b"id,name\n1,changed\n")

    assert not _same_text_sha(path, sha(b"id,name\r\n1,example\r\n"))