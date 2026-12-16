"""Durable requests for the one configured Discord voice destination."""

from dataclasses import dataclass
from datetime import timedelta
import math
import os
import re

import aiohttp

from .db import enqueue, event
from .decision import select
from .language import InvalidModelOutput


ACTIVE = ("invited", "waiting", "connecting", "connected", "reconnecting")
REQUEST_STATUS = {
    "VOICE_WAITING": "i've got the request. i can try to connect when you're in the voice channel and it's just us.",
    "VOICE_ALREADY_REQUESTED": "there's already a request for this call.",
    "VOICE_OCCUPIED": "i can't take another call right now.",
    "VOICE_REQUEST_EXPIRED": "i missed the window for that call.",
    "VOICE_UNAVAILABLE": "i can't connect to voice right now.",
    "VOICE_ENDING": "okay, ending the call.",
    "VOICE_NO_ACTIVE_CALL": "there isn't an active call here.",
}
SUPPORTED_INTENTIONS = {
    "SHARE_DISCOVERY",
    "SHARE_EXPERIENCE",
    "RESUME_TOPIC",
    "INITIATE_CONVERSATION",
}
URL = re.compile(
    r"https://discord\.com/channels/([1-9][0-9]{0,19})/([1-9][0-9]{0,19})/?", re.ASCII
)


@dataclass(frozen=True)
class VoiceSettings:
    guild: int
    channel: int
    device: int
    compute: str
    steps: int
    waiting: int
    inactivity: int
    energy: float

    @property
    def url(self):
        return f"https://discord.com/channels/{self.guild}/{self.channel}"

    @classmethod
    def from_env(cls):
        if os.getenv("CELINE_VOICE_ENABLED", "false").lower() != "true":
            return None
        match = URL.fullmatch(os.getenv("CELINE_VOICE_CHANNEL_URL", "").strip())
        if not match or any(int(value) >= 2**64 for value in match.groups()):
            raise ValueError(
                "CELINE_VOICE_CHANNEL_URL must be https://discord.com/channels/GUILD_ID/CHANNEL_ID"
            )
        settings = cls(
            *map(int, match.groups()),
            int(os.getenv("CELINE_VOICE_CUDA_DEVICE", "0")),
            os.getenv("CELINE_VOICE_COMPUTE", "int8_float16"),
            int(os.getenv("CELINE_VOICE_TTS_STEPS", "16")),
            int(os.getenv("CELINE_VOICE_WAIT_SECONDS", "900")),
            int(os.getenv("CELINE_VOICE_INACTIVITY_SECONDS", "180")),
            float(os.getenv("CELINE_VOICE_ENERGY_THRESHOLD", "0.012")),
        )
        if (
            settings.device < 0
            or settings.compute not in ("int8_float16", "float16")
            or not 4 <= settings.steps <= 64
            or not 30 <= settings.waiting <= 3600
            or not 20 <= settings.inactivity <= 3600
            or not math.isfinite(settings.energy)
            or not 0 < settings.energy < 1
        ):
            raise ValueError("Invalid Discord voice inference or timeout settings")
        return settings


async def current(c):
    return await c.fetchrow(
        "SELECT * FROM voice_call WHERE state=ANY($1::text[])", ACTIVE
    )


async def transition(c, call, state, reason, at):
    if call["state"] == state and call["detail"] == reason:
        return False
    changed = await c.fetchval(
        """UPDATE voice_call SET state=$3,detail=$4,updated_at=$5
        WHERE id=$1 AND state=$2 RETURNING id""",
        call["id"],
        call["state"],
        state,
        reason,
        at,
    )
    if changed:
        message = call["purpose"].get("message")
        if message and not call["invitation"] and state in ("failed", "expired"):
            # Resolve a pending acknowledgement in place. If it has already
            # left the outbox, send one bounded correction to the same DM.
            body = ("the call window closed before we could connect." if state == "expired"
                    else "i couldn't get the voice connection working.")
            prior = await c.fetchval(
                "SELECT state FROM outbox WHERE id=$1 FOR UPDATE", "reply:" + message
            )
            if prior == "pending":
                await c.execute("UPDATE outbox SET body=$2 WHERE id=$1", "reply:" + message, body)
            elif prior in ("sending", "sent"):
                await enqueue(c, f"voice-failure:{call['id']}", {**call, "guild": None},
                              "reply", message, at, at + timedelta(minutes=5), body)
        await event(
            c,
            at,
            "voice.call." + state,
            str(changed),
            actor=call["author"],
            parent_id=call["origin"],
            reason=reason,
        )
    return bool(changed)


async def recover(c, settings, at):
    call = await current(c)
    if call:
        if call["state"] in ("connecting", "connected", "reconnecting"):
            await transition(c, call, "ended", "application_restarted", at)
        elif not settings or call["destination"] != settings.url:
            await transition(c, call, "ended", "configuration_changed", at)
        elif call["expires_at"] <= at:
            await transition(c, call, "expired", "participant_wait_elapsed", at)
    await c.execute(
        "UPDATE inbound SET state='expired' WHERE state='pending' AND id LIKE 'voice:%'"
    )
    await c.execute(
        """UPDATE outbox SET state=CASE WHEN state='sending' THEN 'uncertain' ELSE 'expired' END,
           error='voice_session_restarted',evaluated_at=$1
        WHERE state IN ('pending','sending') AND ref LIKE 'voice:%'""",
        at,
    )


async def create(c, settings, target, origin, purpose, at, *, invitation=None):
    expires = at + timedelta(seconds=settings.waiting)
    if invitation:
        expires = min(expires, target["expires"])
    if expires <= at:
        return None
    state = "invited" if invitation else "waiting"
    call = await c.fetchrow(
        """INSERT INTO voice_call(origin,invitation,author,channel,destination,purpose,
           created_at,expires_at,state,updated_at,detail)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$7,$10) ON CONFLICT DO NOTHING RETURNING *""",
        origin,
        invitation,
        target["author"],
        target["channel"],
        settings.url,
        purpose,
        at,
        expires,
        state,
        "outbox_pending" if invitation else "participant_request",
    )
    if call:
        await event(
            c,
            at,
            "voice.call." + state,
            str(call["id"]),
            actor=target["author"],
            parent_id=origin,
        )
    return call


async def available(c, world, scope, at):
    activity = await c.fetchrow(
        """SELECT a.kind,k.author,k.channel FROM activity a
        LEFT JOIN commitment k ON k.id=a.commitment WHERE a.status='active' AND a.ends>$1""",
        at,
    )
    return bool(
        activity
        and world.activities[activity["kind"]][2] < 80
        and (
            not activity["author"] or (activity["author"], activity["channel"]) == scope
        )
    )


async def invite(c, runtime, model, row, snapshot, at):
    """Choose a medium for an already selected, evidence-backed social intention."""
    intention = snapshot.get("selected_intention")
    if (
        not runtime
        or row["guild"]
        or row["reason"] not in ("social", "discovery", "experience")
        or not row["origin"]
        or not intention
        or intention["kind"] not in SUPPORTED_INTENTIONS
        or not runtime.addressable(row)
        or await current(c)
    ):
        return None
    purpose = {
        "intention": intention,
        "experience": snapshot.get("selected_experience"),
        "discovery": snapshot.get("discovery"),
        "intention_id": row["intention_id"],
    }
    text = {
        "medium": "asynchronous Discord text",
        "evidence_refs": [row["origin"]],
    }
    voice = {
        **text,
        "medium": "a bounded invitation to a private synchronous Discord call",
        "cost": "Requires both people to enter a channel and interrupts their activity. Unknown availability is not consent to interrupt.",
    }
    try:
        choice = await select(
            model,
            {"text": text, "voice": voice},
            {
                "task": "Choose voice only if dialogue in real time materially helps this specific purpose. Prefer text for ordinary sharing or an uncertain benefit.",
                "purpose": purpose,
                "current": snapshot["current"],
                "contact": snapshot["contact"],
                "calendar": snapshot["calendar"],
                "thread": snapshot["thread"],
                "history": snapshot["history"],
                "participant_in_channel": runtime.participant_present(row["author"]),
            },
        )
    except (InvalidModelOutput, TimeoutError, aiohttp.ClientError):
        return None
    except RuntimeError as exc:
        if str(exc) != "daily model budget":
            raise
        return None
    if (
        choice
        and choice["selected_candidate"] == "voice"
        and choice["confidence"] >= 0.7
    ):
        purpose["medium_reason"] = choice["motivation"]
        async with c.transaction():
            return await create(
                c,
                runtime.settings,
                row,
                row["origin"],
                purpose,
                at,
                invitation=row["id"],
            )
    return None
