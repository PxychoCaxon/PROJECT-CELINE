"""Bounded public content adapters. Destinations are selected by the application."""

import asyncio
import hashlib
import ipaddress
import json
import os
import re
from datetime import timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qs, urljoin, urlsplit

import aiohttp
from requests import Session
from requests.exceptions import RequestException
from youtube_transcript_api import YouTubeTranscriptApi, YouTubeTranscriptApiException
from aiohttp.resolver import ThreadedResolver
from defusedxml import ElementTree as XML

VIDEO = re.compile(r"[A-Za-z0-9_-]{11}\Z")
CDN = {"cdn.discordapp.com", "media.discordapp.net"}
YT = {"www.youtube.com", "m.youtube.com", "youtube.com", "youtu.be"}
PROVIDER_SWITCH = {"rss": "rss_reading", "youtube": "youtube_browsing", "web": "web_search"}
PROVIDER_KEYS = {"youtube": "CELINE_YOUTUBE_KEY", "web": "CELINE_BRAVE_KEY"}


class ProviderRateLimited(ValueError):
    pass


class ProviderNotConfigured(ValueError):
    pass


def enabled(cfg, provider):
    return cfg.get("optional_models") and cfg.get(PROVIDER_SWITCH[provider])


def configured(provider):
    return provider not in PROVIDER_KEYS or bool(os.getenv(PROVIDER_KEYS[provider]))


def admissible(url, hosts):
    try:
        p = urlsplit(url)
        return (
            p.scheme == "https"
            and p.hostname in hosts
            and not p.username
            and not p.password
            and p.port in (None, 443)
            and not re.search(r"[\s\\]", url)
        )
    except ValueError:
        return False


class PublicResolver(ThreadedResolver):
    async def resolve(self, *args, **kwargs):
        rows = await super().resolve(*args, **kwargs)
        if not rows or any(not ipaddress.ip_address(r["host"]).is_global for r in rows):
            raise ValueError("non-public address")
        return rows


class PublicHTTP:
    def __init__(self):
        self.session = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(resolver=PublicResolver()),
            timeout=aiohttp.ClientTimeout(total=12),
            cookie_jar=aiohttp.DummyCookieJar(),
            auto_decompress=False,
            headers={"Accept-Encoding": "identity"},
        )

    async def get(self, url, hosts, limit, types, params=None, *, headers=None):
        from .observatory import runtime
        with runtime.external("acquisition"):
            return await self._get(url,hosts,limit,types,params,headers=headers)

    async def _get(self, url, hosts, limit, types, params=None, *, headers=None):
        async with asyncio.timeout(12):
            for hop in range(3):
                if not admissible(url, hosts):
                    raise ValueError("unapproved URL")
                try:
                    ipaddress.ip_address(urlsplit(url).hostname)
                except ValueError:
                    pass
                else:
                    raise ValueError("literal IP destination")
                async with self.session.get(
                    url, params=params, headers=headers, allow_redirects=False
                ) as response:
                    if response.status in (301, 302, 303, 307, 308):
                        location = response.headers.get("Location")
                        if hop == 2 or params or headers or not location:
                            raise ValueError("provider redirect rejected")
                        url = urljoin(url, location)
                        continue
                    if response.status == 429:
                        raise ProviderRateLimited("provider rate limit")
                    if (
                        response.status != 200
                        or response.content_type not in types
                        or (response.content_length or 0) > limit
                    ):
                        raise ValueError("provider response unavailable")
                    data = bytearray()
                    async for chunk in response.content.iter_chunked(65536):
                        data.extend(chunk)
                        if len(data) > limit:
                            raise ValueError("provider limit")
                    return bytes(data)



class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean(value):
    parser = PlainText()
    parser.feed(value)
    return " ".join(" ".join(parser.parts).split())


class ArticleText(HTMLParser):
    """Only return publisher article/main content or an explicitly labeled metadata excerpt."""

    def __init__(self):
        super().__init__()
        self.sections = []
        self.title = []
        self.body = []
        self.excerpt = ""

    def handle_starttag(self, tag, attrs):
        if tag in ("article", "main", "title", "script", "style", "nav", "aside"):
            self.sections.append(tag)
        if tag == "meta":
            attrs = dict(attrs)
            if attrs.get("name") == "description" or attrs.get("property") == "og:description":
                self.excerpt = attrs.get("content") or ""

    def handle_endtag(self, tag):
        if tag in self.sections:
            self.sections = self.sections[: len(self.sections) - 1 - self.sections[::-1].index(tag)]

    def handle_data(self, value):
        if any(tag in self.sections for tag in ("script", "style", "nav", "aside")):
            return
        if "title" in self.sections:
            self.title.append(value)
        if "article" in self.sections or "main" in self.sections:
            self.body.append(value)


async def article_url(http, url, feed, cfg):
    hosts = {urlsplit(feed["url"]).hostname, *feed.get("article_hosts", [])}
    raw = await http.get(url, hosts, 768000, {"text/html", "application/xhtml+xml"})
    parser = ArticleText()
    parser.feed(raw.decode("utf-8", errors="replace"))
    body = " ".join(" ".join(parser.body).split()) or clean(parser.excerpt)
    limit = cfg["media_characters"]
    return {
        "title": " ".join(parser.title)[:400],
        "topic": feed["topic"],
        "url": url,
        "metadata": {
            "body": body[:limit],
            "coverage": "accessible article text"
            if parser.body and len(body) <= limit
            else "article excerpt"
            if body
            else "metadata only",
        },
    }


def videos(body, limit):
    found = {}
    if limit <= 0:
        return found
    for url in re.findall(r"https?://[^\s<>()]+", body):
        url = url.rstrip(".,!?'\"")
        if not admissible(url, YT):
            continue
        p = urlsplit(url)
        parts = p.path.strip("/").split("/")
        query = parse_qs(p.query)
        if p.hostname == "youtu.be" and len(parts) == 1:
            key = parts[0]
        elif parts == ["watch"]:
            key = query.get("v", [""])[0]
        elif len(parts) == 2 and parts[0] in ("shorts", "embed", "live"):
            key = parts[1]
        else:
            continue
        if VIDEO.fullmatch(key):
            found.setdefault(key, (query.get("t") or query.get("start") or [""])[0][:24])
        if len(found) >= limit:
            break
    return found


def parse_feed(raw, feed, limit):
    root = XML.fromstring(raw)
    if root.tag.split("}")[-1] not in ("rss", "feed", "RDF"):
        raise ValueError("expected syndication feed")
    items = []
    for entry in root.iter():
        if entry.tag.split("}")[-1] not in ("item", "entry"):
            continue
        fields = {
            e.tag.split("}")[-1]: "".join(e.itertext()).strip() or e.get("href", "") for e in entry
        }
        url = fields.get("link", "")
        if not admissible(url, {urlsplit(feed["url"]).hostname, *feed.get("article_hosts", [])}):
            continue
        title = clean(fields.get("title", ""))[:400]
        if not title:
            continue
        content = fields.get("encoded") or fields.get("content")
        body = clean(content or fields.get("description") or fields.get("summary", ""))
        key = hashlib.sha256(url.encode()).hexdigest()
        items.append(
            dict(
                key="rss:" + key,
                provider="rss",
                url=url,
                title=title,
                topic=feed["topic"],
                metadata=dict(
                    body=body[:limit],
                    coverage="feed content" if content else "feed excerpt",
                    truncated=len(body) > limit,
                    author=fields.get("creator", fields.get("author", ""))[:200],
                    published=fields.get("pubDate", fields.get("published", ""))[:100],
                    feed=feed["id"],
                    reliability=feed.get("reliability", "unspecified"),
                ),
            )
        )
        if len(items) == 100:
            break
    return items


class Transcripts(Protocol):
    async def fetch(self, video_id: str) -> list[dict]: ...


class AuthorizedFiles:
    """Operator-supplied, authorized timestamped captions or audio for an exact video ID."""

    def __init__(self, language):
        self.language = language

    async def fetch(self, video_id):
        if not VIDEO.fullmatch(video_id):
            return []
        root = Path("/run/celine-media")
        path = root / (video_id + ".json")
        if path.is_file() and path.stat().st_size <= 2_000_000:
            rows = json.loads(await asyncio.to_thread(path.read_bytes))
            if not isinstance(rows, list) or len(rows) > 20000:
                raise ValueError("invalid captions")
            segments = []
            for row in rows[:20000]:
                if (
                    isinstance(row, dict)
                    and type(row.get("start")) in (int, float)
                    and 0 <= row["start"] < 86400
                    and isinstance(row.get("text"), str)
                ):
                    line = clean(row["text"])
                    if line and (not segments or segments[-1]["text"] != line):
                        segments.append({"start": row["start"], "text": line})
            return sorted(segments, key=lambda x: x["start"])
        audio = root / (video_id + ".wav")
        if (
            os.getenv("CELINE_AUDIO_MODEL")
            and audio.is_file()
            and audio.stat().st_size <= 8_000_000
        ):
            return [
                {
                    "start": 0,
                    "text": await self.language.transcribe(
                        await asyncio.to_thread(audio.read_bytes)
                    ),
                }
            ]
        return []


class CaptionSources(AuthorizedFiles):
    async def fetch(self, video_id):
        if not VIDEO.fullmatch(video_id):
            return []
        rows = await super().fetch(video_id)
        if rows:
            return rows
        try:
            return await asyncio.wait_for(asyncio.to_thread(self.public, video_id), timeout=15)
        except (YouTubeTranscriptApiException, RequestException, TimeoutError, ValueError):
            return []

    @staticmethod
    def public(video_id):
        class TimedSession(Session):
            def request(self, method, url, **kwargs):
                kwargs.setdefault("timeout", (3, 6))
                return super().request(method, url, **kwargs)

        with TimedSession() as session:
            snippets = YouTubeTranscriptApi(http_client=session).fetch(video_id)
            rows = []
            for snippet in snippets:
                line = " ".join(snippet.text.split())
                if line and (not rows or line != rows[-1]["text"]):
                    rows.append({"start": snippet.start, "text": line})
            return rows


def duration(text):
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", text)
    return sum(int(v or 0) * n for v, n in zip(m.groups(), (3600, 60, 1))) if m else 0


def vtt_segments(raw):
    rows = []
    for block in re.split(r"\n\s*\n", raw.decode("utf-8-sig").replace("\r", "")):
        lines = block.splitlines()
        for i, line in enumerate(lines):
            match = re.match(r"(?:(\d+):)?(\d{2}):(\d{2}\.\d+)\s+-->", line)
            if match:
                start = 3600 * int(match[1] or 0) + 60 * int(match[2]) + float(match[3])
                text = clean(" ".join(lines[i + 1 :]))
                if text and (not rows or rows[-1]["text"] != text):
                    rows.append({"start": start, "text": text})
                break
    return rows


async def reserve_request(c, at, limit):
    reserved = await c.fetchval(
        """INSERT INTO daily_usage(day,task,calls) VALUES($1,'youtube.api',1)
        ON CONFLICT(day,task) DO UPDATE SET calls=daily_usage.calls+1 WHERE daily_usage.calls<$2 RETURNING calls""",
        at.date(),
        limit,
    )
    if not reserved:
        raise ProviderRateLimited("YouTube budget exhausted")


class WebSearch:
    def __init__(self, http, cfg):
        self.http, self.cfg = http, cfg

    async def discover(self, c, topic, at):
        key = os.getenv("CELINE_BRAVE_KEY")
        if not key:
            raise ProviderNotConfigured("web search key unavailable")
        limit = self.cfg["web_candidates"]
        reserved = await c.fetchval(
            """INSERT INTO daily_usage(day,task,calls) VALUES($1,'web.api',1)
            ON CONFLICT(day,task) DO UPDATE SET calls=daily_usage.calls+1
            WHERE daily_usage.calls<$2 RETURNING calls""",
            at.date(),
            self.cfg["web_daily_requests"],
        )
        if not reserved:
            raise ProviderRateLimited("web search budget exhausted")
        raw = await self.http.get(
            "https://api.search.brave.com/res/v1/web/search", {"api.search.brave.com"},
            512000, {"application/json"},
            {"q": topic[:550], "count": limit, "text_decorations": "false"},
            headers={"X-Subscription-Token": key},
        )
        items = []
        for result in json.loads(raw).get("web", {}).get("results", [])[:limit]:
            url = result.get("url", "").split("#", 1)[0]
            title = clean(result.get("title") or "")[:400]
            if not title or not admissible(url, set(self.cfg["web_article_hosts"])):
                continue
            items.append(dict(
                key="web:" + hashlib.sha256(url.encode()).hexdigest(),
                provider="web", url=url, title=title, topic=topic,
                metadata=dict(body=clean(result.get("description") or "")[:4000],
                              coverage="search excerpt" if result.get("description") else "metadata only", reliability="search excerpt",
                              provenance="Brave Search"),
            ))
        return items


class YouTube:
    def __init__(self, http, transcripts, cfg):
        self.http, self.transcripts, self.cfg = http, transcripts, cfg

    async def api(self, c, method, params, at):
        cache = method + ":" + json.dumps(params, sort_keys=True)
        previous = await c.fetchval(
            "SELECT value FROM provider_cache WHERE key=$1 AND expires>$2", cache, at
        )
        if previous is not None:
            return previous
        key = os.getenv("CELINE_YOUTUBE_KEY")
        if not key:
            raise ProviderNotConfigured("YouTube search key unavailable")
        await reserve_request(c, at, self.cfg["youtube_daily_requests"])
        raw = await self.http.get(
            "https://www.googleapis.com/youtube/v3/" + method,
            {"www.googleapis.com"},
            512000,
            {"application/json"},
            {**params, "key": key},
        )
        items = json.loads(raw)["items"]
        await c.execute(
            """INSERT INTO provider_cache VALUES($1,$2,$3) ON CONFLICT(key) DO UPDATE SET
            value=excluded.value,expires=excluded.expires""",
            cache,
            items,
            at + timedelta(hours=8),
        )
        return items

    async def discover(self, c, topic, at):
        results = await self.api(
            c,
            "search",
            dict(
                part="snippet",
                q=topic,
                type="video",
                maxResults=str(self.cfg["youtube_candidates"]),
            ),
            at,
        )
        ids = [r["id"]["videoId"] for r in results if VIDEO.fullmatch(r["id"].get("videoId", ""))]
        return await self.metadata(c, ids, topic, at) if ids else []

    async def metadata(self, c, ids, topic, at):
        rows = await self.api(
            c, "videos", dict(part="snippet,contentDetails", id=",".join(ids)), at
        )
        items = []
        for row in rows:
            s = row["snippet"]
            if row["id"] not in ids:
                continue
            items.append(
                dict(
                    key="yt:" + row["id"],
                    provider="youtube",
                    url="https://www.youtube.com/watch?v=" + row["id"],
                    title=clean(s["title"])[:400],
                    topic=topic,
                    metadata=dict(
                        body=clean(s.get("description", ""))[:4000],
                        channel=s["channelTitle"],
                        published=s["publishedAt"],
                        seconds=duration(row["contentDetails"]["duration"]),
                        coverage="metadata only",
                    ),
                )
            )
        return items

    async def shared(self, c, key, at):
        url = "https://www.youtube.com/watch?v=" + key
        item = dict(key="yt:"+key, provider="youtube", url=url, title="", topic="",
                    metadata={"body":"","coverage":"unavailable"})
        if self.cfg["optional_models"]:
            await self.captions(item, c, at)
            if item["metadata"]["body"]:
                return item
        try:
            item = (await self.metadata(c, [key], "", at))[0]
        except (ValueError, KeyError, IndexError, aiohttp.ClientError, TimeoutError):
            url = "https://www.youtube.com/watch?v=" + key
            item = dict(
                key="yt:" + key,
                provider="youtube",
                url=url,
                title="",
                topic="",
                metadata={"body": "", "coverage": "unavailable"},
            )
            try:
                data = json.loads(
                    await self.http.get(
                        "https://www.youtube.com/oembed",
                        {"www.youtube.com"},
                        32000,
                        {"application/json"},
                        {"url": url, "format": "json"},
                    )
                )
                item.update(title=clean(data["title"])[:400])
                item["metadata"].update(
                    channel=data.get("author_name", ""), coverage="metadata only"
                )
            except (ValueError, KeyError, aiohttp.ClientError, TimeoutError):
                pass
        return item

    async def captions(self, item, c, at):
        try:
            rows = await self.transcripts.fetch(item["key"][3:])
            token = os.getenv("CELINE_YOUTUBE_CAPTIONS_TOKEN")
            if not rows and token:
                hosts = {"www.googleapis.com"}
                url = "https://www.googleapis.com/youtube/v3/captions"
                headers = {"Authorization": "Bearer " + token}
                await reserve_request(c, at, self.cfg["youtube_daily_requests"])
                raw = await self.http.get(
                    url,
                    hosts,
                    128000,
                    {"application/json"},
                    {"part": "snippet", "videoId": item["key"][3:]},
                    headers=headers,
                )
                tracks = json.loads(raw)["items"]
                tracks.sort(key=lambda t: t.get("snippet", {}).get("language") != "en")
                if tracks and re.fullmatch(r"[\w=-]{1,300}", tracks[0]["id"]):
                    await reserve_request(c, at, self.cfg["youtube_daily_requests"])
                    data = await self.http.get(
                        url + "/" + tracks[0]["id"],
                        hosts,
                        2_000_000,
                        {"application/octet-stream", "text/vtt", "text/plain"},
                        {"tfmt": "vtt"},
                        headers=headers,
                    )
                    rows = vtt_segments(data)
        except (ValueError, KeyError, OSError, aiohttp.ClientError, TimeoutError):
            rows = []
        if rows:
            data = "\n".join(f"{r['start']:.0f}s {r['text']}" for r in rows)
            limit = self.cfg["media_characters"]
            item["metadata"].update(
                body=data[:limit],
                coverage="transcript excerpt" if len(data) > limit else "transcript",
                truncated=len(data) > limit,
            )
        return item
