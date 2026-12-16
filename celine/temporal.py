"""Conversation expectations are derived from authorized turns and elapsed time."""

import re
from datetime import timedelta

from .db import event, schedule

NUMBERS = dict(zip("one two three four five six seven eight nine ten".split(), range(1, 11)))
NUMBERS.update(fifteen=15, twenty=20, thirty=30, sixty=60, half=0.5, quarter=0.25)
DURATION = re.compile(
    r"\b(\d{1,3}|" + "|".join(NUMBERS) + r")\s+(?:(?:an?|of an)\s+)?(minutes?|mins?|hours?|hrs?)\b",
    re.I,
)


def expectation(text, at):
    text = text.casefold().replace("’", "'").strip()
    if re.match(
        r"^(?:please )?(?:leave me alone|pause (?:this|the conversation)|don't (?:message|contact) me)\b",
        text,
    ):
        duration = DURATION.search(text)
        if duration:
            value = duration[1]
            minutes = int(value) if value.isdigit() else NUMBERS[value]
            minutes *= 60 if duration[2].startswith("h") else 1
            return (
                "WAITING_UNTIL_TIME",
                at + timedelta(minutes=min(7 * 1440, minutes)),
                "participant requested space",
            )
        return "PAUSED", None, "participant requested space"
    if re.match(
        r"^(?:goodbye|bye|good ?night|talk later|(?:i'm |i am )?(?:going to sleep|heading to bed))[.! ]*$",
        text,
    ):
        # Closing this exchange has no effect on durable contact preferences.
        return "CLOSED", None, None
    image = re.search(
        r"\b(?:i'll|i will|let me)\s+send\b.{0,40}\b(picture|image|photo|drawing)\b", text
    )
    absence = re.search(
        r"\b(?:brb|(?:i'll|i will) be (?:right )?back|give me (?:a moment|a minute|\d+))\b", text
    )
    wait = re.search(r"(?:^|[.!?,\n])\s*(?:please )?wait\b", text)
    if (
        image
        or absence
        or (wait and ("?" not in text[wait.end() :] or DURATION.search(text[wait.end() :])))
    ):
        match = DURATION.search(text)
        if match:
            value = match[1]
            minutes = int(value) if value.isdigit() else NUMBERS[value]
            minutes *= 60 if match[2].startswith("h") else 1
            return (
                "WAITING_UNTIL_TIME",
                at + timedelta(minutes=min(7 * 1440, minutes)),
                "participant return",
            )
        return (
            "WAITING_FOR_USER",
            None,
            "image"
            if re.search(r"\b(picture|image|photo|drawing)\b", text)
            else "participant return",
        )
    return "ACTIVE", None, None


async def observe(c, msg, busy, cfg):
    state, until, expected = expectation(msg["body"], msg["at"])
    old = await c.fetchrow(
        "SELECT * FROM conversation_thread WHERE author=$1 AND channel=$2",
        msg["author"],
        msg["channel"],
    )
    if old and old["last_user"] > msg["at"]:
        return
    if busy and state == "ACTIVE":
        state = "CELINE_BUSY"
    # An intervening caption or clarification need not fulfill an expected image.
    if (
        old
        and old["state"] == "WAITING_FOR_USER"
        and old["expectation"] == "image"
        and msg["at"] - old["last_user"] < timedelta(minutes=cfg.get("away_minutes", 90))
        and state in ("ACTIVE", "CELINE_BUSY")
        and not msg.get("attachments")
        and not re.search(r"never mind|nevermind|forget it|back now", msg["body"], re.I)
    ):
        state, expected = "WAITING_FOR_USER", "image"
    await c.execute(
        """INSERT INTO conversation_thread(author,channel,state,last_user,until_at,expectation,source,unresolved)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT(author,channel) DO UPDATE SET
        previous_state=conversation_thread.state,previous_user=conversation_thread.last_user,
        previous_expectation=conversation_thread.expectation,
        state=excluded.state,last_user=excluded.last_user,until_at=excluded.until_at,
        expectation=excluded.expectation,source=excluded.source,turns=conversation_thread.turns+1,
        unresolved=coalesce(excluded.unresolved,conversation_thread.unresolved)""",
        msg["author"],
        msg["channel"],
        state,
        msg["at"],
        until,
        expected,
        msg["id"],
        msg["body"][:450] if "?" in msg["body"] else None,
    )
    if (
        old
        and (old["turns"] + 1) % cfg.get("summary_turns", 12) == 0
        and cfg.get("retention")
        and cfg.get("optional_models")
    ):
        job = await schedule(
            c, msg["at"], "conversation.summarize", "thread:" + msg["id"], {"message": msg["id"]}
        )
        if job:
            await c.execute("UPDATE event SET actor=$2 WHERE id=$1", job, msg["author"])
    if not old or old["state"] != state:
        await event(
            c,
            msg["at"],
            "conversation." + state.lower(),
            msg["id"],
            actor=msg["author"],
            previous=old["state"] if old else None,
        )


async def elapse(c, at, cfg):
    rows = await c.fetch(
        """UPDATE conversation_thread SET state=CASE
        WHEN last_user < $4 THEN 'CLOSED'
        WHEN last_user < $2 THEN 'USER_AWAY_INFERRED' ELSE 'IDLE' END,
        unresolved=CASE WHEN last_user < $4 THEN NULL ELSE unresolved END,
        summary=CASE WHEN last_user < $4 THEN NULL ELSE summary END, until_at=NULL,expectation=NULL
        WHERE (state IN ('ACTIVE','CELINE_BUSY') AND last_user < $3)
        OR (state='IDLE' AND last_user < $2) OR (state='WAITING_UNTIL_TIME' AND until_at <= $1)
        OR (state='WAITING_FOR_USER' AND last_user < $2)
        OR (state='USER_AWAY_INFERRED' AND last_user < $4)
        RETURNING source,author,state""",
        at,
        at - timedelta(minutes=cfg.get("away_minutes", 90)),
        at - timedelta(minutes=cfg.get("idle_minutes", 15)),
        at - timedelta(days=cfg.get("thread_days", 7)),
    )
    for row in rows:
        await event(
            c, at, "conversation." + row["state"].lower(), row["source"], actor=row["author"]
        )
