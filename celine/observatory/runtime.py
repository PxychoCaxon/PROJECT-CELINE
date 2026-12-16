"""Process-local, payload-free spans. Only work that reaches a stage is published."""

import contextvars
import time
import uuid
from collections import deque
from contextlib import contextmanager
from datetime import UTC, datetime

instance = uuid.uuid4().hex
active = {}
history = deque(maxlen=80)
errors = deque(maxlen=100)
current = contextvars.ContextVar("observed_worker", default=None)
workers = {}
revision = 0
invalidation = 0
enabled = False
names = {
    797002: "heartbeat",
    797003: "inbox",
    797004: "outbox",
    797005: "experience",
    797013: "provider",
    797012: "cognition",
    797017: "retention",
    797014: "render",
    797016: "render",
}


def stamp():
    return datetime.now(UTC).isoformat()


def changed():
    global revision
    revision += 1


def invalidate(*_):
    global invalidation
    invalidation += 1
    changed()


def diagnostic(name, error=None):
    if (
        enabled
        and isinstance(name, str)
        and any(
            x in name.lower()
            for x in (
                "fail",
                "error",
                "warn",
                "unavailable",
                "invalid",
                "timeout",
                "uncertain",
                "reject",
                "stopped",
                "retry",
            )
        )
    ):
        run = current.get()
        errors.appendleft(
            dict(
                at=stamp(),
                name=name,
                error=error
                if isinstance(error, str) and error.isidentifier() and len(error) < 50
                else None,
                run=run["id"] if run else None,
            )
        )
        changed()


@contextmanager
def observe(key, interval):
    if not enabled:
        yield
        return
    run = dict(process=names.get(key, "worker"), worker=key, stages=[], id=None)
    token = current.set(run)
    result = "returned"
    try:
        yield
    except BaseException as exc:
        result = "cancelled" if type(exc).__name__ == "CancelledError" else "failed"
        stage(result)
        raise
    finally:
        current.reset(token)
        workers[key] = dict(
            name=run["process"],
            checked=stamp(),
            interval=interval,
            status="idle" if result == "returned" else result,
        )
        if run["id"]:
            active.pop(key, None)
            run.update(
                status=run.get("outcome", result) if result == "returned" else result,
                finished=stamp(),
                ms=round((time.monotonic() - run.pop("start")) * 1000, 2),
            )
            run["revision"] = revision + 1
            history.appendleft(run)
            changed()


def stage(name, *, waiting=False, job=None, outcome=None):
    run = current.get()
    if run is None or "finished" in run:
        return
    if not run["id"]:
        run.update(id=uuid.uuid4().hex[:16], started=stamp(), start=time.monotonic())
        active[run["worker"]] = run
    if job:
        run["job"] = str(job)
    if outcome:
        run["outcome"] = outcome
    run.update(status="waiting" if waiting else "running", stage=name)
    if len(run["stages"]) < 48:
        run["stages"].append(
            dict(
                name=name,
                at=stamp(),
                ms=round((time.monotonic() - run["start"]) * 1000, 2),
            )
        )
    else:
        run["truncated"] = True
    changed()


@contextmanager
def external(name):
    run = current.get()
    prior = run.get("stage") if run else None
    if prior:
        stage(name, waiting=True)
    try:
        yield
    except Exception:
        if prior:
            stage(name + " failed")
        raise
    finally:
        if prior:
            stage(prior)
