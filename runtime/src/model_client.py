# -*- coding: utf-8 -*-
"""模型调用封装（工程线第 2 项的底层）。

平台事实（docs/01-平台能力确认.md，全部实测）：
  · 接口：DeepSeek 的 Anthropic 兼容端点；鉴权 x-api-key
  · 返回：thinking 块在前、text 在后——取 reply 必须只取 type=="text"，
         把整条 content 拼起来会把思考过程交给用户（灾难级泄漏）
  · tools=[emit_handoff] + tool_choice=auto → stop_reason=tool_use，enum 被严格遵守
  · 强制 tool_choice 需要 thinking disabled；默认思考模式下不可强制（P3 400）
  · response_format 会被静默忽略——不存在 json_object 模式

重试纪律（附录 §3）：超时/连接类不重试；缺块重试 1 次且只补缺；总调用 ≤ 2。
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import http.client
import json
import os
from src import entry_diagnostics as diag
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

DEFAULT_URL = "https://api.deepseek.com/anthropic/v1/messages"
DEFAULT_MODEL = "deepseek-flash"
DEFAULT_MAX_TOKENS = 2400
KIMI_HIGHSPEED_MODEL = "kimi-k3.1-pro-highspeed"
KIMI_MESSAGES_URL = "https://api.moonshot.cn/anthropic/v1/messages"
TIMEOUT_SECONDS = 60
_TURN_DEADLINE: ContextVar[Optional[float]] = ContextVar("mt_turn_deadline", default=None)


@contextmanager
def turn_deadline(budget_seconds: Optional[float]):
    if budget_seconds is None or budget_seconds <= 0:
        yield
        return
    token = _TURN_DEADLINE.set(time.monotonic() + float(budget_seconds))
    try:
        yield
    finally:
        _TURN_DEADLINE.reset(token)


def effective_timeout(default_seconds: float, *, minimum: float = 3.0) -> float:
    deadline = _TURN_DEADLINE.get()
    if deadline is None:
        return float(default_seconds)
    remaining = deadline - time.monotonic()
    if remaining < minimum:
        raise ModelUnavailable("turn_deadline_exceeded")
    return min(float(default_seconds), remaining)


class ModelUnavailable(RuntimeError):
    """传输或响应格式错误。不重试，走技术降级。"""


@dataclass
class ModelReply:
    reply: str = ""
    tool_use: Optional[Dict[str, Any]] = None
    stop_reason: str = ""
    block_types: List[str] = field(default_factory=list)
    elapsed_ms: int = 0
    request_id: str = ""
    raw_status: int = 0
    recovered_cues: tuple = ()
    raw_blocks: List[Dict[str, Any]] = field(default_factory=list)  # 两阶段回传时必须原样带 thinking 块


def _env(k: str, d: str) -> str:
    return os.environ.get(k) or d


def kimi_all_turns_low_enabled() -> bool:
    """The wider profile is opt-in at the shared launcher; 0 keeps legacy rollback."""
    return (os.getenv("MT_TRACE_FIRST_HANDOFF") == "1"
            and os.getenv("MT_KIMI_ALL_TURNS_LOW") == "1")


class ModelClient:
    def __init__(self, api_key: Optional[str] = None, url: Optional[str] = None,
                 model: Optional[str] = None, max_tokens: int = DEFAULT_MAX_TOKENS):
        # 【2026-11-01 外部审查 MT-01 修：删除源码里的默认凭据】
        #
        # 原来第三参数是 `_env("MT_API_KEY", "sk-…")` —— 源码里硬编码了一段真实形态的 key
        # 作为兜底。后果是：谁拿到源码（含随包分发）谁就有这把钥匙，而且不会有任何提示。
        # 现在只认显式参数或环境变量；都没有就**明确报"未配置"**，
        # 让上层按"模型不可用"走降级文案，而不是拿一把别人不知道真假的钥匙去试。
        self.api_key = api_key or _env("MT_API_KEY", "")
        self.url = url or _env("MT_URL", DEFAULT_URL)
        self.model = model or _env("MT_MODEL", DEFAULT_MODEL)
        self.max_tokens = max_tokens

    @property
    def supports_trace_first_handoff(self) -> bool:
        return self.model == KIMI_HIGHSPEED_MODEL and self.url == KIMI_MESSAGES_URL

    @property
    def uses_kimi_all_turns_low(self) -> bool:
        return self.supports_trace_first_handoff and kimi_all_turns_low_enabled()

    def call(self, system: str, user_text: str, tools: Optional[List[Dict[str, Any]]] = None,
             tool_result_blocks: Optional[List[Dict[str, Any]]] = None,
             prior_assistant_blocks: Optional[List[Dict[str, Any]]] = None,
             history: Optional[List[Dict[str, str]]] = None, *,
             trace_first_handoff: bool = False,
             l0_entry_choices: Optional[Dict[int, str]] = None,
             trace_cue_choices: Optional[Dict[int, str]] = None,
             deep_entry_plan: Optional[Dict[str, Any]] = None,
             deep_inference: Optional[Dict[str, Any]] = None,
             summary_review: Optional[Dict[str, Any]] = None) -> ModelReply:
        """一次调用。tool_result_blocks 非空时走两阶段的第二段。

        history：前几轮的 [{"role": "user"/"assistant", "content": ...}]。
        **这是 2026-10-31 补的**——此前这里永远只有当前一句，
        模型每轮从零开始，只能靠状态行猜"聊到哪了"。
        多轮评测 M-07 的直接证据：第 1 轮说过"一到截止日就刷手机"，
        第 3 轮系统回"我手上还没有那件事的具体画面"。
        """
        if deep_inference is not None:
            from src import deep_inference as inference
            if not inference.enabled() or not self.supports_trace_first_handoff or not self.api_key:
                raise ModelUnavailable('deep_inference_unavailable')
            return ModelReply(tool_use=inference.extract(self.api_key,self.model,deep_inference))
        if deep_entry_plan is not None:
            from src import deep_entry_extract as deep
            categories = deep_entry_plan["allowed"]
            selected = [layer for layer, kind in deep.CATEGORY.items() if kind in categories]
            if (not self.supports_trace_first_handoff or not self.api_key or not selected
                    or not all(deep.enabled(layer) for layer in selected)):
                raise ModelUnavailable("deep_entry_unavailable")
            rows, _ = deep.extract(self.api_key, self.model, deep_entry_plan)
            return ModelReply(recovered_cues=rows)

        if summary_review is not None:
            from src import summary_confirmation
            if not summary_confirmation.enabled() or not self.supports_trace_first_handoff or not self.api_key:
                raise ModelUnavailable("summary_review_unavailable")
            return ModelReply(tool_use=summary_confirmation.assess(self.api_key, self.model, summary_review))

        if trace_cue_choices is not None:
            from src import trace_cue_extract
            enabled = trace_cue_extract.enabled_layers()
            if not enabled or not self.supports_trace_first_handoff or not self.api_key:
                raise ModelUnavailable("trace_cue_extract_unavailable")
            return ModelReply(recovered_cues=trace_cue_extract.extract(
                self.api_key, self.model, enabled, trace_cue_choices))

        if l0_entry_choices is not None:
            if (os.getenv("MT_L0_ENTRY_EXTRACT") != "1" or not self.supports_trace_first_handoff
                    or not self.api_key):
                raise ModelUnavailable("l0_entry_extract_unavailable")
            from src import l0_entry_extract
            quote = l0_entry_extract.extract(self.api_key, self.model, l0_entry_choices)
            return ModelReply(tool_use={"layer_materials":[{"layer":"L1","quote":quote}]} if quote else None)

        msgs: List[Dict[str, Any]] = list(history or [])
        msgs.append({"role": "user", "content": user_text})
        body: Dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": msgs,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = {"type": "auto"}
        if self.uses_kimi_all_turns_low or (
                trace_first_handoff and self.supports_trace_first_handoff and tool_result_blocks is None):
            body["output_config"] = {"effort": "low"}
        if tool_result_blocks is not None:
            # 两阶段的第二段：前几轮历史 + 本轮 user + 上一段的 assistant 原始块 + tool_result。
            # 历史必须一起带上——否则重试那一段模型会"失忆"，
            # 只看到当前这一句，语气和上下文都会断。
            body["messages"] = list(msgs[:-1]) + [
                {"role": "user", "content": user_text},
                {"role": "assistant", "content": prior_assistant_blocks or []},
                {"role": "user", "content": tool_result_blocks},
            ]

        data = json.dumps(body).encode("utf-8")
        if not self.api_key:
            # 没有凭据 = 客观上调不通，等同"模型不可用"，让它走同一条降级路径。
            # 不抛 KeyError、不在日志里打印任何凭据片段：使用者只该看到"没配"。
            raise ModelUnavailable(
                "MT_API_KEY 未配置（设置环境变量或显式传入 api_key）")
        if not all(33 <= ord(ch) <= 126 for ch in self.api_key):
            raise ModelUnavailable("invalid_api_key_encoding")
        req = urllib.request.Request(
            self.url, data=data, method="POST",
            headers={"content-type": "application/json", "x-api-key": self.api_key,
                     "anthropic-version": "2023-06-01"},
        )
        t0 = time.time()
        phase = diag.phase(tools,tool_result_blocks is not None)
        call_timeout = effective_timeout(TIMEOUT_SECONDS, minimum=5.0)
        try:
            with urllib.request.urlopen(req, timeout=call_timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                status = resp.status
                rid = resp.headers.get("request-id", "")
        except urllib.error.HTTPError as e:
            diag.fault("HTTP_ERROR",int((time.time()-t0)*1000),phase)
            # 4xx：请求非法，重试无用 → 直接降级并带全上下文
            raise ModelUnavailable(
                f"http_{e.code} elapsed={int((time.time()-t0)*1000)}ms "
                f"max_tokens={self.max_tokens} body={e.read()[:300]!r}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException, OSError) as e:
            diag.fault("TRANSPORT_ERROR",int((time.time()-t0)*1000),phase)
            # 超时/连接类：大概率重复失败，不重试（附录 §3②）
            raise ModelUnavailable(
                f"connection_error elapsed={int((time.time()-t0)*1000)}ms type={type(e).__name__}") from e

        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            diag.fault("BAD_JSON",int((time.time()-t0)*1000),phase)
            raise ModelUnavailable("invalid_response_encoding") from e

        elapsed = int((time.time() - t0) * 1000)
        diag.packet(payload,elapsed,phase,user_text)
        blocks = payload.get("content") if isinstance(payload, dict) else None
        if not isinstance(blocks, list) or any(
                not isinstance(b, dict) or not isinstance(b.get("type"), str)
                or (b["type"] == "text" and not isinstance(b.get("text"), str))
                or (b["type"] == "tool_use" and not isinstance(b.get("input"), dict))
                for b in blocks):
            raise ModelUnavailable("invalid_response_shape")
        text_block = next((b for b in blocks if b.get("type") == "text"), None)
        tool_block = next((b for b in blocks if b.get("type") == "tool_use"), None)
        return ModelReply(
            reply=(text_block or {}).get("text", ""),
            tool_use=(tool_block or {}).get("input"),
            stop_reason=payload.get("stop_reason", ""),
            block_types=[b.get("type") for b in blocks],
            elapsed_ms=elapsed,
            request_id=rid,
            raw_status=status,
            raw_blocks=blocks,
        )
