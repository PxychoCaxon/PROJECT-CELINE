"""Normalize provider answer wrappers before application schema validation."""

import json
import math
import re


MAX_ANSWER_CHARS = 128_000
THOUGHT_START = re.compile(r"\A(?:<(think|thinking|reasoning|analysis)>|<\|channel>(?:thought|analysis)\b)", re.I)
FINAL_START = re.compile(r"\A<\|channel>final\s*", re.I)
TURN_END = re.compile(r"(?:<turn\|>|<end_of_turn>)\s*\Z")
FENCE = re.compile(r"(?ms)^[ \t]*```(?:json)?[ \t]*\r?\n(.*?)^[ \t]*```[ \t]*(?=\r?$)", re.I)
OBJECT_START = re.compile(r'[\[{]')
FINAL_TAG = re.compile(r"\A<(answer|final)>(.*)</\1>\Z", re.I | re.S)
FINAL_HEADER = re.compile(r"^[ \t]*final answer:[ \t]*", re.I | re.M)


class InvalidModelOutput(ValueError):
    pass


def thought_end(content, match):
    if match[1] is None:
        marker = "<channel|>"
        end = content.find(marker, match.end())
        if end >= 0:
            return end + len(marker)
    else:
        depth = 1
        tags = re.compile(r"<(/?)" + match[1] + ">", re.I)
        for tag in tags.finditer(content, match.end()):
            depth += -1 if tag[1] else 1
            if depth == 0:
                return tag.end()
    raise InvalidModelOutput("unfinished provider reasoning")


def answer_text(content):
    """Discard reasoning channels without interpreting tags inside answer strings."""
    if isinstance(content, list):
        content = "".join(
            part["text"] for part in content
            if isinstance(part, dict) and part.get("type") in ("text", "output_text")
            and isinstance(part.get("text"), str)
        )
    if not isinstance(content, str) or len(content) > MAX_ANSWER_CHARS:
        raise InvalidModelOutput("invalid provider answer size or type")
    content = content.lstrip("\ufeff \t\r\n")
    for _ in range(64):
        match = THOUGHT_START.match(content)
        if not match:
            break
        content = content[thought_end(content, match):].lstrip()
    else:
        raise InvalidModelOutput("too many provider reasoning blocks")
    # Gemma may emit the channel name after the template has supplied the opening token.
    if re.match(r"\A(?:thought|analysis)\r?\n", content):
        _, marker, tail = content.partition("<channel|>")
        if not marker:
            raise InvalidModelOutput("unfinished provider reasoning")
        content = tail.lstrip()
    content = TURN_END.sub("", content).strip()
    if FINAL_START.match(content):
        content = FINAL_START.sub("", content).removesuffix("<channel|>").strip()
    if final := FINAL_TAG.fullmatch(content):
        content = final[2].strip()
    if not content:
        raise InvalidModelOutput("provider returned no answer")
    return content


def unique_fields(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise InvalidModelOutput("duplicate model answer field")
        fields[key] = value
    return fields


def finite_number(token):
    value = float(token)
    if not math.isfinite(value):
        raise InvalidModelOutput("non-finite model answer number")
    return value


DECODER = json.JSONDecoder(
    object_pairs_hook=unique_fields, parse_float=finite_number, parse_constant=finite_number,
)


def parse_object(content):
    """Extract one complete object. Preserve JSON values and reject ambiguous answers."""
    try:
        if not content.startswith(("{", "[")):
            headers = list(FINAL_HEADER.finditer(content))
            if len(headers) > 1:
                raise InvalidModelOutput("multiple final answer boundaries")
            if headers:
                content = content[headers[0].end():]
        first = OBJECT_START.search(content)
        if first is None or first[0] != "{":
            raise InvalidModelOutput("expected a model answer object")
        value, end = DECODER.raw_decode(content, first.start())
        if OBJECT_START.search(content, end):
            raise InvalidModelOutput("multiple or ambiguous model answer objects")
        return value
    except (ValueError, RecursionError) as exc:
        if isinstance(exc, InvalidModelOutput):
            raise
        raise InvalidModelOutput("malformed model answer object") from None


def model_object(content):
    return parse_object(answer_text(content))


def completion(content, *, voice=False, verdict=False):
    content = answer_text(content)
    if voice:
        fence = FENCE.search(content)
        if not content.startswith("{") and not (fence and fence[1].lstrip().startswith("{")):
            return {"text": content}
    if verdict:
        fence = FENCE.fullmatch(content)
        word = (fence[1] if fence else content).strip().casefold().rstrip(".")
        word = re.sub(r"\A(?:final )?answer:\s*", "", word)
        if word in ("yes", "no", "true", "false"):
            return {"valid": word in ("yes", "true")}
    return parse_object(content)
