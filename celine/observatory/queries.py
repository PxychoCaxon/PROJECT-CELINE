from datetime import datetime, UTC
from decimal import Decimal
from aiohttp import web
from .catalog import CAT, LEDGER, SEARCH, FILTERS

LIMIT = 24


def check(value):
    if not value:
        raise web.HTTPBadRequest()


def key_sql(name):
    return "jsonb_build_array(" + ",".join(k + "::text" for k in CAT[name]["key"]) + ")"


def date(value):
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def bind(args, value):
    args.append(value)
    return "$" + str(len(args))


def interval(q, when, args):
    return [
        f"{when} {op} {bind(args, date(q[k]))}::timestamptz"
        for k, op in (("from", ">="), ("to", "<"))
        if q.get(k)
    ]


def search(q, fields, args):
    term = q.get("q", "")
    check(isinstance(term, str) and len(term) <= 128)
    if not term:
        return []
    return [
        f"strpos(lower(concat_ws(' ',{','.join(fields)})),lower({bind(args, term)}::text))>0"
    ]


def exact(name, key, args):
    keys = CAT[name]["key"]
    check(isinstance(key, list) and len(key) == len(keys))
    return [f"{k}::text={bind(args, str(v))}" for k, v in zip(keys, key)]


async def records(c, name, q):
    meta = CAT[name]
    fields, when = meta["fields"], meta["when"]
    args = []
    where = []
    if "key" in q:
        where += exact(name, q["key"], args)
    if q.get("view"):
        table, test = FILTERS[q["view"]]
        check(table == name)
        where.append("(" + test + ")")
    for k, v in q.get("match", {}).items():
        check(k in fields)
        where.append(f"{k}::text={bind(args, str(v))}")
    if name == "memory":
        if q.get("minimum"):
            where.append("importance>=" + bind(args, float(q["minimum"])))
        if q.get("concept"):
            where.append(bind(args, q["concept"]) + "=ANY(concepts)")
        if q.get("neighbor"):
            p = bind(args, int(q["neighbor"]))
            where.append(
                f"id IN (SELECT earlier FROM memory_link WHERE later={p} UNION SELECT later FROM memory_link WHERE earlier={p})"
            )
        if q.get("review"):
            where.append(
                dict(confirmed="confirmed IS NOT NULL", due="review_at<=now()")[
                    q["review"]
                ]
            )
    where += search(q, fields, args)
    if when:
        where += interval(q, when, args)
    time = f"coalesce({when}::timestamptz,'epoch')" if when else "'epoch'::timestamptz"
    if name in (
        "event",
        "activity",
        "memory",
        "inbound",
        "decision_trace",
        "experience",
        "media_item",
        "intention_transition",
        "research_question",
        "cognitive_event",
    ):
        time = when
    if name == "goal":
        time = "coalesce(last_progress_at,created_at)"
    key = key_sql(name)
    if q.get("cursor"):
        t, k = q["cursor"]
        where.append(
            f"({time},{key}) < ({bind(args, date(t))}::timestamptz,{bind(args, k)}::jsonb)"
        )
    conditions = " AND ".join(where) or "true"
    columns = [
        k
        for k in fields
        if q.get("key")
        or k
        not in (
            "specification",
            "checkpoint",
            "observation",
            "observations",
            "metadata",
            "draft",
            "detail",
            "payload",
            "facts",
            "decision_context",
        )
    ]
    sql = f"""SELECT {",".join(columns)}, {time} AS _sort,{key} AS _key
              FROM {name} WHERE {conditions} ORDER BY _sort DESC,_key DESC LIMIT {LIMIT + 1}"""
    rows = [dict(row) for row in await c.fetch(sql, *args)]
    cursor = (
        [rows[LIMIT - 1]["_sort"], rows[LIMIT - 1]["_key"]]
        if len(rows) > LIMIT
        else None
    )
    for row in rows:
        del row["_sort"]
    data = dict(rows=rows[:LIMIT], cursor=cursor)
    if q.get("key") and rows:
        data["links"] = await links(c, name, rows[0])
        if name == "interest":
            data["weights"] = [
                dict(r)
                for r in await c.fetch(
                    """
                SELECT id,at,detail->'previous_weight' AS previous,detail->'new_weight' AS weight
                FROM event WHERE kind='interest.updated' AND ref=$1 ORDER BY id DESC LIMIT 24""",
                    rows[0]["topic"],
                )
            ]
    return data


async def links(c, name, row):
    # Only declared foreign keys between projected records are traversable.
    edges = await c.fetch(
        """SELECT src.relname AS s, a.attname AS f, dst.relname AS d,b.attname AS g
        FROM pg_constraint k JOIN pg_class src ON src.oid=k.conrelid
        JOIN pg_class dst ON dst.oid=k.confrelid
        JOIN pg_attribute a ON a.attrelid=src.oid AND a.attnum=k.conkey[1]
        JOIN pg_attribute b ON b.attrelid=dst.oid AND b.attnum=k.confkey[1]
        WHERE k.contype='f' AND cardinality(k.conkey)=1
        AND (src.oid=$1::text::regclass OR dst.oid=$1::text::regclass)
        AND pg_table_is_visible(src.oid) AND pg_table_is_visible(dst.oid)""",
        name,
    )
    targets = []
    for s, f, d, g in edges:
        if (
            s not in CAT
            or d not in CAT
            or f not in CAT[s]["fields"]
            or g not in CAT[d]["fields"]
        ):
            continue
        if s == name and row.get(f) is not None:
            targets.append((d, g, row[f], "Parent event" if f == "cause" else f))
        if d == name and row.get(g) is not None:
            targets.append(
                (s, f, row[g], "Consequence" if f == "cause" else "via " + f)
            )
    if name == "event" and row.get("correlation"):
        targets.append(("event", "correlation", row["correlation"], "Correlation only"))
    if name == "visual_artifact" and row["current_revision"]:
        targets.append(
            ("visual_revision", "id", row["current_revision"], "Current revision")
        )
    if name == "visual_revision":
        targets.append(("visual_render_job", "revision_id", row["id"], "via revision"))
    if name == "visual_render_job":
        targets.append(("visual_revision", "id", row["revision_id"], "Revision"))
    if name == "event" and row["kind"].startswith("activity.") and row["ref"]:
        targets.append(("activity", "id", row["ref"], "Activity reference"))
    if name == "activity" and row["commitment"]:
        targets.append(("commitment", "id", row["commitment"], "Reservation"))
    if name == "world_belief_revision":
        targets.append(("world_observation", "id", row["observation"], "Observation"))
    for field, table in (
        ("memory_ids", "memory"),
        ("associated_memories", "memory"),
        ("evidence_refs", "event"),
    ):
        for k in (row.get(field) or [])[:8]:
            targets.append((table, "id", k, field))
    parts, args = [], []
    for table, field, value, label in targets[:48]:
        i = len(parts)
        parts.append(
            f"(SELECT {i} AS n,{key_sql(table)} AS k FROM {table} WHERE {field}::text={bind(args, str(value))} LIMIT 10)"
        )
    if not parts:
        return []
    found = await c.fetch(" UNION ALL ".join(parts), *args)
    result = []
    for i, (table, field, value, label) in enumerate(targets[:48]):
        keys = [k for n, k in found if n == i and (table != name or k != row["_key"])]
        if keys or not label.startswith("via "):
            result.append(dict(table=table, label=label, keys=keys))
    return result


async def ledger(c, q):
    parts, args = [], []
    for name, field in (SEARCH if q.get("global") else LEDGER).items():
        if q.get("table") and q["table"] != name:
            continue
        if q.get("page") and CAT[name]["page"] != q["page"]:
            continue
        when = {
            "goal": "coalesce(last_progress_at,created_at)",
            "outbox": "sent_at",
        }.get(name, CAT[name]["when"])
        conditions = [f"{when} IS NOT NULL"] + interval(q, when, args)
        conditions += search(q, CAT[name]["fields"], args)
        if q.get("minimum"):
            score = {
                "experience": "significance",
                "memory": "importance",
                "research_question": "salience",
            }.get(name)
            if not score:
                continue
            conditions.append(f"{score}>={bind(args, float(q['minimum']))}")
        key = key_sql(name)
        if q.get("cursor"):
            t, n, k = q["cursor"]
            conditions.append(
                f"({when},'{name}'::text,{key})<({bind(args, date(t))}::timestamptz,{bind(args, n)}::text,{bind(args, k)}::jsonb)"
            )
        if name == "event" and not q.get("global"):
            conditions.append("status='done' AND dedup IS NULL")
        parts.append(f"""(SELECT '{name}' AS source,{when} AS at,{key} AS _key,left({field}::text,220) AS title
                        FROM {name} WHERE {" AND ".join(conditions)} ORDER BY 2 DESC,3 DESC LIMIT {LIMIT + 1})""")
    if not parts:
        return dict(rows=[], cursor=None)
    sql = (
        " UNION ALL ".join(parts)
        + f" ORDER BY at DESC,source DESC,_key DESC LIMIT {LIMIT + 1}"
    )
    rows = [dict(r) for r in await c.fetch(sql, *args)]
    last = rows[LIMIT - 1] if len(rows) > LIMIT else None
    return dict(
        rows=rows[:LIMIT],
        cursor=[last["at"], last["source"], last["_key"]] if last else None,
    )


async def coverage(c, name):
    when = CAT[name]["when"]
    times = f"min({when}) AS earliest,max({when}) AS latest," if when else ""
    return dict(
        await c.fetchrow(
            f"SELECT count(*) AS records,{times}pg_total_relation_size('{name}') AS bytes FROM {name}"
        )
    )


async def snapshot(c, private):
    world = await c.fetchrow(
        "SELECT cursor_at,version,current_activity,paused_activity,paused_until,needs FROM world WHERE id=1"
    )
    activity = await c.fetchrow(
        "SELECT id,kind,starts,ends,reason,commitment FROM activity WHERE status='active'"
    )
    last = await c.fetchval("SELECT max(id) FROM event")
    base = dict(
        initialized=bool(world),
        cursor=world and world["cursor_at"],
        last=last,
        activity={k: activity[k] for k in ("kind", "starts", "ends")}
        if activity
        else None,
    )
    if private:
        base.update(
            world=dict(world) if world else None,
            activity=dict(activity) if activity else None,
            events=[
                dict(r)
                for r in await c.fetch("""SELECT id,kind,at,ref,cause,status,detail->>'activity' AS activity
                    FROM event ORDER BY id DESC LIMIT 12""")
            ],
        )
    return base


async def neighborhood(c, q):
    """Expand a bounded frontier of explicit associations in either direction."""
    root = int(q["id"])
    depth = int(q.get("depth", 1))
    check(1 <= depth <= 3)
    seen = {root}
    frontier = [root]
    edges = {}
    for level in range(depth):
        rows = await c.fetch(
            """SELECT earlier,later,relation,confidence,evidence FROM memory_link
            WHERE earlier=ANY($1::bigint[]) OR later=ANY($1::bigint[])
            ORDER BY confidence DESC,earlier,later,relation LIMIT 40""",
            frontier,
        )
        frontier = []
        for r in rows:
            if len(seen) >= 24:
                break
            for item in (r["earlier"], r["later"]):
                if item not in seen:
                    seen.add(item)
                    frontier.append(item)
            edges.setdefault(
                (r["earlier"], r["later"], r["relation"]), dict(r, depth=level + 1)
            )
        if not frontier:
            break
    nodes = await c.fetch(
        "SELECT id,topic,category FROM memory WHERE id=ANY($1::bigint[])", list(seen)
    )
    return dict(nodes=[dict(n) for n in nodes], edges=list(edges.values()))


async def operations(c, world, language=None):
    day = datetime.now(world.zone).date()
    used = {
        r["task"]: r["calls"]
        for r in await c.fetch("SELECT task,calls FROM daily_usage WHERE day=$1", day)
    }
    from ..language import BUDGETS

    budgets = [
        dict(group=k, used=sum(used.get(t, 0) for t in tasks), limit=world.cfg[k])
        for k, tasks in BUDGETS.items()
    ]
    queues = await c.fetch("""SELECT status AS queue,count(*) AS total,min(due) AS earliest FROM event
        WHERE status IN ('pending','leased','failed') GROUP BY status
        UNION ALL SELECT 'overdue leases',count(*),min(due) FROM event WHERE status='leased' AND due<now()
        UNION ALL SELECT 'inbound',count(*),min(due) FROM inbound WHERE state='pending'
        UNION ALL SELECT 'outbound',count(*),min(due) FROM outbox WHERE state='pending'
        UNION ALL SELECT 'cognition',count(*),min(due) FROM cognitive_event WHERE processed_at IS NULL
        UNION ALL SELECT 'deferred intentions',count(*),min(earliest_at) FROM intention WHERE status='DEFERRED'
        UNION ALL SELECT 'render',count(*),min(next_at) FROM visual_render_job WHERE state IN ('pending','retry','rendering')""")
    utc_day = datetime.now(UTC).date()
    totals = dict(await c.fetchrow(
        """SELECT count(*) FILTER (WHERE money_day=$1) AS calls_today,
          coalesce(sum(failures) FILTER (WHERE money_day=$1),0) AS failures_today,
          coalesce(sum(coalesce(input_tokens,0)::bigint+coalesce(output_tokens,0))
            FILTER (WHERE money_day=$1),0)::bigint AS tokens_today,
          coalesce(sum(coalesce(input_tokens,0)::bigint+coalesce(output_tokens,0)),0)::bigint AS tokens_month,
          coalesce(sum(estimate_usd) FILTER (WHERE money_day=$1),0) AS estimated_usd_today,
          coalesce(sum(estimate_usd),0) AS estimated_usd_month,
          coalesce(sum(coalesce(estimate_usd,reserved_usd)) FILTER (WHERE money_day=$1),0) AS held_usd_today,
          coalesce(sum(coalesce(estimate_usd,reserved_usd)),0) AS held_usd_month,
          count(*) FILTER (WHERE state<>'settled') AS unconfirmed_month
          FROM inference_attempt WHERE money_day BETWEEN $2 AND $1""",
        utc_day, utc_day.replace(day=1),
    ))
    policy = getattr(language, "policy", None)
    if policy:
        totals.update(
            remaining_usd_today=max(Decimal(0), policy.daily-totals["held_usd_today"]),
            remaining_usd_month=max(Decimal(0), policy.monthly-totals["held_usd_month"]),
        )
    return dict(day=day, budgets=budgets, queues=[dict(r) for r in queues],
                inference={key: str(value) if isinstance(value, Decimal) else value
                           for key, value in totals.items()},
                runtime=language.diagnostics() if hasattr(language, "diagnostics") else None)
