"""Dense 검색의 점수 계산 방식(벡터 백엔드)을 고른다.

DENSE_VECTOR_BACKEND=numpy     (기본) 메모리의 embeddings.npy와 전수 내적
DENSE_VECTOR_BACKEND=pgvector  Agent DB의 pgvector 표. 표 형식이 확정되면 구현한다

백엔드는 질의 벡터를 받아 색인 청크 순서와 같은 길이의 코사인 점수 배열을 돌려준다.
"""
from __future__ import annotations

import os
from typing import Mapping, Protocol

import numpy as np

ENV_NAME = "DENSE_VECTOR_BACKEND"
BACKENDS = ("numpy", "pgvector")


class VectorBackend(Protocol):
    name: str

    def scores(self, query_vector: np.ndarray) -> np.ndarray: ...


class NumpyBackend:
    name = "numpy"

    def __init__(self, embeddings: np.ndarray):
        self.embeddings = embeddings

    def scores(self, query_vector):
        return self.embeddings @ query_vector


def backend_name(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    name = (env.get(ENV_NAME) or "numpy").strip().lower()
    if name not in BACKENDS:
        raise ValueError(f"{ENV_NAME}={name!r}는 지원하지 않습니다. {'/'.join(BACKENDS)} 중 하나를 쓰세요.")
    return name


def make_backend(embeddings: np.ndarray, name: str | None = None) -> VectorBackend:
    name = backend_name() if name is None else backend_name({ENV_NAME: name})
    if name == "pgvector":
        raise NotImplementedError(
            f"{ENV_NAME}=pgvector는 아직 쓸 수 없습니다. Agent DB의 벡터 표 형식이 확정되면 구현합니다. "
            f"지금은 {ENV_NAME}=numpy(기본)를 쓰세요.")
    return NumpyBackend(embeddings)
