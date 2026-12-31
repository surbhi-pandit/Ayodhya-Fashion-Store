"""Lightweight HTTP client for Jina Embeddings API (zero PyTorch / local RAM).

Compatible with LangChain Chroma via `embed_documents` (task='retrieval.passage')
and `embed_query` (task='retrieval.query').
"""

from __future__ import annotations

import requests

JINA_EMBEDDINGS_URL = 'https://api.jina.ai/v1/embeddings'
DEFAULT_JINA_MODEL = 'jina-embeddings-v5.1-omni-nano'
DEFAULT_JINA_DIMENSIONS = 768


class JinaEmbeddings:
    """Minimal LangChain-compatible embedding wrapper using Jina AI HTTPS API."""

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_JINA_MODEL,
        dimensions: int | None = DEFAULT_JINA_DIMENSIONS,
        timeout: int = 30,
        batch_size: int = 32,
    ):
        if not (api_key or '').strip():
            raise ValueError('JINA_API_KEY is required for JinaEmbeddings.')
        self.api_key = api_key.strip()
        self.model = model
        self.dimensions = dimensions
        self.timeout = timeout
        self.batch_size = max(1, batch_size)

    def _request_embeddings(self, texts: list[str], task: str) -> list[list[float]]:
        if not texts:
            return []

        headers = {
            'Authorization': f'Bearer {self.api_key}',
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        }
        all_vectors: list[list[float]] = []

        for start in range(0, len(texts), self.batch_size):
            batch = texts[start:start + self.batch_size]
            payload: dict = {
                'model': self.model,
                'task': task,
                'input': batch,
            }
            if self.dimensions:
                payload['dimensions'] = int(self.dimensions)

            resp = requests.post(
                JINA_EMBEDDINGS_URL,
                headers=headers,
                json=payload,
                timeout=self.timeout,
            )
            if not resp.ok:
                snippet = resp.text[:300]
                raise RuntimeError(f'Jina Embeddings API error ({resp.status_code}): {snippet}')

            data = resp.json()
            items = data.get('data') or []
            if len(items) != len(batch):
                raise RuntimeError(
                    f'Jina Embeddings API returned {len(items)} vectors for {len(batch)} inputs.'
                )
            items_sorted = sorted(items, key=lambda x: x.get('index', 0))
            all_vectors.extend([item['embedding'] for item in items_sorted])

        return all_vectors

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._request_embeddings(list(texts), task='retrieval.passage')

    def embed_query(self, text: str) -> list[float]:
        return self._request_embeddings([text], task='retrieval.query')[0]
