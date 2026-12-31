"""Every runner's HealthKit runs into their own records, and the owner's relayed to a public
running_page site (docs/spec.md 11.1, 11.2; COCH-23, COCH-25, COCH-45).

The phone posts its HealthKit runs here in the Health Auto Export (HAE) Workouts JSON v2 shape that
`run_page/health_auto_export_sync.py` in running_page reads. They are kept in PostgreSQL
(`coachw.workouts.store`) under the athlete who sent them: any signed-in account or valid invite
may store its own runs (COCH-45), and the dashboard shows them at once.

`RUNNING_PAGE_ALLOWED_ATHLETE_IDS` decides only what leaves this host: whose new runs start the
running_page workflow (`workflow_dispatch`), and whose runs the read-token export returns. Raw
routes of everyone else never reach GitHub. The running_page workflow pulls the allowed runs with
a read token and trims the start and end of each route (`IGNORE_START_END_RANGE`) before anything
reaches its public repository. Dashboards read only the trimmed summary line.

Nothing here logs coordinates, invite codes or tokens; only athlete_id and counts.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import time
import urllib.request
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from coachw.api.deps import Authenticator
from coachw.session import parse_athlete_id
from coachw.workouts.store import AccountGone, WorkoutStore, WrongInvite

logger = logging.getLogger("coachw.api.running_page")

DATE_FORMAT = "%Y-%m-%d %H:%M:%S %z"
# Names running_page counts as runs (RUN_TYPES in health_auto_export_sync.py)
RUN_NAMES = ("Running", "Outdoor Run", "Indoor Run", "跑步", "户外 跑步", "室内 跑步")
MAX_WORKOUTS_PER_REQUEST = 50
MAX_ROUTE_POINTS = 100_000

Finite = Annotated[float, Field(allow_inf_nan=False)]


class _Model(BaseModel):
    # Unknown fields are dropped: only what running_page reads is kept.
    model_config = ConfigDict(extra="ignore")


class Distance(_Model):
    qty: Finite = Field(gt=0.1)
    units: Literal["m", "km", "mi"]


class HeartRate(_Model):
    qty: Finite = Field(gt=0, lt=300)
    units: Literal["bpm", "count/min"]


class Elevation(_Model):
    qty: Finite = Field(ge=0)
    units: Literal["m", "ft"]


class RoutePoint(_Model):
    latitude: Finite = Field(ge=-90, le=90)
    longitude: Finite = Field(ge=-180, le=180)


class Workout(_Model):
    """One run in HAE Workouts JSON v2."""

    id: str = Field(min_length=1, max_length=128)
    name: Literal[RUN_NAMES]  # type: ignore[valid-type]
    start: str
    end: str
    duration: Finite = Field(gt=0)
    distance: Distance
    isIndoor: bool | None = None  # noqa: N815 - HAE field name
    avgHeartRate: HeartRate | None = None  # noqa: N815
    elevationUp: Elevation | None = None  # noqa: N815
    route: list[RoutePoint] | None = Field(default=None, max_length=MAX_ROUTE_POINTS)

    @field_validator("id")
    @classmethod
    def _id_is_trimmed(cls, value: str) -> str:
        if value != value.strip() or not value.isprintable():
            raise ValueError("id must be printable without surrounding spaces")
        return value

    @field_validator("start", "end")
    @classmethod
    def _hae_time(cls, value: str) -> str:
        datetime.strptime(value, DATE_FORMAT)  # raises ValueError: yyyy-MM-dd HH:mm:ss +0800
        return value

    @model_validator(mode="after")
    def _ends_after_start(self) -> Workout:
        if self.end_at < self.start_at:
            raise ValueError("end is before start")
        return self

    @property
    def start_at(self) -> datetime:
        return datetime.strptime(self.start, DATE_FORMAT)

    @property
    def end_at(self) -> datetime:
        return datetime.strptime(self.end, DATE_FORMAT)


class UploadRequest(_Model):
    # the installed apps; ignored when the request carries a Bearer token (COCH-39)
    invite_code: str = ""
    athlete_id: str = ""
    workouts: list[Workout] = Field(max_length=MAX_WORKOUTS_PER_REQUEST)
    # History imports send several batches and ask for a sync only with the last one.
    trigger_sync: bool = True


@dataclass(frozen=True, slots=True)
class RunningPageSettings:
    read_token: str = ""
    """Bearer token for `GET`; unset keeps the read side closed (404)."""
    allowed_athlete_ids: frozenset[str] = frozenset()
    """Whose runs are published: they start the workflow and are the only ones the export
    returns. Empty: nobody's. Everyone may still store their own runs."""
    github_token: str = ""
    github_repo: str = ""
    github_workflow: str = "run_data_sync.yml"
    github_ref: str = "master"
    dispatch_interval_s: float = 60.0
    """At most one workflow run per interval; later requests fold into one trailing run."""

    @property
    def dispatch_enabled(self) -> bool:
        return bool(self.github_token and self.github_repo)

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> RunningPageSettings:
        allowed = set()
        for raw in env.get("RUNNING_PAGE_ALLOWED_ATHLETE_IDS", "").split(","):
            if raw.strip():
                try:
                    allowed.add(parse_athlete_id(raw.strip()))
                except ValueError:
                    raise ValueError("RUNNING_PAGE_ALLOWED_ATHLETE_IDS: not a UUID") from None
        return cls(
            read_token=env.get("RUNNING_PAGE_READ_TOKEN", "").strip(),
            allowed_athlete_ids=frozenset(allowed),
            github_token=env.get("RUNNING_PAGE_GITHUB_TOKEN", "").strip(),
            github_repo=env.get("RUNNING_PAGE_GITHUB_REPO", "").strip(),
            github_workflow=env.get("RUNNING_PAGE_GITHUB_WORKFLOW", "").strip()
            or "run_data_sync.yml",
            github_ref=env.get("RUNNING_PAGE_GITHUB_REF", "").strip() or "master",
            dispatch_interval_s=float(env.get("RUNNING_PAGE_DISPATCH_INTERVAL_S", "60")),
        )


Dispatch = Callable[[], Awaitable[None]]


def github_dispatch(settings: RunningPageSettings) -> Dispatch:
    """`workflow_dispatch` on the running_page repository's sync workflow."""
    url = (
        f"https://api.github.com/repos/{settings.github_repo}"
        f"/actions/workflows/{settings.github_workflow}/dispatches"
    )
    body = json.dumps({"ref": settings.github_ref}).encode()

    def send() -> None:
        request = urllib.request.Request(url, data=body, method="POST")
        request.add_header("Authorization", f"Bearer {settings.github_token}")
        request.add_header("Accept", "application/vnd.github+json")
        request.add_header("X-GitHub-Api-Version", "2022-11-28")
        request.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310 - fixed https URL
            if response.status != 204:
                raise RuntimeError(f"GitHub answered {response.status}")

    async def dispatch() -> None:
        await asyncio.to_thread(send)

    return dispatch


class SyncTrigger:
    """Starts the running_page workflow after new runs arrive, at most once per interval.

    The first request goes out right away; requests inside the interval fold into one run at its
    end. A failed dispatch is logged and leaves the change pending, so the next upload retries;
    the upload itself has already succeeded.
    """

    def __init__(
        self,
        dispatch: Dispatch | None,
        interval_s: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._dispatch = dispatch
        self._interval_s = interval_s
        self._clock = clock
        self._last: float | None = None
        self._task: asyncio.Task[None] | None = None
        self.pending = False
        """Runs changed since the last successful dispatch."""

    def changed(self) -> None:
        self.pending = True

    def request(self) -> bool:
        """Schedule a dispatch if there is something new. True when one is on its way."""
        if self._dispatch is None or not self.pending:
            return False
        if self._task is not None and not self._task.done():
            return True
        delay = 0.0
        if self._last is not None:
            delay = max(0.0, self._interval_s - (self._clock() - self._last))
        self._task = asyncio.get_running_loop().create_task(self._run(delay))
        return True

    async def _run(self, delay: float) -> None:
        if delay:
            await asyncio.sleep(delay)
        assert self._dispatch is not None
        self.pending = False
        self._last = self._clock()
        try:
            await self._dispatch()
        except Exception as e:  # GitHub down, token revoked: keep the change for the next upload
            self.pending = True
            logger.warning("running_page workflow dispatch failed: %s", type(e).__name__)
        else:
            logger.info("running_page workflow dispatched")

    async def wait(self) -> None:
        """Tests: let a scheduled dispatch finish."""
        if self._task is not None:
            await self._task


def running_page_router(
    settings: RunningPageSettings,
    auth: Authenticator,
    store: WorkoutStore | None,
    dispatch: Dispatch | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[APIRouter, SyncTrigger | None]:
    router = APIRouter(prefix="/v1/running-page")
    if store is None:
        # No database (COACHW_DATABASE_URL unset): both routes answer 404 like any unknown path.
        return router, None
    if dispatch is None and settings.dispatch_enabled:
        dispatch = github_dispatch(settings)
    trigger = SyncTrigger(dispatch, settings.dispatch_interval_s, clock)

    # async on purpose (see app.py): the trigger state is only touched on the event loop; the
    # database work runs in a thread and is atomic per request.
    @router.post("/workouts")
    async def upload(request: Request, authorization: Annotated[str, Header()] = "") -> Any:
        # Validated by hand so a 422 never echoes the input (routes) back, and NaN in the body
        # is a 422 rather than a response that cannot be serialized.
        try:
            req = UploadRequest.model_validate_json(await request.body())
        except ValidationError as e:
            errors = e.errors(include_url=False, include_input=False, include_context=False)
            return JSONResponse({"detail": errors}, status_code=422)
        who = await auth.principal(authorization, req.invite_code, req.athlete_id)
        athlete_id = who.athlete_id
        # everyone stores their own runs; only the allowlist is published to running_page
        publishes = athlete_id in settings.allowed_athlete_ids

        workouts = [w.model_dump(mode="json", exclude_none=True) for w in req.workouts]
        try:
            # a signed-in account is written by its user id: a deleted one gets 401, never a new row
            counts = await asyncio.to_thread(
                store.merge, athlete_id, who.invite_name, workouts, user_id=who.user_id
            )
        except AccountGone:
            logger.info("running_page rejected: account deleted athlete_id=%s", athlete_id)
            raise HTTPException(401, "account not found", {"WWW-Authenticate": "Bearer"}) from None
        except WrongInvite:
            logger.info(
                "running_page rejected: athlete bound to another invite athlete_id=%s", athlete_id
            )
            raise HTTPException(403, "this athlete belongs to another invite") from None
        sync_requested = False
        if publishes:
            if counts["created"] or counts["updated"]:
                trigger.changed()
            sync_requested = req.trigger_sync and trigger.request()
        logger.info(
            "running_page upload athlete_id=%s created=%d updated=%d unchanged=%d"
            " published=%s sync=%s",
            athlete_id,
            counts["created"],
            counts["updated"],
            counts["unchanged"],
            publishes,
            sync_requested,
        )
        # `sync_requested` is what the shipped apps read; `sync_triggered` is the same flag
        return {**counts, "sync_requested": sync_requested, "sync_triggered": sync_requested}

    @router.get("/workouts")
    async def export(
        authorization: Annotated[str, Header()] = "",
        since: Annotated[datetime | None, Query()] = None,
    ) -> dict:
        if not settings.read_token:
            raise HTTPException(404, "Not Found")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(
            token.strip().encode(), settings.read_token.encode()
        ):
            raise HTTPException(401, "invalid token")
        if since is not None and since.tzinfo is None:
            raise HTTPException(422, "since needs a time zone offset")
        # only the running_page owners' runs, whoever else may have runs here
        workouts = await asyncio.to_thread(store.export, settings.allowed_athlete_ids, since)
        logger.info("running_page export count=%d", len(workouts))
        return {"data": {"workouts": workouts}}

    return router, trigger
