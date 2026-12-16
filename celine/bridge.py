"""One bot Gateway. The original bridge's allowlist, webhook envelope and HTTP contract."""

import asyncio
import json
import os
import time

import aiohttp
import discord

from .db import enqueue, log, now
from .workers import AttachmentReceipt, DeliveryError
from .world import DAY


def ids(value):
    values = set(filter(None, (v.strip() for v in value.split(","))))
    if any(not v.isascii() or not v.isdecimal() for v in values):
        raise ValueError("invalid Discord allowlist")
    return values


class Presence:
    def __init__(self, interval):
        self.interval, self.last, self.sent = interval, None, float("-inf")

    def due(self, desired, at):
        return self.last != desired and at - self.sent >= self.interval

    def applied(self, desired, at):
        self.last, self.sent = desired, at


class Bridge(discord.Client):
    def __init__(self, pool, engine, http, *, voice=None):
        self.allowed_users = ids(os.environ["CELINE_ALLOWED_USER_ID"])
        self.dm_channels = ids(os.getenv("CELINE_ALLOWED_DM_CHANNEL_ID", ""))
        self.allowed_guilds = ids(os.getenv("CELINE_ALLOWED_GUILDS", ""))
        self.allowed_channels = ids(os.getenv("CELINE_ALLOWED_CHANNELS", ""))
        self.proactive_channels = ids(os.getenv("CELINE_PROACTIVE_CHANNELS", ""))
        self.dm_enabled = os.getenv("CELINE_DM_ENABLED", "true").lower() == "true"
        if not self.allowed_users or bool(self.allowed_guilds) != bool(self.allowed_channels):
            raise ValueError("configure authorized users and paired guild/channel allowlists")
        intents = discord.Intents.none()
        intents.dm_messages = self.dm_enabled
        intents.guilds = intents.guild_messages = intents.message_content = bool(
            self.allowed_guilds
        )
        self.voice = voice
        if voice:
            intents.guilds = intents.voice_states = True
        super().__init__(intents=intents, max_messages=None)
        self.pool, self.engine, self.session = pool, engine, http
        self.projection = Presence(engine.world.cfg["presence_seconds"])
        self.mirror = os.getenv("CELINE_FORWARD_WEBHOOK", "false").lower() == "true"
        if self.mirror and not all(
            os.getenv(k) for k in ("CELINE_WEBHOOK_URL", "CELINE_INGEST_SECRET")
        ):
            raise ValueError("webhook forwarding requires URL and ingest secret")
        self.rate_until = 0.0
        self.reconnected = asyncio.Event()

    def allowed(self, row):
        if row["author"] not in self.allowed_users:
            return False
        if row["guild"]:
            return row["guild"] in self.allowed_guilds and row["channel"] in self.allowed_channels
        return self.dm_enabled and (not self.dm_channels or row["channel"] in self.dm_channels)

    async def on_ready(self):
        self.projection.last = None
        self.reconnected.set()
        log("gateway.ready")
        if self.voice:
            self.voice.state_changed()

    async def on_resumed(self):
        self.projection.last = None
        self.reconnected.set()
        log("gateway.resumed")
        if self.voice:
            self.voice.state_changed()

    async def on_disconnect(self):
        log("gateway.disconnected")
        if self.voice:
            self.voice.state_changed()

    async def on_voice_state_update(self, member, before, after):
        if self.voice and member.guild.id == self.voice.settings.guild:
            audio = self.voice.audio
            reason = None
            destination = self.voice.settings.channel
            if audio:
                if str(member.id) == audio.scope[0] and getattr(after.channel, "id", None) != destination:
                    reason = "participant_left"
                elif getattr(after.channel, "id", None) == destination and member.id not in (audio.self_id, int(audio.scope[0])):
                    reason = "channel_not_private"
                elif member.id == audio.self_id and after.channel and after.channel.id != destination:
                    reason = "bot_moved"
                elif member.id == audio.self_id and after.channel is None and self.is_ready():
                    reason = "bot_removed"
            self.voice.state_changed(reason)

    async def on_guild_channel_update(self, before, after):
        if self.voice and after.id == self.voice.settings.channel:
            self.voice.state_changed()

    async def reconcile(self):
        """Repair missed Gateway messages from authorized, addressable channel histories."""
        while True:
            try:
                try:
                    await asyncio.wait_for(self.reconnected.wait(), timeout=900)
                except TimeoutError:
                    pass
                self.reconnected.clear()
                if not self.is_ready():
                    continue
                until = now()
                floor = await self.pool.fetchval("SELECT replay_floor FROM world")
                if not floor:
                    self.reconnected.set()
                    await asyncio.sleep(2)
                    continue
                channels = (
                    self.dm_channels
                    | self.allowed_channels
                    | {
                        r["channel"]
                        for r in await self.pool.fetch("SELECT DISTINCT channel FROM inbound")
                    }
                )
                for cid in channels:
                    try:
                        dest = await self.fetch_channel(int(cid))
                        if isinstance(dest, discord.DMChannel):
                            if (
                                not self.dm_enabled
                                or str(dest.recipient.id) not in self.allowed_users
                            ):
                                continue
                        elif (
                            cid not in self.allowed_channels
                            or str(getattr(getattr(dest, "guild", None), "id", ""))
                            not in self.allowed_guilds
                        ):
                            continue
                        async for msg in dest.history(
                            after=max(floor, until - DAY),
                            before=until,
                            oldest_first=True,
                            limit=None,
                        ):
                            await self.ingest(msg, replay=True)
                    except (discord.Forbidden, discord.NotFound):
                        log("gateway.history_unavailable", channel=cid)
                await self.pool.execute(
                    "UPDATE world SET replay_floor=greatest(replay_floor,$1)", until
                )
            except Exception as e:
                log("gateway.history_retry", error=type(e).__name__)
                await asyncio.sleep(30)
                self.reconnected.set()

    async def project(self, desired):
        instant = time.monotonic()
        if self.is_ready() and self.projection.due(desired, instant):
            status, label = desired
            await self.change_presence(
                status=discord.Status(status), activity=discord.Game(name=label)
            )
            self.projection.applied(desired, instant)

    async def on_message(self, message):
        await self.ingest(message, replay=False)

    async def ingest(self, message, *, replay):
        if message.author.bot or len(message.content) > 8000:
            return
        row = {
            "id": str(message.id),
            "author": str(message.author.id),
            "channel": str(message.channel.id),
            "guild": str(message.guild.id) if message.guild else None,
            "body": message.content,
            "at": message.created_at,
        }
        if not self.allowed(row) or (
            not row["guild"] and not isinstance(message.channel, discord.DMChannel)
        ):
            return
        cfg = self.engine.world.cfg
        row["attachments"] = [
            {"id": str(a.id), "url": a.url, "type": a.content_type, "size": a.size}
            for a in getattr(message, "attachments", [])
            if a.content_type
            and a.content_type.split(";")[0]
            in ("image/jpeg", "image/png", "image/webp", "image/gif")
        ][: cfg.get("images_per_message", 3)]
        if cfg.get("visual_enabled") and cfg.get("visual_ingest"):
            editable = next((a for a in getattr(message, "attachments", [])
                             if a.filename.lower().endswith(".excalidraw") and a.size <= 480_000), None)
            if editable:
                row["attachments"] = [{
                    "id": str(editable.id), "url": editable.url,
                    "type": "application/x-excalidraw", "size": editable.size,
                }, *row["attachments"]][:cfg.get("images_per_message", 3)]
        if not row["body"] and not row["attachments"]:
            return
        delay = 1
        while not self.is_closed():
            try:
                async with self.pool.acquire() as c, c.transaction():
                    if replay:
                        floor = await c.fetchval(
                            "SELECT replay_floor FROM world WHERE id=1 FOR UPDATE"
                        )
                        if floor and row["at"] < floor:
                            return
                    inserted = await self.engine.receive(c, row, now())
                    if inserted and self.mirror:
                        payload = {
                            "event_type": "discord_message",
                            "discord_message_id": row["id"],
                            "channel_id": row["channel"],
                            "author_id": row["author"],
                            "is_bot": False,
                            "content": row["body"],
                            "created_at": row["at"].isoformat(),
                            "correlation_id": row["id"],
                            "attachments": [
                                {"id": str(a.id), "filename": a.filename}
                                for a in message.attachments[:12]
                            ],
                        }
                        await enqueue(
                            c,
                            "webhook:" + row["id"],
                            row,
                            "webhook",
                            row["id"],
                            now(),
                            now() + DAY,
                            json.dumps(payload),
                        )
                return
            except Exception as e:
                log("inbound.persistence_retry", ref=row["id"], error=type(e).__name__)
                await asyncio.sleep(delay)
                delay = min(60, 2 * delay)

    async def deliver(self, row, body, nonce):
        if not self.allowed(row):
            raise DeliveryError("forbidden")
        if row["reason"] == "webhook":
            if not self.mirror:
                raise DeliveryError("forbidden")
            url = os.environ["CELINE_WEBHOOK_URL"]
            headers = {"X-Celine-Secret": os.environ["CELINE_INGEST_SECRET"]}
            payload = json.loads(body)
        else:
            if time.monotonic() < self.rate_until:
                raise DeliveryError("rate_limit", self.rate_until - time.monotonic())
            url = "https://discord.com/api/v10/channels/" + row["channel"] + "/messages"
            headers = {"Authorization": "Bot " + os.environ["DISCORD_BOT_TOKEN"]}
            payload = {
                "content": body,
                "allowed_mentions": {"parse": [], "replied_user": False},
                "nonce": nonce,
                "enforce_nonce": True,
            }
            if row["reason"] == "reply":
                payload["message_reference"] = {
                    "message_id": row["ref"],
                    "fail_if_not_exists": False,
                }
        attachments = row.get("delivery_attachments", ())
        if attachments:
            form = aiohttp.FormData()
            payload["attachments"] = [{"id": index, "filename": attachment[0]}
                                      for index, attachment in enumerate(attachments)]
            form.add_field("payload_json", json.dumps(payload), content_type="application/json")
            for index, (name, mime, data) in enumerate(attachments):
                form.add_field(f"files[{index}]", data, filename=name, content_type=mime)
            request = {"data": form}
        else:
            request = {"json": payload}
        async with self.session.post(
            url,
            **request,
            headers=headers,
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=12),
        ) as r:
            if r.status == 429:
                delay = float((await r.json(content_type=None)).get("retry_after", 5))
                self.rate_until = time.monotonic() + delay
                raise DeliveryError("rate_limit", delay)
            if attachments and row["reason"] == "reply" and r.status in (400, 403, 413):
                raise DeliveryError("attachment_rejected")
            if 400 <= r.status < 500 or 300 <= r.status < 400:
                raise DeliveryError("forbidden")
            r.raise_for_status()
            if row["reason"] == "webhook":
                return row["id"]
            remaining = r.headers.get("X-RateLimit-Remaining")
            if remaining == "0":
                self.rate_until = time.monotonic() + float(
                    r.headers.get("X-RateLimit-Reset-After", 1)
                )
            message = await r.json()
            if attachments:
                returned = {a["filename"]: a["id"] for a in message.get("attachments", [])}
                if any(name not in returned for name, _, _ in attachments):
                    raise DeliveryError("attachment_acknowledgment_unknown")
                return AttachmentReceipt(message["id"], tuple(returned[name] for name, _, _ in attachments))
            return message["id"]
