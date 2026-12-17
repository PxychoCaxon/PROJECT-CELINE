"""Atomic admission and reconciliation under the existing model meter lock."""

import os
from dataclasses import dataclass
from datetime import UTC, timedelta
from decimal import ROUND_CEILING, Decimal

from .inference import amount, positive


class ModelBudgetExceeded(RuntimeError):
    pass


FOREGROUND = frozenset({"interpretation", "wording", "validation", "visual_reply",
                        "vision", "audio", "shared_reading", "embedding"})
NANODOLLAR = Decimal("0.000000001")


def env_integer(key, default=None):
    value = os.getenv(key)
    if not value:
        return default
    try:
        return positive(int(value), key)
    except ValueError:
        raise ValueError("invalid " + key) from None


@dataclass(frozen=True)
class Budget:
    daily: Decimal
    monthly: Decimal
    daily_calls: int | None
    daily_input: int | None
    daily_output: int | None
    concurrency: int
    foreground_fraction: Decimal

    @classmethod
    def from_env(cls, paid):
        if not paid:
            return None
        keys = ("CELINE_INFERENCE_DAILY_USD", "CELINE_INFERENCE_MONTHLY_USD")
        day, month = (amount(os.getenv(key, ""), key) for key in keys)
        if not 0 < day <= month:
            raise ValueError("paid inference requires positive daily and monthly USD limits")
        concurrency = env_integer("CELINE_INFERENCE_CONCURRENCY", 3)
        if not 2 <= concurrency <= 8:
            raise ValueError("inference concurrency must be between 2 and 8")
        fraction = amount(os.getenv("CELINE_INFERENCE_FOREGROUND_FRACTION", "0.25"),
                          "CELINE_INFERENCE_FOREGROUND_FRACTION")
        if not 0 <= fraction < 1:
            raise ValueError("foreground fraction must be in [0, 1)")
        return cls(day, month, env_integer("CELINE_INFERENCE_DAILY_CALLS"),
                   env_integer("CELINE_INFERENCE_DAILY_INPUT_TOKENS"),
                   env_integer("CELINE_INFERENCE_DAILY_OUTPUT_TOKENS"),
                   concurrency, fraction)


def price(route, input_tokens, output_tokens, minutes):
    if not route.paid:
        return Decimal(0)
    return (
        (Decimal(input_tokens) * (route.input_rate or 0)
         + Decimal(output_tokens) * (route.output_rate or 0)) / 1_000_000
        + minutes * (route.audio_rate or 0)
    ).quantize(NANODOLLAR, rounding=ROUND_CEILING)


async def reserve(c, route, task, request, policy, at, timeout):
    foreground = task in FOREGROUND
    day = at.astimezone(UTC).date()
    cost = price(route, request.input, request.output, request.minutes)
    if policy:
        active = await c.fetchrow(
            """SELECT count(*) AS total, count(*) FILTER (WHERE NOT foreground) AS background
               FROM inference_attempt WHERE state='reserved' AND lease_until>now()"""
        )
        if active["total"] >= policy.concurrency or (
            not foreground and active["background"] >= policy.concurrency - 1
        ):
            raise ModelBudgetExceeded("inference concurrency")
    if route.paid:
        if policy is None:
            raise ModelBudgetExceeded("paid inference budget unavailable")
        totals = await c.fetchrow(
            """SELECT coalesce(sum(cost),0) AS month,
                 coalesce(sum(cost) FILTER (WHERE money_day=$1),0) AS day,
                 count(*) FILTER (WHERE money_day=$1) AS calls,
                 coalesce(sum(billable_input) FILTER (WHERE money_day=$1),0) AS input,
                 coalesce(sum(billable_output) FILTER (WHERE money_day=$1),0) AS output
               FROM (
                SELECT money_day,
                  coalesce(estimate_usd,reserved_usd) AS cost,
                  CASE WHEN state='settled' THEN coalesce(input_tokens,input_bound) ELSE input_bound END AS billable_input,
                  CASE WHEN state='settled' THEN coalesce(output_tokens,output_bound) ELSE output_bound END AS billable_output
                FROM inference_attempt WHERE provider<>'local' AND money_day >= $2 AND money_day <= $1
               ) paid""",
            day, day.replace(day=1),
        )
        factor = 1 if foreground else 1 - policy.foreground_fraction
        if totals["day"] + cost > policy.daily * factor or totals["month"] + cost > policy.monthly * factor:
            raise ModelBudgetExceeded("paid inference expenditure limit")
        for limit, demand in (
            (policy.daily_calls, totals["calls"] + 1),
            (policy.daily_input, totals["input"] + request.input),
            (policy.daily_output, totals["output"] + request.output),
        ):
            if limit is not None and demand > limit:
                raise ModelBudgetExceeded("paid inference daily request or token limit")
    return await c.fetchval(
        """INSERT INTO inference_attempt
           (dispatched_at,lease_until,money_day,task,provider,model,foreground,state,
            input_bound,output_bound,reserved_usd)
           VALUES($1,now()+$2,$3,$4,$5,$6,$7,'reserved',$8,$9,$10) RETURNING id""",
        at, timedelta(seconds=timeout + 15), day, task, route.provider,
        route.model or "(discovery)", foreground, request.input, request.output, cost,
    )


async def settle(c, attempt, route, request, usage, failed, elapsed):
    inp = usage.get("prompt_tokens")
    out = usage.get("completion_tokens")
    # Hosted usage can be omitted, especially on streams and embeddings. Keep
    # the reservation unless all relevant components are known.
    known = not route.paid or (
        (not failed and request.minutes > 0)
        or (request.minutes == 0 and inp is not None and (out is not None or request.output == 0))
    )
    cost = price(route, inp or 0, out or 0, request.minutes) if known else None
    await c.execute(
        """UPDATE inference_attempt SET state=$2, input_tokens=$3, output_tokens=$4,
           cached_tokens=$5,cache_write_tokens=$6,reasoning_tokens=$7,estimate_usd=$8,
           failures=$9,milliseconds=$10 WHERE id=$1 AND state='reserved'""",
        attempt, "settled" if known else "uncertain", inp, out, usage.get("cached"),
        usage.get("cache_write"), usage.get("reasoning"), cost, int(failed), elapsed,
    )
