"""Pydantic data models for structured tool responses and database records."""

from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


class ToolResult(BaseModel):
    """Standardized structured return type for every Sahulat AI tool."""

    success: bool
    status: str
    message: str
    data: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class AgentResponse(BaseModel):
    """Structured response produced by specialist agents and the orchestrator."""

    reply: str
    intent: str
    selected_agent: str
    handoff_chain: list[str] = Field(default_factory=list)
    tools_used: list[dict[str, Any]] = Field(default_factory=list)
    requires_confirmation: bool = False
    pending_action: dict[str, Any] | None = None
    blocked_by_guardrail: bool = False
    mode: str = "Demo Mode"
    duration_ms: float = 0.0
    trace_id: str | None = None
