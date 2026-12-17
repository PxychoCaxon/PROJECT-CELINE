"""Pure scheduling rules. All public instants are aware UTC datetimes."""

import hashlib
import json
import math
import os
import random
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

MINUTE = timedelta(minutes=1)
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Slot:
    kind: str
    start: datetime
    end: datetime
    reason: str
    comparison: dict | None = None


def wall_candidates(day, clock, zone):
    naive = datetime.combine(day, clock)
    instants = {naive.replace(tzinfo=zone, fold=i).astimezone(UTC) for i in (0, 1)}
    return sorted(t for t in instants if t.astimezone(zone).replace(tzinfo=None) == naive)


def validate_live(cfg):
    for key in (
        "causal_assessments", "compare_discretionary", "retention", "visual_enabled",
        "visual_requested", "visual_autonomous", "visual_creative", "visual_ingest", "visual_sharing",
        "optional_models", "youtube_browsing", "rss_reading", "web_search", "reflection",
        "dream_associations", "proactive", "personal_checkins",
    ):
        if key in cfg and type(cfg[key]) is not bool:
            raise ValueError("invalid boolean setting: " + key)
    for key in ("checkin_chance", "checkin_threshold", "study_outreach_chance"):
        if key in cfg and (type(cfg[key]) not in (int, float) or not 0 <= cfg[key] <= 1):
            raise ValueError("setting outside unit interval: " + key)
    for key in ("debounce_seconds", "temperature", "proactive_cooldown_hours",
                "checkin_cooldown_hours", "study_outreach_cooldown_hours"):
        if key in cfg and (type(cfg[key]) not in (int, float)
                           or not math.isfinite(cfg[key]) or cfg[key] < 0):
            raise ValueError("invalid nonnegative setting: " + key)
    if "quiet_hours" in cfg:
        hours = cfg["quiet_hours"]
        if not isinstance(hours, list) or len(hours) != 2 or any(
            type(hour) is not int or not 0 <= hour <= 23 for hour in hours
        ):
            raise ValueError("quiet_hours requires two civil hours from 0 through 23")
    for key in ("idle_minutes", "away_minutes", "topic_cooldown_hours", "video_min_seconds"):
        if key in cfg and (type(cfg[key]) is not int or cfg[key] < 0):
            raise ValueError("invalid nonnegative setting: " + key)
    if cfg["video_min_seconds"] > cfg["video_max_seconds"]:
        raise ValueError("video_min_seconds exceeds video_max_seconds")
    if cfg.get("idle_minutes", 15) > cfg.get("away_minutes", 90):
        raise ValueError("idle_minutes exceeds away_minutes")
    feeds = cfg["feeds"]
    if not isinstance(feeds, list):
        raise ValueError("feeds must be a list")
    ids = set()
    for feed in feeds:
        if not isinstance(feed, dict) or any(
            not isinstance(feed.get(key), str) or not feed[key].strip()
            for key in ("id", "url", "topic")
        ) or feed["id"] in ids:
            raise ValueError("invalid RSS feed or duplicate feed ID")
        ids.add(feed["id"])
        url = urlsplit(feed["url"])
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.port not in (None, 443):
            raise ValueError("RSS feed must use a public HTTPS URL")
        if "hours" in feed and (type(feed["hours"]) not in (int, float)
                                or not math.isfinite(feed["hours"]) or feed["hours"] <= 0):
            raise ValueError("RSS feed interval must be positive")
        if "reliability" in feed and not isinstance(feed["reliability"], str):
            raise ValueError("RSS reliability is a text label")
        hosts = feed.get("article_hosts", [])
        if not isinstance(hosts, list) or any(
            not isinstance(host, str) or not host or "/" in host or host != host.lower() for host in hosts
        ):
            raise ValueError("invalid RSS article host list")


class World:
    def __init__(self, config=None, *, historical=False):
        self.cfg = config or json.loads(Path("config/world.json").read_text(encoding="utf8"))
        if not historical:
            self.cfg = {
                **json.loads(Path("config/cognition.json").read_text(encoding="utf8")),
                **self.cfg,
            }
            visual = os.getenv("CELINE_VISUAL_ENABLED", "").lower()
            if visual:
                if visual not in ("true", "false"):
                    raise ValueError("invalid CELINE_VISUAL_ENABLED")
                self.cfg["visual_enabled"] = visual == "true"
            validate_live(self.cfg)
            completion = self.cfg["model_completion_tokens"]
            if type(completion) is not int or not 768 <= completion <= 16384:
                raise ValueError("invalid model_completion_tokens")
            if self.cfg.get("visual_enabled"):
                limits = {
                    "visual_daily_renders": (1, 100),
                    "visual_daily_model_calls": (1, 100),
                    "visual_concurrency": (1, 2),
                    "visual_scene_elements": (4, 128),
                    "visual_brief_model_tokens": (1800, 16384),
                    "visual_model_tokens": (1800, 16384),
                    "visual_artifact_bytes": (65536, 33554432),
                    "visual_preview_bytes": (65536, 4194304),
                    "visual_attachment_bytes": (65536, 8388608),
                    "visual_storage_bytes": (1048576, 2147483648),
                    "visual_timeout": (22, 60),
                    "visual_retry_limit": (1, 8),
                    "visual_retention_days": (1, 3650),
                    "visual_revision_days": (1, 3650),
                }
                for key, (low, high) in limits.items():
                    if type(self.cfg[key]) is not int or not low <= self.cfg[key] <= high:
                        raise ValueError("invalid " + key)
        self.zone = ZoneInfo(
            self.cfg["zone"] if historical else os.getenv("CELINE_TIMEZONE") or self.cfg["zone"]
        )
        self.cfg["zone"] = self.zone.key
        self.activities = {"draw": ["working on a drawing", "idle", 18], **self.cfg["activities"]}
        self.windows = [(time.fromisoformat(t), weights) for t, weights in self.cfg["windows"]]
        if not self.windows or self.windows[0][0] != time.min or self.windows != sorted(
            self.windows, key=lambda w: w[0]
        ):
            raise ValueError("routine must start at midnight with ordered windows")
        if not 0 <= self.cfg["interruption_chance"] <= 1:
            raise ValueError("invalid interruption chance")
        if len({t for t, _ in self.windows}) != len(self.windows):
            raise ValueError("duplicate routine boundary")
        for _, weights in self.windows:
            if not isinstance(weights, dict) or not weights or any(
                k not in self.activities or type(w) not in (int, float) or not math.isfinite(w) or w <= 0
                for k, w in weights.items()
            ):
                raise ValueError("invalid routine weights")
        if not historical and self.cfg["interruption_chance"] > 0.01:
            raise ValueError("stochastic commitment conflicts are capped at one percent")
        for key in (
            "daily_autonomous_calls",
            "review_interval_minutes",
            "max_active_goals",
            "daily_new_goals",
            "discovery_intention_hours",
            "social_intention_hours",
            "youtube_candidates",
            "rss_candidates",
            "web_candidates",
            "web_daily_requests",
            "chunk_characters",
            "image_bytes",
            "image_pixels",
            "daily_background_calls",
            "daily_reflection_calls",
            "working_days",
            "rss_poll_hours",
            "thread_days",
            "youtube_daily_requests",
            "context_characters",
            "research_depth",
            "max_latency_hours",
            "summary_turns",
            "daily_interaction_calls",
            "daily_optional_calls",
            "video_max_seconds",
            "media_characters",
        ):
            if key in self.cfg and (type(self.cfg[key]) is not int or self.cfg[key] <= 0):
                raise ValueError("invalid positive setting: " + key)
        for key in (
            "youtube_sessions",
            "rss_sessions",
            "web_sessions",
            "proactive_daily",
            "images_per_message",
            "urls_per_message",
        ):
            if key in self.cfg and (type(self.cfg[key]) is not int or self.cfg[key] < 0):
                raise ValueError("invalid nonnegative setting: " + key)
        capacity = self.cfg.get("institution_daily_capacity", 2)
        if type(capacity) is not int or not 0 <= capacity <= 2:
            raise ValueError("invalid institution_daily_capacity")
        if not historical:
            hosts = self.cfg["web_article_hosts"]
            if not isinstance(hosts, list) or any(
                not isinstance(host, str) or not host or "/" in host or host != host.lower()
                for host in hosts
            ) or self.cfg["web_candidates"] > 20:
                raise ValueError("invalid web search configuration")
            weights = self.cfg["importance_weights"]
            if (
                set(weights)
                != {"usefulness", "personal", "novelty", "significance", "recurrence", "continuity"}
                or any(type(v) not in (float, int) or not 0 <= v <= 1 for v in weights.values())
                or sum(weights.values()) <= 0
            ):
                raise ValueError("invalid importance weights")
        if "sharing_weights" in self.cfg:
            weights = self.cfg["sharing_weights"]
            if set(weights) != {
                "engagement",
                "novelty",
                "desire_to_discuss",
                "participant_relevance",
                "significance",
                "repetition_cost",
            } or any(
                type(v) not in (int, float) or not 0 <= (v if k != "repetition_cost" else -v) <= 1
                for k, v in weights.items()
            ):
                raise ValueError("invalid sharing weights")
        for key in (
            "proactive_threshold",
            "interest_alpha",
            "retention_threshold",
            "experience_significance",
            "measurement_variation",
        ):
            if key in self.cfg and (
                type(self.cfg[key]) not in (int, float) or not 0 <= self.cfg[key] <= 1
            ):
                raise ValueError("setting outside unit interval: " + key)
        for key in (
            "heartbeat_seconds",
            "presence_seconds",
            "conversation_minutes",
            "interruption_minutes",
            "horizon_days",
            "retry_limit",
            "memory_limit",
            "appointment_minutes",
        ):
            if type(self.cfg[key]) is not int or self.cfg[key] <= 0:
                raise ValueError("invalid positive setting: " + key)

    def rng(self, key):
        return random.Random(hashlib.sha256(f"{self.cfg['seed']}:{key}".encode()).digest())

    @lru_cache(maxsize=128)
    def day(self, day):
        bounds = []
        for clock, weights in self.windows + [(time.min, {})]:
            local_day = day if weights else day + DAY
            # A routine boundary in a spring gap moves to the first real minute.
            naive = datetime.combine(local_day, clock)
            while not (options := wall_candidates(naive.date(), naive.time(), self.zone)):
                naive += MINUTE
            bounds.append((options[0], weights))
        slots = []
        for (start, weights), (end, _) in zip(bounds, bounds[1:]):
            rng = self.rng(start.isoformat())
            cursor = start
            while cursor < end:
                choices = list(weights)
                if len(choices) > 1 and slots and slots[-1].kind in choices:
                    choices.remove(slots[-1].kind)
                kind = rng.choices(choices, weights=[weights[k] for k in choices])[0]
                stop = end if len(weights) == 1 else min(end, cursor + MINUTE * rng.randint(35, 75))
                slots.append(
                    Slot(
                        kind,
                        cursor,
                        stop,
                        "fixed research routine"
                        if len(weights) == 1
                        else "weighted room activity, seed " + start.isoformat(),
                    )
                )
                cursor = stop
        return slots

    def routine(self, instant):
        return next(
            s for s in self.day(instant.astimezone(self.zone).date()) if s.start <= instant < s.end
        )

    def available_window(self, start, end):
        cursor = start
        while cursor < end:
            slot = self.routine(cursor)
            if self.activities[slot.kind][2] >= 70:
                return False
            cursor = slot.end
        return True

    def resolve(self, expression, reference):
        """A deliberately bounded local-date grammar. Ambiguous civil times need clarification."""
        value = expression.strip().lower().replace(".", "")
        match = re.fullmatch(
            r"(today|tomorrow|\d{4}-\d{2}-\d{2})(?: at|,)?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?",
            value,
        )
        if not match:
            return None
        day, hour, minutes, meridiem = match.groups()
        local_date = reference.astimezone(self.zone).date()
        try:
            if day == "tomorrow":
                local_date += DAY
            elif day != "today":
                local_date = date.fromisoformat(day)
            h = int(hour)
            if meridiem:
                if not 1 <= h <= 12:
                    return None
                h = h % 12 + 12 * (meridiem == "pm")
            elif 1 <= h <= 12 and (minutes is None or len(hour) < 2):
                return None
            options = wall_candidates(local_date, time(h, int(minutes or 0)), self.zone)
            return options[0] if len(options) == 1 else None
        except ValueError:
            return None

    def quiet(self, instant, hours):
        start, end = hours
        hour = instant.astimezone(self.zone).hour
        return start <= hour < end if start <= end else hour >= start or hour < end

    def presence(self, kind, start=None):
        label, status, _ = self.activities[kind]
        variants = self.cfg.get("presence_variants", {}).get(kind, [])
        if start and variants:
            label = self.rng(f"presence:{kind}:{start.isoformat()}").choice(variants)
        return status, label
