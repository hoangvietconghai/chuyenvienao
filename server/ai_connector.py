#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
server/ai_connector.py
======================
Bộ kết nối DeepSeek API chuyên sâu dành cho Văn phòng Đảng uỷ xã Công Hải.
Hỗ trợ:
- Gọi API chuẩn OpenAI-compatible (`https://api.deepseek.com/chat/completions`).
- Tự động bóc tách và sửa chữa cú pháp JSON đầu ra (JSON Repair).
- Nhiệt độ thấp (0.1) chống bịa đặt (Anti-Hallucination).
- Xử lý timeout và thử lại tự động (Retry).
- Báo lỗi rõ ràng khi chưa nhập API key hoặc API quá tải.
"""

import asyncio
import json
import logging
import re
import time
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple, Union

import httpx

from server.config import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MODEL,
    DEEPSEEK_REASONER_MODEL,
    ENABLE_WEB_SEARCH,
)

from server.logger import get_logger

logger = get_logger("ai_connector")

# Danh sách mô hình Gemini đang hoạt động ổn định (đã loại bỏ gemini-2.0-flash & gemini-1.5-flash trả 404)
GEMINI_CHAT_FALLBACK_MODELS: Tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-3.1-flash-lite",
)

GEMINI_VISION_FALLBACK_MODELS: Tuple[str, ...] = (
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3.5-flash-lite",
)

# Từ khoá dấu hiệu câu hỏi cần tra cứu Internet / văn bản pháp luật thời sự ngoài kho nội bộ
_WEB_SEARCH_TRIGGER_KEYWORDS: Tuple[str, ...] = (
    "mới nhất", "hiện nay", "hiện hành", "tra cứu mạng", "tìm trên mạng", "internet", "google",
    "tin tức", "thời sự", "thời tiết", "tỷ giá", "giá cả", "luật ", "nghị định", "thông tư",
    "quy định mới", "chính sách mới", "hướng dẫn của trung ương", "bộ nội vụ", "chính phủ",
    "quốc hội", "bộ chính trị", "ban bí thư", "tỉnh khánh hoà mới", "cập nhật năm",
)

# Dấu hiệu tác vụ nội bộ thuần túy (đã nạp RAG/soạn thảo văn bản) không cần gọi Google Search Grounding
_INTERNAL_ONLY_HINTS: Tuple[str, ...] = (
    "soạn thảo", "dự thảo", "thẩm định", "xuất word", "chỉnh sửa văn bản",
    "tóm tắt văn bản đính kèm", "báo cáo tuần", "báo cáo tháng", "công văn giao việc",
)


def should_enable_web_search(messages: List[Dict[str, str]], json_mode: bool = False) -> bool:
    """
    Quyết định thông minh có kích hoạt Google Search Grounding hay không:
    - Tắt khi ENABLE_WEB_SEARCH=False hoặc json_mode=True (tránh xung đột định dạng & tiết kiệm quota).
    - Chỉ bật khi câu hỏi cuối cùng của người dùng thực sự có nhu cầu tra cứu thông tin thời sự/pháp luật ngoài kho nội bộ.
    """
    if not ENABLE_WEB_SEARCH or json_mode:
        return False

    last_user_text = ""
    for m in reversed(messages or []):
        if m.get("role") == "user":
            content = m.get("content", "")
            if isinstance(content, list):
                last_user_text = " ".join(
                    str(p.get("text", "")) for p in content if isinstance(p, dict)
                )
            else:
                last_user_text = str(content or "")
            break

    low = last_user_text.strip().lower()
    if not low or len(low) < 8:
        return False

    # Nếu câu hỏi chủ yếu là soạn thảo/thẩm định nội bộ và không yêu cầu rõ tra cứu mạng -> tắt Grounding
    explicit_web = any(k in low for k in ("tra cứu mạng", "tìm trên mạng", "internet", "google", "mới nhất", "thời sự", "tin tức"))
    if not explicit_web and any(h in low for h in _INTERNAL_ONLY_HINTS):
        return False

    return any(k in low for k in _WEB_SEARCH_TRIGGER_KEYWORDS)


def extract_clean_json(text: str) -> str:
    """
    Bóc tách chuỗi JSON sạch từ phản hồi của LLM (loại bỏ thẻ suy luận <think>...</think> của DeepSeek-R1,
    markdown block ```json ... ```, khoảng trắng thừa hoặc văn bản giải thích ngoài lề).
    """
    text = text.strip()

    # 0. Loại bỏ khối suy luận <think>...</think> của mô hình Reasoning (DeepSeek-R1)
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()

    # 1. Bóc tách khỏi khối markdown ```json ... ``` hoặc ``` ... ```
    md_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if md_match:
        text = md_match.group(1).strip()

    # 2. Tìm điểm bắt đầu { và kết thúc } hoặc [ và ]
    start_brace = text.find("{")
    start_bracket = text.find("[")

    if start_brace != -1 and (start_bracket == -1 or start_brace < start_bracket):
        end_brace = text.rfind("}")
        if end_brace != -1:
            text = text[start_brace : end_brace + 1]
    elif start_bracket != -1:
        end_bracket = text.rfind("]")
        if end_bracket != -1:
            text = text[start_bracket : end_bracket + 1]

    # 3. Sửa lỗi trailing commas phổ biến của LLM (ví dụ: {"a": 1, })
    text = re.sub(r",\s*([\}\]])", r"\1", text)

    return text


def auto_close_json(text: str) -> str:
    """Tự động đóng dấu ngoặc kép, ngoặc nhọn, ngoặc vuông nếu chuỗi JSON bị ngắt giữa chừng."""
    in_string = False
    escape = False
    stack = []
    
    for char in text:
        if escape:
            escape = False
            continue
        if char == "\\":
            escape = True
            continue
        if char == '"':
            in_string = not in_string
            continue
        if not in_string:
            if char in ("{", "["):
                stack.append("}" if char == "{" else "]")
            elif char in ("}", "]"):
                if stack and stack[-1] == char:
                    stack.pop()
    
    fixed = text
    if in_string:
        fixed += '"'
    while stack:
        fixed += stack.pop()
    return fixed


def repair_and_parse_json(text: str) -> Union[Dict[str, Any], List[Any]]:
    """Cố gắng phân tích chuỗi JSON, tự động sửa các lỗi cú pháp thông thường, unescaped quotes và đóng ngoặc thiếu."""
    clean_text = extract_clean_json(text)
    # Lần 1: Thử parse trực tiếp với strict=False (cho phép unescaped newlines/tabs trong chuỗi)
    try:
        return json.loads(clean_text, strict=False)
    except Exception as err:
        logger.warning(f"Lần 1 decode JSON thất bại ({err}), tiến hành sửa sâu...")

    # Lần 2: Sửa dấu nháy đơn thành dấu nháy kép cho JSON keys
    fixed = re.sub(r"([{,]\s*)'([a-zA-Z0-9_]+)'\s*:", r'\1"\2":', clean_text)
    
    # Sửa lỗi dấu nháy kép unescaped bên trong giá trị chuỗi (ví dụ: "nguyên tắc "6 rõ"...")
    lines = fixed.split("\n")
    fixed_lines = []
    for line in lines:
        m_kv = re.match(r'^(\s*"[^"]+"\s*:\s*")(.*)("(?:\s*,)?\s*)$', line)
        if m_kv:
            prefix, content, suffix = m_kv.groups()
            fixed_content = re.sub(r'(?<!\\)"', r"'", content)
            fixed_lines.append(f"{prefix}{fixed_content}{suffix}")
            continue

        m_arr = re.match(r'^(\s*")(.*)("(?:\s*,)?\s*)$', line)
        if m_arr:
            prefix, content, suffix = m_arr.groups()
            fixed_content = re.sub(r'(?<!\\)"', r"'", content)
            fixed_lines.append(f"{prefix}{fixed_content}{suffix}")
            continue

        fixed_lines.append(line)

    fixed = "\n".join(fixed_lines)
    fixed = re.sub(r",\s*([\}\]])", r"\1", fixed)

    try:
        return json.loads(fixed, strict=False)
    except Exception:
        pass

    # Lần 3: Thử tự động đóng ngoặc nếu bị cắt cụt do giới hạn token
    try:
        closed = auto_close_json(fixed)
        return json.loads(closed, strict=False)
    except Exception:
        pass

    # Lần 4: Thử đóng ngoặc trên clean_text gốc
    try:
        closed = auto_close_json(clean_text)
        return json.loads(closed, strict=False)
    except Exception:
        raise ValueError(f"Không thể phân tích cú pháp phản hồi từ mô hình AI thành JSON: {text[:300]}...")


def convert_messages_to_gemini(
    messages: List[Dict[str, str]],
) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Chuyển đổi danh sách tin nhắn chuẩn OpenAI (role: system/user/assistant)
    thành định dạng Gemini Native REST API (system_instruction + contents).
    Tự động gộp các tin nhắn cùng role liên tiếp để Gemini không báo lỗi HTTP 400.
    """
    system_text_parts = []
    contents = []

    for m in messages:
        role = m.get("role", "user")
        content = m.get("content", "")
        if not content:
            continue

        if role == "system":
            system_text_parts.append(content)
        else:
            gemini_role = "user" if role == "user" else "model"
            if contents and contents[-1]["role"] == gemini_role:
                contents[-1]["parts"][0]["text"] += f"\n\n{content}"
            else:
                contents.append({
                    "role": gemini_role,
                    "parts": [{"text": content}],
                })

    if contents and contents[0]["role"] == "model":
        contents.insert(0, {"role": "user", "parts": [{"text": "Bắt đầu hội thoại."}]})
    elif not contents:
        contents.append({"role": "user", "parts": [{"text": "Xin chào."}]})

    system_instruction = None
    if system_text_parts:
        system_instruction = {"parts": [{"text": "\n\n".join(system_text_parts)}]}

    return system_instruction, contents


def extract_web_sources(grounding_metadata: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Trích xuất danh sách nguồn bài viết từ groundingMetadata của Google Search Grounding."""
    if not grounding_metadata:
        return []
    sources = []
    seen_urls = set()
    for chunk in grounding_metadata.get("groundingChunks", []):
        web = chunk.get("web")
        if web and web.get("uri"):
            uri = web["uri"]
            if uri not in seen_urls:
                seen_urls.add(uri)
                sources.append({
                    "title": web.get("title") or "Nguồn Internet",
                    "url": uri,
                })
    return sources


class DeepSeekClient:
    """
    Bộ điều phối AI đa tầng thông minh (Multi-Provider AI Orchestrator):
    - Động cơ chính (Primary Engine): Google Gemini (Gemini 3.5 Flash Lite / 2.5 Flash) — Siêu tốc, 1M context, miễn phí 500 RPD.
    - Động cơ dự phòng (Fallback Engine): DeepSeek Cloud (deepseek-chat / 671B) — Tự động kích hoạt khi Gemini chạm hạn ngạch hoặc quá tải.
    - Động cơ nội bộ (Local Offline Engine): Ollama Local (Qwen 2.5 / DeepSeek-R1) — Bảo mật 100% khi không có Internet.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: float = 180.0,
    ):
        from server.config import (
            ACTIVE_PROVIDER,
            DEEPSEEK_API_KEY,
            DEEPSEEK_BASE_URL,
            DEEPSEEK_MODEL,
            DEEPSEEK_REASONER_MODEL,
            GEMINI_API_KEY,
            GEMINI_BASE_URL,
            DEFAULT_GEMINI_MODEL,
            CLOUD_DEEPSEEK_API_KEY,
            CLOUD_DEEPSEEK_BASE_URL,
            CLOUD_DEEPSEEK_MODEL,
            CLOUD_DEEPSEEK_REASONER_MODEL,
            OLLAMA_BASE_URL,
            DEFAULT_LOCAL_MODEL,
        )

        self.provider = ACTIVE_PROVIDER
        self.api_key = api_key or DEEPSEEK_API_KEY
        self.base_url = (base_url or DEEPSEEK_BASE_URL).rstrip("/")
        self.model = model or DEEPSEEK_MODEL
        self.timeout = timeout

        # Cấu hình cụ thể cho từng nhà cung cấp
        self.gemini_key = GEMINI_API_KEY
        self.gemini_base_url = GEMINI_BASE_URL.rstrip("/")
        self.gemini_model = DEFAULT_GEMINI_MODEL

        self.deepseek_key = CLOUD_DEEPSEEK_API_KEY
        self.deepseek_base_url = CLOUD_DEEPSEEK_BASE_URL.rstrip("/")
        self.deepseek_model = CLOUD_DEEPSEEK_MODEL
        self.deepseek_reasoner_model = CLOUD_DEEPSEEK_REASONER_MODEL

        self.ollama_base_url = OLLAMA_BASE_URL.rstrip("/")
        self.ollama_model = DEFAULT_LOCAL_MODEL

        # Lưu vết nguồn tra cứu Internet từ Google Search Grounding
        self.last_web_sources: List[Dict[str, str]] = []
        self.last_grounding_metadata: Optional[Dict[str, Any]] = None

    def get_last_web_sources(self) -> List[Dict[str, str]]:
        """Trả về danh sách nguồn tra cứu Internet thu được từ Google Search trong lượt gọi gần nhất."""
        return list(self.last_web_sources or [])

    def _has_valid_key(self, key: Optional[str]) -> bool:
        """Kiểm tra tính hợp lệ của API Key."""
        return bool(key and len(key.strip()) > 5 and not key.strip().startswith("your_"))

    def is_local(self) -> bool:
        """Kiểm tra xem đang kết nối với máy chủ Local (Ollama/vLLM) hay Cloud."""
        url = self.base_url.lower()
        return self.provider == "local" or "11434" in url or "localhost" in url or "127.0.0.1" in url

    def is_gemini(self) -> bool:
        """Kiểm tra xem mô hình hiện tại có thuộc Google Gemini hay không."""
        return (
            self.provider == "gemini"
            or "gemini" in self.model.lower()
            or "generativelanguage" in self.base_url.lower()
        )

    def is_configured(self) -> bool:
        """Kiểm tra xem hệ thống đã có ít nhất một mô hình AI sẵn sàng (Gemini, DeepSeek hoặc Local Ollama)."""
        if self.is_local():
            return True
        if self.is_gemini():
            if self._has_valid_key(self.api_key or self.gemini_key):
                return True
            return self._has_valid_key(self.deepseek_key)
        # DeepSeek Cloud
        if self._has_valid_key(self.api_key or self.deepseek_key):
            return True
        return self._has_valid_key(self.gemini_key)

    def switch_model(self, model_id: str, provider: Optional[str] = None) -> Dict[str, Any]:
        """Chuyển đổi mô hình đang chạy động ngay trong thời gian thực."""
        from server.config import (
            OLLAMA_BASE_URL,
            CLOUD_DEEPSEEK_BASE_URL as CLOUD_URL,
            CLOUD_DEEPSEEK_API_KEY as CLOUD_KEY,
            GEMINI_BASE_URL,
            GEMINI_API_KEY,
        )

        self.model = model_id
        mid = model_id.lower()

        if provider == "gemini" or (provider is None and "gemini" in mid):
            self.provider = "gemini"
            self.base_url = GEMINI_BASE_URL.rstrip("/")
            self.api_key = GEMINI_API_KEY or self.gemini_key
        elif provider == "local" or (provider is None and ("qwen" in mid or "r1" in mid or "oss" in mid or "ollama" in mid)):
            self.provider = "local"
            self.base_url = OLLAMA_BASE_URL.rstrip("/")
            self.api_key = "ollama"
        else:
            self.provider = "cloud"
            self.base_url = CLOUD_URL.rstrip("/")
            self.api_key = CLOUD_KEY or self.deepseek_key

        logger.info(f"Đã chuyển đổi sang mô hình: {self.model} (Provider: {self.provider}, Base URL: {self.base_url})")
        return {
            "model": self.model,
            "provider": self.provider,
            "base_url": self.base_url,
            "is_local": self.is_local(),
            "is_gemini": self.is_gemini(),
        }

    async def _execute_openai_call(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        api_key: str,
        model: str,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> Tuple[str, Dict[str, Any], Optional[str]]:
        """Gửi request chuẩn OpenAI-compatible tới endpoint `/chat/completions`."""
        endpoint = f"{base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key.strip()}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        response = await client.post(endpoint, headers=headers, json=payload)
        if response.status_code == 200:
            data = response.json()
            choice = data["choices"][0]
            raw_content = choice["message"]["content"] or ""
            finish_reason = choice.get("finish_reason")
            usage = data.get("usage", {})
            return raw_content, usage, finish_reason

        raise httpx.HTTPStatusError(
            message=f"HTTP {response.status_code}: {response.text[:300]}",
            request=response.request,
            response=response,
        )

    async def _execute_openai_stream(
        self,
        client: httpx.AsyncClient,
        base_url: str,
        api_key: str,
        model: str,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> AsyncGenerator[str, None]:
        """Gửi request chuẩn OpenAI-compatible dạng SSE Stream và yield từng chunk văn bản."""
        endpoint = f"{base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key.strip()}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }

        async with client.stream("POST", endpoint, headers=headers, json=payload) as response:
            if response.status_code != 200:
                body = await response.aread()
                raise httpx.HTTPStatusError(
                    message=f"HTTP {response.status_code}: {body.decode('utf-8', errors='ignore')[:300]}",
                    request=response.request,
                    response=response,
                )
            async for line in response.aiter_lines():
                line = line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk_json = json.loads(data_str)
                    choices = chunk_json.get("choices", [])
                    if choices:
                        delta = choices[0].get("delta", {})
                        content = delta.get("content", "")
                        if content:
                            yield content
                except Exception:
                    continue

    async def _execute_gemini_native_call(
        self,
        client: httpx.AsyncClient,
        api_key: str,
        model: str,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int,
        enable_search: bool = True,
        json_mode: bool = False,
    ) -> Tuple[str, Dict[str, Any], Optional[Dict[str, Any]]]:
        """Gửi request trực tiếp tới Google Gemini Native REST API với Google Search Grounding."""
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        headers = {
            "x-goog-api-key": api_key.strip(),
            "Content-Type": "application/json",
        }
        system_instruction, contents = convert_messages_to_gemini(messages)
        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_instruction:
            payload["system_instruction"] = system_instruction
        if json_mode:
            payload["generationConfig"]["responseMimeType"] = "application/json"
        elif enable_search and ENABLE_WEB_SEARCH:
            payload["tools"] = [{"google_search": {}}]

        response = await client.post(endpoint, headers=headers, json=payload)
        if response.status_code == 200:
            data = response.json()
            candidates = data.get("candidates", [])
            if not candidates:
                return "", {}, None
            candidate = candidates[0]
            parts = candidate.get("content", {}).get("parts", [])
            raw_content = "".join(p.get("text", "") for p in parts)
            grounding_meta = candidate.get("groundingMetadata")
            usage_meta = data.get("usageMetadata", {})
            usage = {
                "prompt_tokens": usage_meta.get("promptTokenCount", 0),
                "completion_tokens": usage_meta.get("candidatesTokenCount", 0),
            }
            if grounding_meta:
                self.last_grounding_metadata = grounding_meta
                self.last_web_sources = extract_web_sources(grounding_meta)
            return raw_content, usage, grounding_meta

        raise httpx.HTTPStatusError(
            message=f"Gemini Native HTTP {response.status_code}: {response.text[:300]}",
            request=response.request,
            response=response,
        )

    async def _execute_gemini_native_stream(
        self,
        client: httpx.AsyncClient,
        api_key: str,
        model: str,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int,
        enable_search: bool = True,
    ) -> AsyncGenerator[str, None]:
        """Streaming phản hồi qua Gemini Native REST API dạng SSE với Google Search Grounding."""
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse"
        headers = {
            "x-goog-api-key": api_key.strip(),
            "Content-Type": "application/json",
        }
        system_instruction, contents = convert_messages_to_gemini(messages)
        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system_instruction:
            payload["system_instruction"] = system_instruction
        if enable_search and ENABLE_WEB_SEARCH:
            payload["tools"] = [{"google_search": {}}]

        async with client.stream("POST", endpoint, headers=headers, json=payload) as response:
            if response.status_code != 200:
                body = await response.aread()
                raise httpx.HTTPStatusError(
                    message=f"Gemini Stream HTTP {response.status_code}: {body.decode('utf-8', errors='ignore')[:300]}",
                    request=response.request,
                    response=response,
                )
            async for line in response.aiter_lines():
                line = line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                try:
                    chunk_json = json.loads(data_str)
                    candidates = chunk_json.get("candidates", [])
                    if candidates:
                        cand = candidates[0]
                        parts = cand.get("content", {}).get("parts", [])
                        txt = "".join(p.get("text", "") for p in parts)
                        if txt:
                            yield txt
                        gm = cand.get("groundingMetadata")
                        if gm:
                            self.last_grounding_metadata = gm
                            self.last_web_sources = extract_web_sources(gm)
                except Exception:
                    continue

    async def call_chat_async(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.1,
        max_tokens: int = 8192,
        json_mode: bool = True,
        use_reasoner: bool = False,
    ) -> Dict[str, Any]:
        """
        Gọi AI API bất đồng bộ với cơ chế Failover Động cơ Kép (Dual-Engine):
        1. Ưu tiên gọi mô hình đã chọn (mặc định Gemini Flash Lite).
        2. Nếu gặp lỗi quá tải / chạm hạn ngạch (429, 503, timeout), tự động chuyển sang Động cơ dự phòng (DeepSeek Cloud).
        """
        if not self.is_configured():
            raise ValueError(
                "Chưa cấu hình API Key cho Chuyên viên Ảo. "
                "Đồng chí vui lòng điền GEMINI_API_KEY hoặc DEEPSEEK_API_KEY trong tệp .env."
            )

        selected_model = (
            self.deepseek_reasoner_model if (use_reasoner and not self.is_gemini()) else self.model
        )

        # ----------------------------------------------------------------------
        # LUỒNG 1: MÔ HÌNH CỤC BỘ LOCAL (OLLAMA / GPU RTX 3060)
        # ----------------------------------------------------------------------
        if self.is_local():
            endpoint = self.base_url.replace("/v1", "").rstrip("/") + "/api/chat"
            model_lower = selected_model.lower()

            if "14b" in model_lower or "20b" in model_lower:
                max_model_ctx = 8192
                pred_tokens = min(3072, max_tokens)
            elif "7b" in model_lower or "8b" in model_lower:
                max_model_ctx = 16384
                pred_tokens = min(4096, max_tokens)
            else:
                max_model_ctx = 32768
                pred_tokens = max_tokens

            max_input_chars = int((max_model_ctx - pred_tokens - 512) * 3.0)
            processed_messages = []
            for m in messages:
                content = m.get("content", "")
                if len(content) > max_input_chars:
                    half = max_input_chars // 2
                    content = (
                        content[:half]
                        + "\n\n... [Văn phòng Đảng uỷ: Nội dung giữa đã được lược bớt để đảm bảo dung lượng xử lý] ...\n\n"
                        + content[-half:]
                    )
                processed_messages.append({"role": m.get("role", "user"), "content": content})

            total_chars = sum(len(m.get("content", "")) for m in processed_messages)
            estimated_input_tokens = int(total_chars / 3.2)
            needed_ctx = min(max_model_ctx, max(4096, estimated_input_tokens + pred_tokens + 256))

            payload = {
                "model": selected_model,
                "messages": processed_messages,
                "stream": False,
                "options": {
                    "temperature": temperature,
                    "num_ctx": needed_ctx,
                    "num_predict": pred_tokens,
                },
            }
            if json_mode and "r1" not in selected_model.lower():
                payload["format"] = "json"

            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(endpoint, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    raw_content = data.get("message", {}).get("content", "") or ""
                    finish_reason = data.get("done_reason", "stop")
                    usage = {
                        "prompt_tokens": data.get("prompt_eval_count", 0),
                        "completion_tokens": data.get("eval_count", 0),
                    }
                    if json_mode:
                        parsed = repair_and_parse_json(raw_content)
                        return {
                            "success": True,
                            "data": parsed,
                            "raw_content": raw_content,
                            "model": selected_model,
                            "provider": "local",
                            "usage": usage,
                        }
                    return {
                        "success": True,
                        "content": raw_content,
                        "model": selected_model,
                        "provider": "local",
                        "usage": usage,
                    }
                raise RuntimeError(f"Ollama trả mã lỗi {resp.status_code}: {resp.text[:300]}")

        # ----------------------------------------------------------------------
        # LUỒNG 2: MÔ HÌNH ĐÁM MÂY (GEMINI CHÍNH HOẶC DEEPSEEK CLOUD DỰ PHÒNG)
        # ----------------------------------------------------------------------
        primary_provider = "gemini" if self.is_gemini() else "cloud"

        # Tự động điều hướng thông minh nếu provider được chọn chưa có Key nhưng provider kia có Key
        if primary_provider == "cloud" and not self._has_valid_key(self.api_key) and not self._has_valid_key(self.deepseek_key):
            if self._has_valid_key(self.gemini_key):
                logger.info("Chưa có DEEPSEEK_API_KEY, tự động chuyển hướng sang Google Gemini...")
                primary_provider = "gemini"
                selected_model = self.gemini_model
        elif primary_provider == "gemini" and not self._has_valid_key(self.api_key) and not self._has_valid_key(self.gemini_key):
            if self._has_valid_key(self.deepseek_key):
                logger.info("Chưa có GEMINI_API_KEY, tự động chuyển hướng sang DeepSeek Cloud...")
                primary_provider = "cloud"
                selected_model = self.deepseek_model

        active_key = (
            self.gemini_key if primary_provider == "gemini"
            else (self.deepseek_key if self._has_valid_key(self.deepseek_key) else self.api_key)
        )
        active_base = self.gemini_base_url if primary_provider == "gemini" else self.deepseek_base_url

        # Danh sách model Gemini hợp lệ (ưu tiên model đang chọn, loại bỏ 2.0-flash / 1.5-flash đã ngừng hỗ trợ 404)
        gemini_candidate_models = [selected_model]
        if primary_provider == "gemini":
            for alt in GEMINI_CHAT_FALLBACK_MODELS:
                if alt not in gemini_candidate_models:
                    gemini_candidate_models.append(alt)

        use_web_search = should_enable_web_search(messages, json_mode=json_mode)

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            last_error = None
            success = False
            raw_content, usage, finish_reason = "", {}, None
            self.last_web_sources = []
            self.last_grounding_metadata = None

            # Thử gọi Động cơ chính (Primary)
            for attempt_model in (gemini_candidate_models if primary_provider == "gemini" else [selected_model]):
                try:
                    if primary_provider == "gemini":
                        try:
                            raw_content, usage, _ = await self._execute_gemini_native_call(
                                client=client,
                                api_key=active_key,
                                model=attempt_model,
                                messages=messages,
                                temperature=temperature,
                                max_tokens=max_tokens,
                                enable_search=use_web_search,
                                json_mode=json_mode,
                            )
                        except httpx.HTTPStatusError as search_err:
                            # Nếu bị 429 do hạn mức Google Search Grounding -> thử lại ngay không bật Search trên cùng model
                            if use_web_search and search_err.response.status_code == 429:
                                logger.warning(
                                    f"Gemini ({attempt_model}) trả 429 khi bật Google Search Grounding; "
                                    "tự động hạ tải gọi lại không dùng Search..."
                                )
                                use_web_search = False
                                raw_content, usage, _ = await self._execute_gemini_native_call(
                                    client=client,
                                    api_key=active_key,
                                    model=attempt_model,
                                    messages=messages,
                                    temperature=temperature,
                                    max_tokens=max_tokens,
                                    enable_search=False,
                                    json_mode=json_mode,
                                )
                            else:
                                raise
                        finish_reason = "stop"
                    else:
                        raw_content, usage, finish_reason = await self._execute_openai_call(
                            client=client,
                            base_url=active_base,
                            api_key=active_key,
                            model=attempt_model,
                            messages=messages,
                            temperature=temperature,
                            max_tokens=max_tokens,
                            json_mode=json_mode,
                        )
                    selected_model = attempt_model
                    success = True
                    break
                except httpx.HTTPStatusError as http_err:
                    status_code = http_err.response.status_code
                    last_error = f"HTTP {status_code}"
                    if status_code == 404 and primary_provider == "gemini":
                        # Tên model chưa kích hoạt trên key này -> thử model Gemini tiếp theo
                        logger.info(f"Mô hình {attempt_model} chưa khả dụng (404), thử chuyển sang {gemini_candidate_models}...")
                        continue
                    if status_code in (429, 500, 502, 503, 504):
                        logger.warning(f"Động cơ chính {primary_provider} ({attempt_model}) trả mã {status_code}. Thử mô hình tiếp theo hoặc phương án dự phòng...")
                        if primary_provider == "gemini":
                            continue
                        break
                    # Lỗi 401 hoặc 402
                    break
                except Exception as ex:
                    last_error = str(ex)
                    logger.warning(f"Lỗi khi kết nối động cơ chính {primary_provider}: {ex}")
                    break

            # ------------------------------------------------------------------
            # CƠ CHẾ TỰ ĐỘNG CHUYỂN SANG ĐỘNG CƠ DỰ PHÒNG (FAILOVER FALLBACK)
            # ------------------------------------------------------------------
            fallback_used = False
            fallback_provider = None

            if not success:
                # Nếu Gemini gặp sự cố -> Chuyển sang DeepSeek Cloud
                if primary_provider == "gemini" and self._has_valid_key(self.deepseek_key):
                    logger.warning(
                        f"⚠️ Động cơ chính Gemini không khả dụng ({last_error}). "
                        f"🔄 ĐANG TỰ ĐỘNG KÍCH HOẠT ĐỘNG CƠ DỰ PHÒNG: DeepSeek Cloud ({self.deepseek_model})..."
                    )
                    try:
                        raw_content, usage, finish_reason = await self._execute_openai_call(
                            client=client,
                            base_url=self.deepseek_base_url,
                            api_key=self.deepseek_key,
                            model=self.deepseek_model,
                            messages=messages,
                            temperature=temperature,
                            max_tokens=max_tokens,
                            json_mode=json_mode,
                        )
                        selected_model = self.deepseek_model
                        primary_provider = "cloud"
                        success = True
                        fallback_used = True
                        fallback_provider = "DeepSeek Cloud (671B)"
                        logger.info("✅ Động cơ dự phòng DeepSeek đã phản hồi thành công!")
                    except Exception as fb_err:
                        last_error = f"Cả Gemini và DeepSeek đều gặp lỗi: {fb_err}"

                # Nếu DeepSeek gặp sự cố -> Chuyển sang Google Gemini
                elif primary_provider == "cloud" and self._has_valid_key(self.gemini_key):
                    logger.warning(
                        f"⚠️ Động cơ DeepSeek không khả dụng ({last_error}). "
                        f"🔄 ĐANG TỰ ĐỘNG KÍCH HOẠT ĐỘNG CƠ DỰ PHÒNG: Google Gemini ({self.gemini_model})..."
                    )
                    try:
                        raw_content, usage, finish_reason = await self._execute_openai_call(
                            client=client,
                            base_url=self.gemini_base_url,
                            api_key=self.gemini_key,
                            model=self.gemini_model,
                            messages=messages,
                            temperature=temperature,
                            max_tokens=max_tokens,
                            json_mode=json_mode,
                        )
                        selected_model = self.gemini_model
                        primary_provider = "gemini"
                        success = True
                        fallback_used = True
                        fallback_provider = "Google Gemini Flash"
                        logger.info("✅ Động cơ dự phòng Gemini đã phản hồi thành công!")
                    except Exception as fb_err:
                        last_error = f"Cả DeepSeek và Gemini đều gặp lỗi: {fb_err}"

            if not success:
                raise RuntimeError(
                    f"Không thể kết nối với máy chủ AI ({primary_provider}): {last_error}. "
                    "Đồng chí vui lòng kiểm tra kết nối mạng hoặc khoá API trong tệp .env."
                )

            # Xử lý kết quả trả về
            if json_mode:
                try:
                    parsed_data = repair_and_parse_json(raw_content)
                    return {
                        "success": True,
                        "data": parsed_data,
                        "raw_content": raw_content,
                        "model": selected_model,
                        "provider": primary_provider,
                        "fallback_used": fallback_used,
                        "fallback_provider": fallback_provider,
                        "usage": usage,
                    }
                except Exception as parse_err:
                    if finish_reason == "length":
                        raise RuntimeError(
                            f"Văn bản gửi kèm quá dài khiến mô hình AI ({selected_model}) chưa kịp hoàn tất toàn bộ nội dung JSON. "
                            "Đồng chí vui lòng gửi lại lệnh hoặc gửi từng tệp để Chuyên viên Ảo thẩm định sâu hơn."
                        )
                    raise parse_err

            return {
                "success": True,
                "content": raw_content,
                "model": selected_model,
                "provider": primary_provider,
                "fallback_used": fallback_used,
                "fallback_provider": fallback_provider,
                "web_sources": list(self.last_web_sources or []),
                "usage": usage,
            }

    async def stream_chat_async(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.3,
        max_tokens: int = 4096,
        use_reasoner: bool = False,
    ) -> AsyncGenerator[str, None]:
        """
        Streaming phản hồi thời gian thực qua AsyncGenerator với cơ chế Dual-Engine Failover:
        1. Ưu tiên mô hình chính (Gemini / DeepSeek Cloud).
        2. Nếu gặp sự cố, tự động failover sang động cơ dự phòng.
        3. Hỗ trợ cả Local Ollama streaming nếu đang cấu hình cục bộ.
        """
        if not self.is_configured():
            yield "⚠️ Chưa cấu hình API Key cho Chuyên viên Ảo. Đồng chí vui lòng điền GEMINI_API_KEY hoặc DEEPSEEK_API_KEY trong tệp .env."
            return

        selected_model = (
            self.deepseek_reasoner_model if (use_reasoner and not self.is_gemini()) else self.model
        )

        # ----------------------------------------------------------------------
        # LUỒNG 1: LOCAL OLLAMA STREAMING
        # ----------------------------------------------------------------------
        if self.is_local():
            endpoint = self.base_url.replace("/v1", "").rstrip("/") + "/api/chat"
            payload = {
                "model": selected_model,
                "messages": messages,
                "stream": True,
                "options": {
                    "temperature": temperature,
                    "num_predict": max_tokens,
                },
            }
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    async with client.stream("POST", endpoint, json=payload) as resp:
                        if resp.status_code != 200:
                            err_body = await resp.aread()
                            yield f"❌ Lỗi Ollama HTTP {resp.status_code}: {err_body.decode('utf-8', errors='ignore')[:200]}"
                            return
                        async for line in resp.aiter_lines():
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                d = json.loads(line)
                                chunk = d.get("message", {}).get("content", "")
                                if chunk:
                                    yield chunk
                            except Exception:
                                continue
                return
            except Exception as loc_ex:
                logger.warning(f"Lỗi Ollama streaming: {loc_ex}")
                yield f"❌ Lỗi kết nối mô hình cục bộ: {loc_ex}"
                return

        # ----------------------------------------------------------------------
        # LUỒNG 2: CLOUD STREAMING (GEMINI HOẶC DEEPSEEK CLOUD)
        # ----------------------------------------------------------------------
        primary_provider = "gemini" if self.is_gemini() else "cloud"
        if primary_provider == "cloud" and not self._has_valid_key(self.api_key) and not self._has_valid_key(self.deepseek_key):
            if self._has_valid_key(self.gemini_key):
                primary_provider = "gemini"
                selected_model = self.gemini_model
        elif primary_provider == "gemini" and not self._has_valid_key(self.api_key) and not self._has_valid_key(self.gemini_key):
            if self._has_valid_key(self.deepseek_key):
                primary_provider = "cloud"
                selected_model = self.deepseek_model

        active_key = (
            self.gemini_key if primary_provider == "gemini"
            else (self.deepseek_key if self._has_valid_key(self.deepseek_key) else self.api_key)
        )
        active_base = self.gemini_base_url if primary_provider == "gemini" else self.deepseek_base_url

        gemini_candidate_models = [selected_model]
        if primary_provider == "gemini":
            for alt in GEMINI_CHAT_FALLBACK_MODELS:
                if alt not in gemini_candidate_models:
                    gemini_candidate_models.append(alt)

        use_web_search = should_enable_web_search(messages, json_mode=False)

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            success = False
            token_yielded = False
            self.last_web_sources = []
            self.last_grounding_metadata = None

            # Thử gọi Động cơ chính (Primary)
            models_to_try = gemini_candidate_models if primary_provider == "gemini" else [selected_model]
            for attempt_model in models_to_try:
                try:
                    if primary_provider == "gemini":
                        stream_gen = self._execute_gemini_native_stream(
                            client=client,
                            api_key=active_key,
                            model=attempt_model,
                            messages=messages,
                            temperature=temperature,
                            max_tokens=max_tokens,
                            enable_search=use_web_search,
                        )
                    else:
                        stream_gen = self._execute_openai_stream(
                            client=client,
                            base_url=active_base,
                            api_key=active_key,
                            model=attempt_model,
                            messages=messages,
                            temperature=temperature,
                            max_tokens=max_tokens,
                        )

                    async for chunk in stream_gen:
                        token_yielded = True
                        yield chunk
                    success = True
                    break
                except httpx.HTTPStatusError as stream_http_err:
                    if token_yielded:
                        logger.error(f"Lỗi ngắt quãng giữa chừng khi streaming: {stream_http_err}")
                        return
                    # Nếu bị 429 khi bật Grounding -> thử lại ngay trên chính model đó không bật Search
                    if primary_provider == "gemini" and use_web_search and stream_http_err.response.status_code == 429:
                        logger.warning(
                            f"Gemini stream ({attempt_model}) trả 429 với Grounding; thử lại ngay không bật Search..."
                        )
                        use_web_search = False
                        try:
                            async for chunk in self._execute_gemini_native_stream(
                                client=client,
                                api_key=active_key,
                                model=attempt_model,
                                messages=messages,
                                temperature=temperature,
                                max_tokens=max_tokens,
                                enable_search=False,
                            ):
                                token_yielded = True
                                yield chunk
                            success = True
                            break
                        except Exception as retry_err:
                            logger.warning(f"Gemini stream ({attempt_model}) không Search vẫn lỗi: {retry_err}")
                            continue
                    logger.warning(f"Động cơ {primary_provider} ({attempt_model}) gặp sự cố khởi tạo stream: {stream_http_err}")
                    continue
                except Exception as stream_err:
                    if token_yielded:
                        logger.error(f"Lỗi ngắt quãng giữa chừng khi streaming: {stream_err}")
                        return
                    logger.warning(f"Động cơ {primary_provider} ({attempt_model}) gặp sự cố khởi tạo stream: {stream_err}")
                    continue

            # Failover sang DeepSeek nếu Gemini lỗi hoàn toàn từ đầu
            if not success and not token_yielded:
                if primary_provider == "gemini" and self._has_valid_key(self.deepseek_key):
                    logger.warning("🔄 Kích hoạt Failover streaming sang DeepSeek Cloud...")
                    try:
                        async for chunk in self._execute_openai_stream(
                            client=client,
                            base_url=self.deepseek_base_url,
                            api_key=self.deepseek_key,
                            model=self.deepseek_model,
                            messages=messages,
                            temperature=temperature,
                            max_tokens=max_tokens,
                        ):
                            yield chunk
                        success = True
                    except Exception as fb_err:
                        logger.error(f"Cả hai động cơ streaming đều thất bại: {fb_err}")
                        yield f"❌ Hệ thống tạm thời không thể kết nối tới mô hình AI: {fb_err}"
                else:
                    yield "❌ Lỗi kết nối mô hình AI. Đồng chí vui lòng kiểm tra lại cấu hình khoá API."

    async def ocr_image_with_vision(
        self,
        image_bytes: bytes,
        mime_type: str = "image/jpeg",
        prompt: Optional[str] = None
    ) -> str:
        """
        OCR ảnh chụp / bản scan văn bản hành chính sang văn bản số (Markdown).
        Sử dụng trực tiếp khả năng Vision của Google Gemini qua OpenAI-compatible multimodal endpoint.
        """
        import base64

        if not self.gemini_key or len(self.gemini_key.strip()) <= 5:
            raise RuntimeError("Chưa cấu hình GEMINI_API_KEY để sử dụng tính năng OCR hình ảnh.")

        b64_img = base64.b64encode(image_bytes).decode("utf-8")
        data_url = f"data:{mime_type};base64,{b64_img}"

        default_prompt = (
            "Bạn là chuyên viên văn thư chuyên nghiệp. Hãy trích xuất toàn bộ chữ (OCR) từ hình ảnh văn bản này sang dạng văn bản thuần/Markdown.\n"
            "Yêu cầu:\n"
            "1. Giữ nguyên 100% nội dung, số liệu, ngày tháng, tên cơ quan, chức vụ và chữ ký.\n"
            "2. Trình bày các bảng số liệu nếu có bằng định dạng bảng Markdown (| Cột 1 | Cột 2 |).\n"
            "3. Giữ nguyên cấu trúc các đề mục (I, II, 1, 2, a, b, -, +).\n"
            "4. Tuyệt đối không thêm lời bình luận hay giải thích, chỉ trả về đúng nội dung văn bản đã được bóc tách."
        )
        user_prompt = prompt or default_prompt

        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": data_url}
                    }
                ]
            }
        ]

        endpoint = f"{self.gemini_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.gemini_key.strip()}",
            "Content-Type": "application/json"
        }

        # Ưu tiên các model hỗ trợ Vision đang hoạt động của Gemini (đã loại 2.0-flash & 1.5-flash)
        candidate_models = list(GEMINI_VISION_FALLBACK_MODELS)
        if self.gemini_model and self.gemini_model not in candidate_models:
            candidate_models.append(self.gemini_model)
        async with httpx.AsyncClient(timeout=120.0) as client:
            last_err = None
            for m in candidate_models:
                try:
                    payload = {
                        "model": m,
                        "messages": messages,
                        "temperature": 0.1,
                        "max_tokens": 4096
                    }
                    resp = await client.post(endpoint, headers=headers, json=payload)
                    if resp.status_code == 200:
                        data = resp.json()
                        choices = data.get("choices") or []
                        if choices:
                            msg_obj = choices[0].get("message") or {}
                            content = msg_obj.get("content") or ""
                            if isinstance(content, str) and content.strip():
                                return content.strip()
                            last_err = f"empty_content (model={m}, finish={choices[0].get('finish_reason')})"
                            continue
                        last_err = f"no_choices (model={m})"
                        continue
                    elif resp.status_code == 404:
                        continue
                    else:
                        last_err = f"HTTP {resp.status_code}: {resp.text}"
                except Exception as ex:
                    last_err = str(ex)

            raise RuntimeError(f"Lỗi khi OCR ảnh qua Gemini Vision: {last_err}")

    def call_chat_sync(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.1,
        max_tokens: int = 4096,
        json_mode: bool = True,
        use_reasoner: bool = False,
    ) -> Dict[str, Any]:
        """Gọi DeepSeek API đồng bộ (dùng trong test script hoặc command line)."""
        import asyncio

        return asyncio.run(
            self.call_chat_async(
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=json_mode,
                use_reasoner=use_reasoner,
            )
        )


# Singleton client dùng chung
default_ai_client = DeepSeekClient()
