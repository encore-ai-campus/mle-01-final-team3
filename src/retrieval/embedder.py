"""Lazy, offline KURE-v1 encoder. Importing this module never loads torch."""
from functools import lru_cache
from typing import Protocol

import numpy as np

KURE_MODEL = "nlpai-lab/KURE-v1"
KURE_REVISION = "8b418a58414668e75532ed045c22d9ca018ae2b2"


class Embedder(Protocol):
    name: str
    revision: str
    dim: int
    max_seq_length: int

    def encode_documents(self, texts: list[str], batch_size: int = 32) -> np.ndarray: ...
    def encode_query(self, text: str) -> np.ndarray: ...
    def count_tokens(self, text: str) -> int: ...


class SentenceTransformerEmbedder:
    def __init__(self, model_name=KURE_MODEL, revision=KURE_REVISION, max_seq_length=1024,
                 device="cpu", num_threads=None, local_files_only=True):
        if max_seq_length <= 0 or (num_threads is not None and num_threads <= 0):
            raise ValueError("sequence length and thread count must be positive")
        from sentence_transformers import SentenceTransformer

        if num_threads is not None:
            import torch
            torch.set_num_threads(num_threads)
        self.name, self.revision = model_name, revision
        self.max_seq_length, self.device, self.num_threads = max_seq_length, device, num_threads
        self.model = SentenceTransformer(model_name, revision=revision, device=device,
                                         local_files_only=local_files_only)
        self.model.max_seq_length = max_seq_length
        self.dim = self.model.get_sentence_embedding_dimension()
        if self.dim != 1024:
            raise ValueError(f"expected 1024 embedding dimensions, got {self.dim}")
        self._saved_query = lru_cache(maxsize=64)(lambda text: self.encode_documents([text])[0])  # 같은 문장은 한 번만 계산

    def encode_documents(self, texts, batch_size=32):
        if not texts:
            return np.empty((0, self.dim), dtype=np.float32)
        return np.asarray(self.model.encode(texts, batch_size=batch_size, convert_to_numpy=True,
                                           normalize_embeddings=True, show_progress_bar=False), dtype=np.float32)

    def encode_query(self, text):
        return self._saved_query(text).copy()  # 받는 쪽이 값을 고쳐도 저장한 값은 그대로 둔다

    def count_tokens(self, text):
        return len(self.model.tokenizer(text, add_special_tokens=True, truncation=False)["input_ids"])
