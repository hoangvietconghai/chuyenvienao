# -*- coding: utf-8 -*-
"""
server/services/embedding_service.py
====================================
Dịch vụ sinh và tính toán Vector Embedding cho True Hybrid RAG (Multi-Vector Parent Retrieval):
- Động cơ chính: Google Gemini Embedding API (`gemini-embedding-001`, GIỮ NGUYÊN 3.072 chiều).
- Hỗ trợ chuẩn `taskType`:
    + `RETRIEVAL_DOCUMENT` (khi nạp/reindex văn bản vào kho)
    + `RETRIEVAL_QUERY` (khi truy vấn tìm kiếm của cán bộ)
- Hỗ trợ batch API (`batchEmbedContents`) tốc độ cao cho reindex hàng loạt.
- Lưu kèm metadata `(embedding_model, embedding_dim)` để chặn tuyệt đối việc trộn chiều
  giữa Gemini (3.072 chiều) và Ollama fallback (`nomic-embed-text`, 768 chiều).
- Nén vector float32 thành byte BLOB lưu vào SQLite và tính Cosine trên RAM bằng NumPy.
"""

import struct
import time
from typing import List, Optional, Tuple

import httpx

from server.config import (
    GEMINI_API_KEY,
    GEMINI_EMBEDDING_MODEL,
    OLLAMA_BASE_URL,
)
from server.logger import get_logger

logger = get_logger("embedding_service")

OLLAMA_EMBEDDING_MODEL = "nomic-embed-text"
DEFAULT_EMBEDDING_DIM = 3072
TASK_TYPE_DOCUMENT = "RETRIEVAL_DOCUMENT"
TASK_TYPE_QUERY = "RETRIEVAL_QUERY"
VALID_TASK_TYPES = {
    "RETRIEVAL_DOCUMENT",
    "RETRIEVAL_QUERY",
    "SEMANTIC_SIMILARITY",
    "CLASSIFICATION",
    "CLUSTERING",
}

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    np = None  # type: ignore
    HAS_NUMPY = False


def _normalize_gemini_model(model: Optional[str] = None) -> str:
    """Chuẩn hoá tên model Gemini dạng 'models/gemini-embedding-001'."""
    name = (model or GEMINI_EMBEDDING_MODEL or "gemini-embedding-001").strip()
    if not name.startswith("models/"):
        name = f"models/{name}"
    return name


def _short_model_name(model_name: str) -> str:
    """Bỏ tiền tố 'models/' khi lưu metadata gọn vào CSDL."""
    return model_name.replace("models/", "", 1) if model_name.startswith("models/") else model_name


def _normalize_task_type(task_type: Optional[str]) -> str:
    """Chuẩn hoá tham số taskType hợp lệ cho Gemini Embedding API."""
    t = (task_type or TASK_TYPE_DOCUMENT).strip().upper()
    return t if t in VALID_TASK_TYPES else TASK_TYPE_DOCUMENT


def _has_valid_gemini_key() -> bool:
    return bool(GEMINI_API_KEY and len(GEMINI_API_KEY.strip()) > 5 and not GEMINI_API_KEY.strip().startswith("your_"))


def _get_gemini_embedding(
    clean_text: str,
    timeout: float = 10.0,
    task_type: str = TASK_TYPE_DOCUMENT,
    title: Optional[str] = None,
) -> Optional[List[float]]:
    """
    Gọi Google Gemini API (:embedContent) để lấy vector embedding 3.072 chiều
    có gắn tham số `taskType` (RETRIEVAL_DOCUMENT / RETRIEVAL_QUERY).
    """
    if not _has_valid_gemini_key():
        return None

    model_name = _normalize_gemini_model()
    norm_task = _normalize_task_type(task_type)
    url = f"https://generativelanguage.googleapis.com/v1beta/{model_name}:embedContent"
    headers = {
        "x-goog-api-key": GEMINI_API_KEY.strip(),
        "Content-Type": "application/json",
    }
    payload = {
        "model": model_name,
        "content": {
            "parts": [{"text": clean_text}]
        },
        "taskType": norm_task,
    }
    # Gemini API chỉ cho phép trường `title` khi taskType == RETRIEVAL_DOCUMENT
    if norm_task == TASK_TYPE_DOCUMENT and title and title.strip():
        payload["title"] = title.strip()[:120]

    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(url, headers=headers, json=payload)
            if resp.status_code == 200:
                values = resp.json().get("embedding", {}).get("values", [])
                if values and isinstance(values, list):
                    return values
            else:
                logger.debug(f"Gemini embedding API trả HTTP {resp.status_code}: {resp.text[:200]}")
    except Exception as ex:
        logger.debug(f"Lỗi khi kết nối Gemini embedding: {ex}")

    return None


def _get_gemini_embeddings_batch(
    clean_texts: List[str],
    timeout: float = 30.0,
    task_type: str = TASK_TYPE_DOCUMENT,
    titles: Optional[List[Optional[str]]] = None,
    max_retries: int = 3,
) -> Optional[List[List[float]]]:
    """
    Gọi Google Gemini API (:batchEmbedContents) để sinh vector 3.072 chiều cho cả lô văn bản.
    Tự động retry khi gặp HTTP 429/500/503.
    """
    if not _has_valid_gemini_key() or not clean_texts:
        return None

    model_name = _normalize_gemini_model()
    norm_task = _normalize_task_type(task_type)
    url = f"https://generativelanguage.googleapis.com/v1beta/{model_name}:batchEmbedContents"
    headers = {
        "x-goog-api-key": GEMINI_API_KEY.strip(),
        "Content-Type": "application/json",
    }

    requests_list = []
    for idx, txt in enumerate(clean_texts):
        req_item = {
            "model": model_name,
            "content": {"parts": [{"text": txt}]},
            "taskType": norm_task,
        }
        if norm_task == TASK_TYPE_DOCUMENT and titles and idx < len(titles) and titles[idx]:
            req_item["title"] = str(titles[idx]).strip()[:120]
        requests_list.append(req_item)

    payload = {"requests": requests_list}

    for attempt in range(max_retries):
        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(url, headers=headers, json=payload)
                if resp.status_code == 200:
                    embs = resp.json().get("embeddings", [])
                    if len(embs) == len(clean_texts):
                        vectors = [e.get("values", []) for e in embs]
                        if all(v and isinstance(v, list) for v in vectors):
                            return vectors
                elif resp.status_code in (429, 500, 503):
                    wait_s = (15.0 if resp.status_code == 429 else 2.5) * (attempt + 1)
                    logger.warning(f"Gemini batchEmbedContents HTTP {resp.status_code}, chờ {wait_s:.1f}s rồi thử lại...")
                    time.sleep(wait_s)
                    continue
                else:
                    logger.warning(f"Gemini batchEmbedContents HTTP {resp.status_code}: {resp.text[:200]}")
                    return None
        except Exception as ex:
            wait_s = (attempt + 1) * 1.5
            logger.debug(f"Lỗi batchEmbedContents (lần {attempt + 1}): {ex}")
            if attempt + 1 < max_retries:
                time.sleep(wait_s)

    return None


def _get_ollama_embedding(clean_text: str, timeout: float = 5.0) -> Optional[List[float]]:
    """Dự phòng: Gọi Ollama API cục bộ (nomic-embed-text, 768 chiều) nếu Gemini không khả dụng."""
    try:
        base = OLLAMA_BASE_URL.replace("/v1", "").rstrip("/")
        url = f"{base}/api/embeddings"
        payload = {"model": OLLAMA_EMBEDDING_MODEL, "prompt": clean_text}
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(url, json=payload)
            if resp.status_code == 200:
                vec = resp.json().get("embedding", [])
                if vec and isinstance(vec, list):
                    return vec
    except Exception:
        pass
    return None


def pack_embedding(vec: List[float]) -> bytes:
    """Nén danh sách float32 thành byte BLOB nhị phân."""
    return struct.pack(f"{len(vec)}f", *vec)


def get_embedding_with_meta(
    text: str,
    timeout: float = 10.0,
    task_type: str = TASK_TYPE_DOCUMENT,
    title: Optional[str] = None,
    allow_ollama_fallback: bool = True,
    expected_dim: Optional[int] = None,
) -> Tuple[Optional[bytes], str, int]:
    """
    Sinh vector nhúng kèm siêu dữ liệu `(blob, embedding_model, embedding_dim)`.
    - Ưu tiên Google Gemini (`gemini-embedding-001`, 3.072 chiều) với `taskType`.
    - Dự phòng Ollama (`nomic-embed-text`, 768 chiều) chỉ khi được phép và không vi phạm `expected_dim`.
    - Chặn triệt để việc trộn chiều giữa 3.072 và 768.
    """
    if not text or not text.strip():
        return None, "", 0

    clean_text = text.strip()[:8000]

    # 1. Động cơ chính: Gemini Embedding (3.072 chiều)
    vec = _get_gemini_embedding(
        clean_text,
        timeout=timeout,
        task_type=task_type,
        title=title,
    )
    if vec:
        dim = len(vec)
        if expected_dim is None or dim == expected_dim:
            return pack_embedding(vec), _short_model_name(_normalize_gemini_model()), dim
        logger.warning(f"Bỏ qua vector Gemini do lệch chiều: nhận {dim}, kỳ vọng {expected_dim}")

    # 2. Động cơ dự phòng: Ollama Local (768 chiều) — chặn nếu expected_dim != dim
    if allow_ollama_fallback:
        vec_ollama = _get_ollama_embedding(clean_text, timeout=min(timeout, 5.0))
        if vec_ollama:
            dim = len(vec_ollama)
            if expected_dim is None or dim == expected_dim:
                return pack_embedding(vec_ollama), OLLAMA_EMBEDDING_MODEL, dim
            logger.info(
                f"Chặn trộn chiều Ollama ({dim}d) với chỉ mục hiện hành ({expected_dim}d); chuyển sang FTS5 BM25."
            )

    return None, "", 0


def get_embedding(
    text: str,
    timeout: float = 10.0,
    task_type: str = TASK_TYPE_DOCUMENT,
    title: Optional[str] = None,
    expected_dim: Optional[int] = None,
    allow_ollama_fallback: bool = True,
) -> Optional[bytes]:
    """
    Sinh vector nhúng cho 1 đoạn văn bản (tương thích ngược hoàn toàn).
    Trả về bytes (BLOB) float32 để lưu hoặc truy vấn.
    """
    blob, _, _ = get_embedding_with_meta(
        text=text,
        timeout=timeout,
        task_type=task_type,
        title=title,
        allow_ollama_fallback=allow_ollama_fallback,
        expected_dim=expected_dim,
    )
    return blob


def get_embeddings_batch(
    texts: List[str],
    timeout: float = 30.0,
    task_type: str = TASK_TYPE_DOCUMENT,
    titles: Optional[List[Optional[str]]] = None,
    batch_size: int = 25,
    allow_ollama_fallback: bool = False,
) -> List[Tuple[Optional[bytes], str, int]]:
    """
    Sinh vector nhúng hàng loạt cho danh sách đoạn văn bản (trả về danh sách `(blob, model, dim)`).
    Sử dụng Gemini `:batchEmbedContents` theo lô `batch_size`, tự fallback sang gọi đơn lẻ nếu lô lỗi.
    """
    if not texts:
        return []

    results: List[Tuple[Optional[bytes], str, int]] = [(None, "", 0)] * len(texts)
    model_short = _short_model_name(_normalize_gemini_model())

    for start in range(0, len(texts), max(1, batch_size)):
        end = min(len(texts), start + max(1, batch_size))
        slice_texts = [t.strip()[:8000] if t and t.strip() else " " for t in texts[start:end]]
        slice_titles = titles[start:end] if titles else None

        batch_vecs = _get_gemini_embeddings_batch(
            slice_texts,
            timeout=timeout,
            task_type=task_type,
            titles=slice_titles,
        )
        if batch_vecs and len(batch_vecs) == len(slice_texts):
            for offset, vec in enumerate(batch_vecs):
                if texts[start + offset] and texts[start + offset].strip() and vec:
                    results[start + offset] = (pack_embedding(vec), model_short, len(vec))
        else:
            # Fallback gọi tuần tự từng đoạn trong lô
            for offset, raw_txt in enumerate(texts[start:end]):
                t_item = slice_titles[offset] if slice_titles and offset < len(slice_titles) else None
                results[start + offset] = get_embedding_with_meta(
                    raw_txt,
                    timeout=10.0,
                    task_type=task_type,
                    title=t_item,
                    allow_ollama_fallback=allow_ollama_fallback,
                )

    return results


def unpack_embedding(blob: Optional[bytes]) -> List[float]:
    """Giải nén byte BLOB từ SQLite thành danh sách float32."""
    if not blob:
        return []
    try:
        num_floats = len(blob) // 4
        if num_floats <= 0:
            return []
        return list(struct.unpack(f"{num_floats}f", blob))
    except Exception:
        return []


def blob_to_numpy(blob: Optional[bytes]) -> Optional["np.ndarray"]:
    """Giải nén trực tiếp byte BLOB sang mảng NumPy float32 không sao chép thừa."""
    if not blob or not HAS_NUMPY or len(blob) % 4 != 0 or len(blob) == 0:
        return None
    try:
        return np.frombuffer(blob, dtype=np.float32)
    except Exception:
        return None


def cosine_similarity(v1: List[float], v2: List[float]) -> float:
    """Tính độ tương đồng Cosine giữa 2 vector (chặn tự động nếu lệch chiều)."""
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0

    if HAS_NUMPY:
        arr1 = np.asarray(v1, dtype=np.float32)
        arr2 = np.asarray(v2, dtype=np.float32)
        norm1 = float(np.linalg.norm(arr1))
        norm2 = float(np.linalg.norm(arr2))
        if norm1 == 0.0 or norm2 == 0.0:
            return 0.0
        return float(np.dot(arr1, arr2) / (norm1 * norm2))

    dot_product = sum(a * b for a, b in zip(v1, v2))
    norm_a = sum(a * a for a in v1) ** 0.5
    norm_b = sum(b * b for b in v2) ** 0.5
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot_product / (norm_a * norm_b)
