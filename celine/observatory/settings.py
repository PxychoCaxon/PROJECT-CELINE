import os
import re
import sys
import json
from pathlib import Path
from .security import SECRET

CATEGORIES = {
    "Visual creativity": "visual|renderer",
    "Voice": "voice|audio",
    "Memory": "memory|retention|importance|working|thread|summary|context",
    "Resource limits": "^daily_|retry_limit|image_bytes|image_pixels|per_message",
    "Autonomy": "proactive|checkin|outreach|goal|intention|cooldown|sharing|autonomous",
    "Research": "web_|feeds|rss|youtube|research|interest|video|media|brave",
    "Models": "model|vision|embedding|temperature|llm",
    "Cognition": "assessment|compare|institution|dream|reflection|measurement|experience|review",
}
ENV = """DISCORD_BOT_TOKEN DATABASE_URL MODEL_TIMEOUT CELINE_MODEL CELINE_LLM_URL CELINE_VISION_URL
CELINE_VISION_MODEL CELINE_EMBEDDING_MODEL CELINE_READING_MODEL CELINE_REFLECTION_MODEL CELINE_AUDIO_MODEL
CELINE_YOUTUBE_KEY CELINE_BRAVE_KEY CELINE_YOUTUBE_CAPTIONS_TOKEN CELINE_RENDERER_URL CELINE_VOICE_ENABLED
CELINE_VOICE_CHANNEL_URL CELINE_VOICE_REFERENCE_TEXT CELINE_VOICE_REFERENCE CELINE_VOICE_DESIGN
CELINE_ALLOWED_USER_ID CELINE_ALLOWED_DM_CHANNEL_ID CELINE_ALLOWED_GUILDS CELINE_ALLOWED_CHANNELS
CELINE_DM_ENABLED CELINE_FORWARD_WEBHOOK CELINE_WEBHOOK_URL CELINE_INGEST_SECRET CELINE_CONTROL_SECRET
CELINE_PROACTIVE_CHANNELS""".split()


def settings(world, voice, language):
    source = {}
    for file in ("cognition", "world"):
        path = Path("config", file + ".json")
        for k in json.loads(path.read_text(encoding="utf8")):
            source[k] = path.as_posix()
    for k, e in (
        ("zone", "CELINE_TIMEZONE"),
        ("visual_enabled", "CELINE_VISUAL_ENABLED"),
    ):
        if os.getenv(e):
            source[k] = e
    result = []

    def add(k, v, src, group=None):
        if k.startswith("CELINE_WEBHOOK") or k.startswith("CELINE_ALLOWED"):
            group = "Integrations"
        category = group or next(
            (g for g, p in CATEGORIES.items() if re.search(p, k.lower())),
            "World" if k.islower() else "Integrations",
        )
        unit = next(
            (
                unit
                for unit in (
                    "minutes",
                    "hours",
                    "days",
                    "seconds",
                    "bytes",
                    "tokens",
                    "calls",
                    "requests",
                    "characters",
                )
                if k.endswith("_" + unit)
            ),
            None,
        )
        result.append(
            dict(
                key=k,
                value=v,
                source=src,
                category=category,
                type=type(v).__name__,
                unit=unit,
                restart=src not in ("Language", "Runtime", "Process memory"),
                sensitivity="presence only" if "presence only" in src else "owner",
            )
        )

    for k, v in world.cfg.items():
        add(
            k,
            "masked" if k == "seed" or SECRET.search(k) else v,
            source.get(k, "Runtime"),
        )
    for k in ENV:
        v = os.getenv(k)
        if k.endswith("_MODEL") or k in (
            "MODEL_TIMEOUT",
            "CELINE_DM_ENABLED",
            "CELINE_FORWARD_WEBHOOK",
            "CELINE_VOICE_ENABLED",
        ):
            add(k, v or "unset", "Environment")
        else:
            add(k, "configured" if v else "unset", "Environment · presence only")
    if voice:
        for k in ("device", "compute", "steps", "waiting", "inactivity", "energy"):
            add(k, getattr(voice.settings, k), "VoiceSettings", "Voice")
    add("Python", sys.version.split()[0], "Runtime", "General")
    add("Timezone", world.zone.key, source["zone"], "General")
    for k in (
        "retention",
        "optional_models",
        "reflection",
        "dream_associations",
        "web_search",
        "youtube_browsing",
        "rss_reading",
        "visual_enabled",
    ):
        add(k, world.cfg.get(k), source.get(k, "Runtime"), "General")
    add("Selected model", language.model, "Language", "Models")
    add("Recent model by task", language.used_models, "Language", "Models")
    add("Trace capacity", 80, "Process memory", "Observatory")
    add("Diagnostic capacity", 100, "Process memory", "Observatory")
    return result
