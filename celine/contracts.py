"""Contracts at the transport, interpretation and calendar boundaries."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal, NotRequired, Protocol, TypedDict


class Attachment(TypedDict):
    id: str
    url: str
    type: str
    size: int


class Incoming(TypedDict):
    id: str
    author: str
    channel: str
    guild: str | None
    body: str
    at: datetime
    attachments: NotRequired[list[Attachment]]


class Proposal(TypedDict):
    action: Literal["none", "book", "cancel", "reschedule", "preference"]
    voice_request: NotRequired[Literal["join", "leave"]]
    voice_evidence: NotRequired[str]
    evidence: NotRequired[str]
    target: NotRequired[str]
    kind: NotRequired[Literal["conversation", "followup"]]
    time: NotRequired[str]
    minutes: NotRequired[int]
    quiet_hours: NotRequired[list[int]]
    outreach: NotRequired[bool]
    cognition: NotRequired[dict[str, Any]]
    unplanned: NotRequired[bool]
    incorporate_intention: NotRequired[int]
    separate_source_link: NotRequired[bool]
    visual: NotRequired[dict[str, Any]]
    social: NotRequired[
        Literal[
            "REPLY",
            "ASK_QUESTION",
            "SHARE_DISCOVERY",
            "RESUME_TOPIC",
            "ACKNOWLEDGE",
            "DEFER",
            "WAIT",
            "DECLINE",
            "END_CONVERSATION",
            "NO_ACTION",
        ]
    ]


Fact = tuple[str, str, float]
Record = Mapping[str, Any]


class Interpreter(Protocol):
    async def interpret(self, context: dict, msg: Record) -> tuple[Proposal, list[Fact]]: ...
    async def render(self, context: dict, reason: str) -> str: ...


class Transport(Protocol):
    def allowed(self, row: Record) -> bool: ...
    async def deliver(self, row: Record, body: str, nonce: str) -> str: ...
