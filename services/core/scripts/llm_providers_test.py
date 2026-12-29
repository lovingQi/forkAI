#!/usr/bin/env python3
"""LLM 动态模型发现、延迟升序排序、参数兼容降级与官方↔公司中转站自动互备单元测试。

前置：无需外部网络，使用 httpx.MockTransport 离线全覆盖验证。
用法（services/core 目录下）：.venv/bin/python scripts/llm_providers_test.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.nlu.llm import (
    LLMClient,
    is_valid_llm_model_id,
    llm_display_name,
    parse_llm_model_id,
    sort_llm_items_by_latency,
)


def _base_cfg() -> dict:
    return {
        "nlu": {"max_intents": 5, "rules_enabled": True},
        "llm": {
            "enabled": True,
            "timeout_s": 5.0,
            "thinking_enabled": False,
            "fallback_enabled": True,
            "max_tokens": 256,
            "thinking_max_tokens": 4096,
            "model": "deepseek-flash",
            "deepseek": {
                "base_url": "https://api.deepseek.com/v1",
                "model": "deepseek-flash",
                "api_key_env": "TEST_DS_KEY",
            },
            "company": {
                "base_url": "http://10.0.1.29/v1",
                "model": "deepseek-chat",
                "api_key_env": "TEST_COMPANY_KEY",
            },
        },
    }


def _ok_resp(intents_json: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": intents_json}, "finish_reason": "stop"}]},
    )


async def run_all() -> None:
    os.environ["TEST_DS_KEY"] = "sk-test-official"
    os.environ["TEST_COMPANY_KEY"] = "sk-test-company"

    # 1) ID 解析与校验（允许任何官方/公司动态新模型，禁止非法空白）
    assert parse_llm_model_id("deepseek-v5-fast") == ("deepseek", "deepseek-v5-fast")
    assert parse_llm_model_id("company:gpt-4o-mini") == ("company", "gpt-4o-mini")
    assert is_valid_llm_model_id("deepseek-v5-fast") is True
    assert is_valid_llm_model_id("company:claude-3-7-sonnet") is True
    assert is_valid_llm_model_id("company:") is False
    assert is_valid_llm_model_id("bad model") is False
    assert llm_display_name("deepseek-flash") == "deepseek-flash（官方）"
    assert llm_display_name("company:gpt-4o-mini") == "gpt-4o-mini（公司中转）"
    print("[PASS] 1. 模型 ID 解析、开放校验与中文渠道标注")

    # 2) 动态拉取 /v1/models：移除 SiliconFlow、中转站全展示且 DeepSeek 靠前、过滤非对话模型
    def _models_handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.deepseek.com" and req.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={"data": [{"id": "deepseek-chat"}, {"id": "deepseek-v5-turbo"}]},
            )
        if req.url.host == "10.0.1.29" and req.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "gpt-4o-mini"},
                        {"id": "claude-3-7-sonnet"},
                        {"id": "deepseek-chat"},
                        {"id": "deepseek-flash"},
                        {"id": "text-embedding-3-small"},
                    ]
                },
            )
        return httpx.Response(404)

    cli = LLMClient(_base_cfg())
    cli._client = httpx.AsyncClient(transport=httpx.MockTransport(_models_handler))
    items = await cli.list_models(force_refresh=True)
    ids = [it["id"] for it in items]
    assert "deepseek-v5-turbo" in ids, ids
    assert "company:gpt-4o-mini" in ids and "company:claude-3-7-sonnet" in ids, ids
    assert "company:text-embedding-3-small" not in ids, ids
    assert not any("siliconflow" in it.get("provider", "") or "Qwen3.5-27B" in it["id"] for it in items), items
    # 所有 deepseek 模型排在非 deepseek 模型（gpt/claude）之前
    first_non_ds = next(i for i, mid in enumerate(ids) if "deepseek" not in mid.lower())
    assert all("deepseek" in mid.lower() for mid in ids[:first_non_ds]), ids
    assert all("deepseek" not in mid.lower() for mid in ids[first_non_ds:]), ids
    print(f"[PASS] 2. 动态拉取官方+公司中转全部对话模型且 DeepSeek 置顶: {ids}")

    # 3) 延迟排序：严格按实测延迟升序（延迟低的靠前，超时/报错沉底）
    sorted_items = sort_llm_items_by_latency(
        [
            {"id": "deepseek-flash", "name": "deepseek-flash（官方）", "latencyMs": None, "error": "超时"},
            {"id": "deepseek-chat", "name": "deepseek-chat（官方）", "latencyMs": 620, "error": None},
            {"id": "company:gpt-4o-mini", "name": "gpt-4o-mini（公司中转）", "latencyMs": 180, "error": None},
            {"id": "company:deepseek-flash", "name": "deepseek-flash（公司中转）", "latencyMs": 240, "error": None},
            {"id": "company:claude-3-7-sonnet", "name": "claude-3-7-sonnet（公司中转）", "latencyMs": None, "error": None},
        ]
    )
    assert [it["id"] for it in sorted_items] == [
        "company:gpt-4o-mini",
        "company:deepseek-flash",
        "deepseek-chat",
        "company:claude-3-7-sonnet",
        "deepseek-flash",
    ], sorted_items
    print("[PASS] 3. 延迟测速严格按低延迟升序排最前、失败沉底")

    # 4) 参数考究：DeepSeek 带 thinking+json_object；中转非 DeepSeek 不发 thinking；400 自动纯净降级并记住
    seen_bodies: list[tuple[str, dict]] = []

    def _param_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        seen_bodies.append((req.url.host, body))
        if body["model"] == "claude-strict" and ("response_format" in body or "thinking" in body):
            return httpx.Response(400, json={"error": "unsupported response_format"})
        return _ok_resp('{"intents": [{"intent": "MOVE_FWD", "slots": {}}]}')

    cli2 = LLMClient(_base_cfg())
    cli2._client = httpx.AsyncClient(transport=httpx.MockTransport(_param_handler))

    # 4a) 官方 DeepSeek：应带 thinking=disabled & response_format=json_object & stream=False
    parsed, info = await cli2.extract_detailed("前进")
    assert parsed and parsed[0]["intent"] == "MOVE_FWD"
    _, ds_body = seen_bodies[-1]
    assert ds_body.get("thinking") == {"type": "disabled"}, ds_body
    assert ds_body.get("response_format") == {"type": "json_object"}, ds_body
    assert ds_body.get("stream") is False and ds_body.get("temperature") == 0, ds_body

    # 4b) 公司中转非 DeepSeek：不发 thinking，遇到 400 自动去掉 response_format 重试并记忆
    cli2._cfg["llm"]["model"] = "company:claude-strict"
    seen_bodies.clear()
    parsed2, _ = await cli2.extract_detailed("前进")
    assert parsed2 and parsed2[0]["intent"] == "MOVE_FWD"
    assert len(seen_bodies) == 2
    assert "thinking" not in seen_bodies[0][1] and "response_format" in seen_bodies[0][1]
    assert "response_format" not in seen_bodies[1][1]
    # 第二次直接走纯净参数，不再触发 400
    seen_bodies.clear()
    parsed3, _ = await cli2.extract_detailed("前进")
    assert parsed3 and len(seen_bodies) == 1 and "response_format" not in seen_bodies[0][1]
    print("[PASS] 4. 参数自适应（DeepSeek thinking+json_object / 非 DeepSeek 免 thinking / 400 自动纯净降级记忆）")

    # 5) 官方 ↔ 公司中转站双向自动互备 & probe_model 严禁互备
    calls: list[tuple[str, str]] = []

    def _failover_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        calls.append((req.url.host, body["model"]))
        if req.url.host == "api.deepseek.com":
            raise httpx.ReadTimeout("simulated official timeout")
        return _ok_resp('{"intents": [{"intent": "GOTO_GOAL", "slots": {"goal": "p1"}}]}')

    cli3 = LLMClient(_base_cfg())
    cli3._client = httpx.AsyncClient(transport=httpx.MockTransport(_failover_handler))
    parsed_fb, info_fb = await cli3.extract_detailed("去p1")
    assert parsed_fb and parsed_fb[0]["intent"] == "GOTO_GOAL"
    assert info_fb["model"] == "company:deepseek-flash", info_fb
    assert info_fb.get("fallbackFrom") == "deepseek-flash", info_fb
    assert calls == [("api.deepseek.com", "deepseek-flash"), ("10.0.1.29", "deepseek-flash")], calls

    # 反向：公司中转 503 → 自动互备官方 DeepSeek
    calls.clear()

    def _reverse_failover_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        calls.append((req.url.host, body["model"]))
        if req.url.host == "10.0.1.29":
            return httpx.Response(503, text="upstream down")
        return _ok_resp('{"intents": [{"intent": "GOTO_GOAL", "slots": {"goal": "p6"}}]}')

    cli4 = LLMClient(_base_cfg())
    cli4._cfg["llm"]["model"] = "company:deepseek-chat"
    cli4._client = httpx.AsyncClient(transport=httpx.MockTransport(_reverse_failover_handler))
    parsed_r, info_r = await cli4.extract_detailed("去p6")
    assert parsed_r and parsed_r[0]["intent"] == "GOTO_GOAL"
    assert info_r["model"] == "deepseek-chat", info_r
    assert info_r.get("fallbackFrom") == "company:deepseek-chat", info_r

    # probe_model 绝不触发互备，必须如实报告官方超时
    calls.clear()
    cli3_probe = await cli3.probe_model("deepseek-flash")
    assert cli3_probe["latencyMs"] is None and cli3_probe["error"] == "超时", cli3_probe
    print("[PASS] 5. 官方 ↔ 公司中转站双向自动互备成功，且单模型测速严禁误互备")

    print("ALL LLM PROVIDERS TESTS PASSED")


if __name__ == "__main__":
    asyncio.run(run_all())
