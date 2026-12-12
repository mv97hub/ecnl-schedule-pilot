"""OpenTelemetry setup for the API process and the four Render crons.

`configure` and `instrument_engine` return immediately when
`OTEL_EXPORTER_OTLP_ENDPOINT` is missing or blank. They do not import the SDK
on that path, so an unset endpoint cannot fall through to localhost:4318.

`python -m app.telemetry refresh_<job>.py` runs that script. With the endpoint
unset it is a forwarder: same exit code, no exporter. With the endpoint set it
configures telemetry, runs the script, and shuts the exporters down without
changing the script's exit code.
"""

from __future__ import annotations

import json
import os
import re
import runpy
import sys
import threading
import time
from urllib.parse import urlsplit, urlunsplit

_ENDPOINT = "OTEL_EXPORTER_OTLP_ENDPOINT"
_ENV_DEFAULTS = {
    "OTEL_TRACES_EXPORTER": "otlp",
    "OTEL_METRICS_EXPORTER": "otlp",
    "OTEL_LOGS_EXPORTER": "otlp",
    "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
    "OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE": "cumulative",
    "OTEL_EXPORTER_OTLP_TIMEOUT": "10000",
    "OTEL_BSP_EXPORT_TIMEOUT": "10000",
    "OTEL_BSP_SCHEDULE_DELAY": "5000",
    "OTEL_BLRP_EXPORT_TIMEOUT": "10000",
    "OTEL_BLRP_SCHEDULE_DELAY": "1000",
    "OTEL_METRICS_EXEMPLAR_FILTER": "always_off",
    "OTEL_PYTHON_FASTAPI_EXCLUDED_URLS": "/health$",
    "OTEL_PYTHON_EXCLUDED_URLS": "/health$",
    # Stable HTTP metrics carry http.route and server.address. Leaving the
    # database value off this opt-in keeps SQL parameter capture off.
    "OTEL_SEMCONV_STABILITY_OPT_IN": "http",
}
_CLIENT_HOSTS = {
    "api.athleteone.com",
    "api.geoapify.com",
    "appleid.apple.com",
    "www.googleapis.com",
    "oauth2.googleapis.com",
    "openidconnect.googleapis.com",
}
_ZIP_HOST = "api.zippopotam.us"
_CATALOG_MARKERS = (
    "information_schema",
    "pg_catalog",
    "pg_constraint",
    "pg_class",
    "pg_index",
    "pg_namespace",
)
_KNOWN_SESSION_STATES = (
    "active",
    "idle",
    "idle in transaction",
    "idle in transaction (aborted)",
)
_SESSION_STATES = _KNOWN_SESSION_STATES + ("other",)
_SERVER_METRIC_KEYS = {
    "http.request.method",
    "http.method",
    "http.route",
    "http.response.status_code",
    "http.status_code",
}
_CLIENT_METRIC_KEYS = {
    "server.address",
    "http.host",
    "http.response.status_code",
    "http.status_code",
}
_DB_METRIC_KEYS = {
    "db.system",
    "db.system.name",
    "db.operation",
    "db.operation.name",
}
_DB_GAUGES = (
    "db.numbackends",
    "db.xact_commit",
    "db.xact_rollback",
    "db.blks_hit",
    "db.blks_read",
    "db.deadlocks",
    "db.database_size",
    "db.slow_statements",
    "db.statements.available",
)
_CGROUP_MEMORY_USAGE = "/sys/fs/cgroup/memory.current"
_CGROUP_MEMORY_LIMIT = "/sys/fs/cgroup/memory.max"
_CGROUP_CPU_STAT = "/sys/fs/cgroup/cpu.stat"
_CGROUP_GAUGES = (
    "process.cgroup.memory.usage",
    "process.cgroup.memory.limit",
    "process.cgroup.cpu.usage",
)
_SENSITIVE_KEY_PARTS = (
    "authorization",
    "cookie",
    "apikey",
    "api_key",
    "password",
    "db.query.parameter",
)
_DROPPED_KEYS = {
    "db.statement.parameters",
    "enduser.id",
    "user.id",
    "user.email",
}
_LOG_SECRET_MARKERS = (
    "authorization",
    "bearer ",
    "cookie",
    "apikey",
    "geoapify_api_key",
)
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
_SQL_START = re.compile(r"^(SELECT|INSERT|UPDATE|DELETE|ALTER|WITH)\b", re.IGNORECASE)
_HEALTH = re.compile(r"/health\b", re.IGNORECASE)
_DB_URL = re.compile(r"postgres(?:ql)?(?:\+\w+)?://", re.IGNORECASE)
_URL_ONLY = re.compile(r"^https?://\S+$", re.IGNORECASE)
_URL_QUERY = re.compile(r"(https?://[^\s?]+)\?\S*", re.IGNORECASE)
_MS = 1_000_000

_local = threading.local()
_stats_lock = threading.Lock()
_state: dict = {
    "configured": False,
    "cron": False,
    "engines": [],
    "instrumented_engines": set(),
    "apps": [],
    "providers": [],
    "stdout": None,
    "stderr": None,
    "db_histogram": None,
    "cron_counter": None,
    "logger": None,
    "tracer_provider": None,
    "meter_provider": None,
    "httpx": False,
    "urllib": False,
    "sqlalchemy": False,
    "db_stats": None,
    "db_stats_at": 0.0,
}


def _endpoint() -> str:
    return os.environ.get(_ENDPOINT, "").strip()


def _fail(message: str) -> None:
    try:
        sys.__stderr__.write(message + "\n")
        sys.__stderr__.flush()
    except Exception:
        pass


def _kind_name(span) -> str:
    kind = getattr(span, "kind", None)
    return str(getattr(kind, "name", ""))


def _is_error(span) -> bool:
    status = getattr(span, "status", None)
    code = getattr(status, "status_code", None)
    return str(getattr(code, "name", "")) == "ERROR"


def _is_root(span) -> bool:
    parent = getattr(span, "parent", None)
    if parent is None:
        return True
    return not bool(getattr(parent, "is_valid", False))


def _duration_ns(span) -> int:
    start = getattr(span, "start_time", None) or 0
    end = getattr(span, "end_time", None) or 0
    if end < start:
        return 0
    return int(end - start)


def _attributes(span) -> dict:
    raw = getattr(span, "attributes", None) or {}
    return dict(raw)


def _statement(attributes: dict) -> str:
    for key in ("db.statement", "db.query.text"):
        value = attributes.get(key)
        if isinstance(value, str):
            return value
    return ""


def _is_catalog(statement: str) -> bool:
    lowered = statement.lower()
    return any(marker in lowered for marker in _CATALOG_MARKERS)


def _is_db(attributes: dict) -> bool:
    return any(
        key in attributes
        for key in ("db.system", "db.system.name", "db.statement", "db.query.text", "db.operation", "db.operation.name")
    )


def _client_host(attributes: dict) -> str:
    for key in ("server.address", "net.peer.name", "http.host"):
        value = attributes.get(key)
        if isinstance(value, str) and value:
            return value.split(":")[0].lower()
    for key in ("url.full", "http.url"):
        value = attributes.get(key)
        if isinstance(value, str) and "://" in value:
            host = urlsplit(value).hostname
            if host:
                return host.lower()
    return ""


def _sampled(span) -> bool:
    context = getattr(span, "context", None)
    flags = getattr(context, "trace_flags", None)
    if flags is None:
        return False
    sampled = getattr(flags, "sampled", None)
    if isinstance(sampled, bool):
        return sampled
    try:
        return bool(int(flags) & 0x1)
    except (TypeError, ValueError):
        return False


def keep_span(span, *, cron: bool) -> bool:
    """Whether an ended span is exported. Metrics are recorded separately."""

    attributes = _attributes(span)
    statement = _statement(attributes)
    duration = _duration_ns(span)
    catalog = _is_db(attributes) and _is_catalog(statement)
    if catalog and duration < 250 * _MS and not _is_error(span):
        return False
    if not cron:
        return True
    if _is_root(span) or _is_error(span):
        return True
    if _is_db(attributes):
        if catalog:
            return True
        return duration >= 25 * _MS
    if _kind_name(span) == "CLIENT":
        host = _client_host(attributes)
        if host in _CLIENT_HOSTS:
            return True
        if host == _ZIP_HOST or host.endswith(".zippopotam.us"):
            return duration >= 500 * _MS
        return False
    return False


def _sensitive_key(key: str) -> bool:
    lowered = key.lower()
    if lowered in _DROPPED_KEYS or lowered.startswith("db.query.parameter"):
        return True
    return any(part in lowered for part in _SENSITIVE_KEY_PARTS)


def _without_query(url: str) -> str:
    if "://" not in url:
        return url.split("?", 1)[0]
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _statement_leaks(value: str) -> bool:
    lowered = value.lower()
    if any(marker in lowered for marker in ("apikey", "api_key", "authorization", "geoapify_api_key", "bearer ")):
        return True
    if _DB_URL.search(value) or _EMAIL.search(value):
        return True
    return False


def _sensitive_text(value: str) -> bool:
    lowered = value.lower()
    markers = ("authorization", "bearer ", "cookie", "apikey", "api_key", "password", "geoapify_api_key")
    if any(marker in lowered for marker in markers):
        return True
    if _DB_URL.search(value) or _EMAIL.search(value):
        return True
    return False


def redact_attributes(attributes: dict, *, server: bool = False) -> dict:
    """Drop secrets and query strings before a span is exported."""

    cleaned: dict = {}
    for key, value in attributes.items():
        if not isinstance(key, str) or _sensitive_key(key) or key == "url.query":
            continue
        if isinstance(value, str):
            if key in {"url.full", "http.url"}:
                value = _without_query(value)
            elif server and key == "http.target" and "?" in value:
                value = value.split("?", 1)[0]
            if key in {"db.statement", "db.query.text"}:
                if _statement_leaks(value):
                    continue
            elif _sensitive_text(value):
                continue
        cleaned[key] = value
    return cleaned


def _json_container(text: str) -> bool:
    try:
        value = json.loads(text)
    except (ValueError, TypeError):
        return False
    return isinstance(value, (dict, list))


def prepare_log_line(line: str) -> str | None:
    """Return the log body to export, or None when the line is dropped.

    Dropped lines are still written to the original stdout or stderr.
    """

    if len(line.encode("utf-8")) > 2048:
        return None
    stripped = line.strip()
    if not stripped:
        return None
    lowered = stripped.lower()
    if _HEALTH.search(stripped) or _SQL_START.match(stripped):
        return None
    if "information_schema" in lowered or "pg_stat_activity.query" in lowered or "pg_stat_statements" in lowered:
        return None
    if stripped[0] in "{[" and _json_container(stripped):
        return None
    if any(marker in lowered for marker in _LOG_SECRET_MARKERS) or _DB_URL.search(stripped) or _EMAIL.search(stripped):
        return None
    if "?" in stripped:
        if _URL_ONLY.match(stripped):
            return None
        stripped = _URL_QUERY.sub(r"\1", stripped)
        if "?" in stripped:
            stripped = re.sub(r"\?\S*", "", stripped)
        stripped = stripped.strip()
        if not stripped:
            return None
    return stripped


class _Silence:
    def __enter__(self):
        _local.depth = getattr(_local, "depth", 0) + 1
        return self

    def __exit__(self, *_args):
        _local.depth = max(0, getattr(_local, "depth", 1) - 1)
        return False


def _bridge_silenced() -> bool:
    if getattr(_local, "depth", 0) > 0:
        return True
    try:
        from opentelemetry.context import _SUPPRESS_INSTRUMENTATION_KEY, get_value

        return bool(get_value(_SUPPRESS_INSTRUMENTATION_KEY))
    except Exception:
        return False


class _LineBridge:
    """Write each line through, then emit it when the filter allows."""

    def __init__(self, original, severity, severity_text: str) -> None:
        self._original = original
        self._severity = severity
        self._severity_text = severity_text
        self._buffer = ""
        self._lock = threading.Lock()

    def write(self, data):
        try:
            self._original.write(data)
        except Exception:
            pass
        if not isinstance(data, str):
            return 0
        if _bridge_silenced():
            return len(data)
        with self._lock:
            self._buffer += data
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                self._emit(line)
        return len(data)

    def flush(self) -> None:
        try:
            self._original.flush()
        except Exception:
            pass

    def drain(self) -> None:
        with self._lock:
            pending = self._buffer
            self._buffer = ""
        if pending.strip():
            self._emit(pending)

    def _emit(self, line: str) -> None:
        body = prepare_log_line(line)
        logger = _state.get("logger")
        if body is None or logger is None:
            return
        with _Silence():
            try:
                logger.emit(body=body, severity_number=self._severity, severity_text=self._severity_text)
            except Exception:
                pass

    def __getattr__(self, name):
        return getattr(self._original, name)


class _GuardedExporter:
    """Silence the stdout bridge while a batch is exported."""

    def __init__(self, inner) -> None:
        self._inner = inner

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def export(self, *args, **kwargs):
        with _Silence():
            return self._inner.export(*args, **kwargs)

    def shutdown(self, *args, **kwargs):
        with _Silence():
            return self._inner.shutdown(*args, **kwargs)

    def force_flush(self, *args, **kwargs):
        with _Silence():
            return self._inner.force_flush(*args, **kwargs)


class _RecordingSampler:
    """Keep the env sampler's export decision, but record every span.

    Recorded-but-unsampled spans feed the database duration histogram and are
    not exported. `parentbased_traceidratio` still exports 5 percent.
    """

    def __init__(self, inner) -> None:
        self._inner = inner

    def should_sample(self, parent_context, trace_id, name, kind=None, attributes=None, links=None, trace_state=None):
        from opentelemetry.sdk.trace.sampling import Decision, SamplingResult

        result = self._inner.should_sample(parent_context, trace_id, name, kind, attributes, links, trace_state)
        if result.decision is Decision.DROP:
            return SamplingResult(Decision.RECORD_ONLY, result.attributes, result.trace_state)
        return result

    def get_description(self) -> str:
        return f"Recording({self._inner.get_description()})"


class _FilteringSpanProcessor:
    def __init__(self, nxt, *, cron: bool) -> None:
        self._next = nxt
        self._cron = cron

    def on_start(self, span, parent_context=None) -> None:
        self._next.on_start(span, parent_context)

    def _on_ending(self, span) -> None:
        return None

    def on_end(self, span) -> None:
        try:
            _record_db_duration(span)
            if not _sampled(span) or not keep_span(span, cron=self._cron):
                return
            self._next.on_end(_export_span(span))
        except Exception:
            _fail("OpenTelemetry span export failed")

    def shutdown(self) -> None:
        self._next.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._next.force_flush(timeout_millis)


def _record_db_duration(span) -> None:
    histogram = _state.get("db_histogram")
    if histogram is None:
        return
    attributes = _attributes(span)
    if not _is_db(attributes):
        return
    duration = _duration_ns(span)
    if duration <= 0:
        return
    system = attributes.get("db.system") or attributes.get("db.system.name") or "postgresql"
    operation = attributes.get("db.operation") or attributes.get("db.operation.name") or "UNKNOWN"
    if not isinstance(system, str):
        system = "postgresql"
    if not isinstance(operation, str):
        operation = "UNKNOWN"
    histogram.record(duration / 1_000_000_000, {"db.system": system, "db.operation": operation})


def _export_span(span):
    from opentelemetry.sdk.trace import Event, ReadableSpan

    server = _kind_name(span) == "SERVER"
    attributes = redact_attributes(_attributes(span), server=server)
    events = []
    for event in getattr(span, "events", ()) or ():
        event_attributes = redact_attributes(dict(getattr(event, "attributes", None) or {}))
        events.append(Event(event.name, event_attributes, event.timestamp))
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=attributes,
        events=events,
        links=tuple(getattr(span, "links", ()) or ()),
        kind=span.kind,
        instrumentation_scope=getattr(span, "instrumentation_scope", None),
        status=_clean_status(span.status),
        start_time=span.start_time,
        end_time=span.end_time,
    )


def _clean_status(status):
    from opentelemetry.trace import Status

    if status is None:
        return status
    description = getattr(status, "description", None)
    if description and _sensitive_text(str(description)):
        return Status(status.status_code)
    return status


def _exporters():
    from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    return OTLPSpanExporter(), OTLPMetricExporter(), OTLPLogExporter()


def _views():
    from opentelemetry.sdk.metrics.view import DropAggregation, View

    views = [View(instrument_name="*", aggregation=DropAggregation())]
    for name in ("http.server.request.duration", "http.server.duration", "http.server.active_requests"):
        views.append(View(instrument_name=name, attribute_keys=_SERVER_METRIC_KEYS))
    for name in ("http.client.request.duration", "http.client.duration"):
        views.append(View(instrument_name=name, attribute_keys=_CLIENT_METRIC_KEYS))
    for name in ("db.client.operation.duration", "db.client.connection.count"):
        views.append(View(instrument_name=name, attribute_keys=_DB_METRIC_KEYS))
    for name in _DB_GAUGES:
        views.append(View(instrument_name=name, attribute_keys=set()))
    for name in _CGROUP_GAUGES:
        views.append(View(instrument_name=name, attribute_keys=set()))
    views.append(View(instrument_name="db.sessions", attribute_keys={"state"}))
    views.append(View(instrument_name="cron.runs", attribute_keys={"outcome"}))
    return views


def fold_session_state(state: str | None) -> str:
    if state in _KNOWN_SESSION_STATES:
        return state
    return "other"


def _empty_db_stats() -> dict:
    return {
        "numbackends": 0,
        "xact_commit": 0,
        "xact_rollback": 0,
        "blks_hit": 0,
        "blks_read": 0,
        "deadlocks": 0,
        "database_size": 0,
        "sessions": {state: 0 for state in _SESSION_STATES},
        "slow_statements": 0,
        "statements_available": 0,
    }


def _scrape_db() -> dict:
    stats = _empty_db_stats()
    try:
        from opentelemetry.instrumentation.utils import suppress_instrumentation
        from sqlalchemy import text

        from app.database import engine
    except Exception:
        return stats
    try:
        with suppress_instrumentation():
            with engine.connect() as connection:
                row = connection.execute(
                    text(
                        """
                        SELECT numbackends, xact_commit, xact_rollback, blks_hit, blks_read, deadlocks,
                               pg_database_size(datname) AS size_bytes
                        FROM pg_stat_database
                        WHERE datname = current_database()
                        """
                    )
                ).one()
                connection.rollback()
                stats["numbackends"] = int(row.numbackends or 0)
                stats["xact_commit"] = int(row.xact_commit or 0)
                stats["xact_rollback"] = int(row.xact_rollback or 0)
                stats["blks_hit"] = int(row.blks_hit or 0)
                stats["blks_read"] = int(row.blks_read or 0)
                stats["deadlocks"] = int(row.deadlocks or 0)
                stats["database_size"] = int(row.size_bytes or 0)
                activity = connection.execute(
                    text(
                        """
                        SELECT state, count(*) AS sessions
                        FROM pg_stat_activity
                        WHERE datname = current_database()
                        GROUP BY state
                        """
                    )
                )
                sessions = {state: 0 for state in _SESSION_STATES}
                for state, count in activity:
                    folded = fold_session_state(state)
                    sessions[folded] = sessions.get(folded, 0) + int(count or 0)
                connection.rollback()
                stats["sessions"] = sessions
                try:
                    slow = connection.execute(
                        text("SELECT count(*) FROM pg_stat_statements WHERE mean_exec_time > 100")
                    ).scalar()
                    connection.rollback()
                    stats["slow_statements"] = int(slow or 0)
                    stats["statements_available"] = 1
                except Exception:
                    connection.rollback()
                    stats["statements_available"] = 0
                    stats["slow_statements"] = 0
    except Exception:
        return stats
    return stats


def _db_stats() -> dict:
    now = time.monotonic()
    with _stats_lock:
        cached = _state.get("db_stats")
        if cached is not None and now - float(_state.get("db_stats_at") or 0) < 10:
            return cached
        stats = _scrape_db()
        _state["db_stats"] = stats
        _state["db_stats_at"] = now
        return stats


def _install_db_gauges(meter) -> None:
    from opentelemetry.metrics import Observation

    picks = {
        "db.numbackends": lambda stats: stats["numbackends"],
        "db.xact_commit": lambda stats: stats["xact_commit"],
        "db.xact_rollback": lambda stats: stats["xact_rollback"],
        "db.blks_hit": lambda stats: stats["blks_hit"],
        "db.blks_read": lambda stats: stats["blks_read"],
        "db.deadlocks": lambda stats: stats["deadlocks"],
        "db.database_size": lambda stats: stats["database_size"],
        "db.slow_statements": lambda stats: stats["slow_statements"],
        "db.statements.available": lambda stats: stats["statements_available"],
    }

    def _callback(name):
        pick = picks[name]

        def callback(_options):
            yield Observation(pick(_db_stats()))

        return callback

    for name in picks:
        meter.create_observable_gauge(name, callbacks=[_callback(name)])

    def sessions(_options):
        stats = _db_stats()["sessions"]
        for state in _SESSION_STATES:
            yield Observation(stats.get(state, 0), {"state": state})

    meter.create_observable_gauge("db.sessions", callbacks=[sessions])


def _read_cgroup(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeError):
        return None


def _cgroup_int(text: str) -> int | None:
    stripped = text.strip()
    if not stripped.isdecimal():
        return None
    return int(stripped)


def _cgroup_memory_usage() -> int | None:
    text = _read_cgroup(_CGROUP_MEMORY_USAGE)
    if text is None:
        return None
    return _cgroup_int(text)


def _cgroup_memory_limit() -> int | None:
    """Skip the limit when memory.max is missing or contains the word max."""

    text = _read_cgroup(_CGROUP_MEMORY_LIMIT)
    if text is None or "max" in text.split():
        return None
    return _cgroup_int(text)


def _cgroup_cpu_seconds() -> float | None:
    """Cumulative CPU seconds from cpu.stat usage_usec."""

    text = _read_cgroup(_CGROUP_CPU_STAT)
    if text is None:
        return None
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "usage_usec" and parts[1].isdecimal():
            return int(parts[1]) / 1_000_000
    return None


def _install_cgroup_gauges(meter) -> None:
    """Container memory and CPU for the API process. No route, URL, or team labels."""

    from opentelemetry.metrics import Observation

    def memory_usage(_options):
        value = _cgroup_memory_usage()
        if value is not None:
            yield Observation(value)

    def memory_limit(_options):
        value = _cgroup_memory_limit()
        if value is not None:
            yield Observation(value)

    def cpu_usage(_options):
        value = _cgroup_cpu_seconds()
        if value is not None:
            yield Observation(value)

    meter.create_observable_gauge(
        "process.cgroup.memory.usage",
        callbacks=[memory_usage],
        unit="By",
        description="cgroup memory.current",
    )
    meter.create_observable_gauge(
        "process.cgroup.memory.limit",
        callbacks=[memory_limit],
        unit="By",
        description="cgroup memory.max",
    )
    meter.create_observable_gauge(
        "process.cgroup.cpu.usage",
        callbacks=[cpu_usage],
        unit="s",
        description="Cumulative cgroup CPU time from cpu.stat usage_usec",
    )


def _apply_env_defaults() -> None:
    for key, value in _ENV_DEFAULTS.items():
        os.environ.setdefault(key, value)


def _install(*, cron: bool) -> None:
    _apply_env_defaults()
    from opentelemetry import trace
    from opentelemetry.logs import SeverityNumber, set_logger_provider
    from opentelemetry.metrics import set_meter_provider
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.trace.sampling import _get_from_env_or_default

    resource = Resource.create({})
    span_exporter, metric_exporter, log_exporter = _exporters()
    span_exporter = _GuardedExporter(span_exporter)
    metric_exporter = _GuardedExporter(metric_exporter)
    log_exporter = _GuardedExporter(log_exporter)

    tracer_provider = TracerProvider(resource=resource, sampler=_RecordingSampler(_get_from_env_or_default()))
    tracer_provider.add_span_processor(
        _FilteringSpanProcessor(BatchSpanProcessor(span_exporter), cron=cron)
    )
    trace.set_tracer_provider(tracer_provider)

    reader = PeriodicExportingMetricReader(metric_exporter, export_interval_millis=60000)
    meter_provider = MeterProvider(resource=resource, metric_readers=[reader], views=_views())
    set_meter_provider(meter_provider)
    meter = meter_provider.get_meter("app.telemetry")
    _state["db_histogram"] = meter.create_histogram(
        "db.client.operation.duration",
        unit="s",
        description="Database statement duration",
    )
    if cron:
        _state["cron_counter"] = meter.create_counter("cron.runs", unit="1", description="Completed cron runs")
    else:
        _install_db_gauges(meter)
        # The four crons are short-lived. Container gauges stay on the API process.
        _install_cgroup_gauges(meter)

    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(BatchLogRecordProcessor(log_exporter))
    set_logger_provider(logger_provider)
    _state["logger"] = logger_provider.get_logger("app.telemetry")
    _state["tracer_provider"] = tracer_provider
    _state["meter_provider"] = meter_provider
    _state["providers"] = [tracer_provider, meter_provider, logger_provider]

    if not isinstance(sys.stdout, _LineBridge):
        stdout = _LineBridge(sys.stdout, SeverityNumber.INFO, "INFO")
        _state["stdout"] = stdout
        sys.stdout = stdout
    if not isinstance(sys.stderr, _LineBridge):
        stderr = _LineBridge(sys.stderr, SeverityNumber.ERROR, "ERROR")
        _state["stderr"] = stderr
        sys.stderr = stderr

    _instrument_clients()


def _instrument_clients() -> None:
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.urllib import URLLibInstrumentor

    httpx_instrumentor = HTTPXClientInstrumentor()
    if not httpx_instrumentor.is_instrumented_by_opentelemetry:
        httpx_instrumentor.instrument(
            tracer_provider=_state.get("tracer_provider"),
            meter_provider=_state.get("meter_provider"),
        )
    _state["httpx"] = bool(httpx_instrumentor.is_instrumented_by_opentelemetry)
    urllib_instrumentor = URLLibInstrumentor()
    if not urllib_instrumentor.is_instrumented_by_opentelemetry:
        urllib_instrumentor.instrument(
            tracer_provider=_state.get("tracer_provider"),
            meter_provider=_state.get("meter_provider"),
        )
    _state["urllib"] = bool(urllib_instrumentor.is_instrumented_by_opentelemetry)


def _instrument_app(app) -> None:
    if any(existing is app for existing in _state["apps"]):
        return
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor().instrument_app(
        app,
        excluded_urls="/health$",
        tracer_provider=_state.get("tracer_provider"),
        meter_provider=_state.get("meter_provider"),
    )
    _state["apps"].append(app)


def _allow_sync_sqlalchemy_instrumentation() -> None:
    """Let the SQLAlchemy instrumentor load when greenlet is absent.

    The instrumentor always imports ``sqlalchemy.ext.asyncio``, and that import
    requires greenlet. This process uses the sync engine. A missing greenlet
    must not skip SQL spans.
    """

    import importlib
    import types

    try:
        importlib.import_module("sqlalchemy.ext.asyncio")
    except ImportError:
        module = types.ModuleType("sqlalchemy.ext.asyncio")

        def create_async_engine(*_args, **_kwargs):
            raise RuntimeError("async SQLAlchemy is not installed")

        module.create_async_engine = create_async_engine
        sys.modules["sqlalchemy.ext.asyncio"] = module


def _instrument_engines() -> None:
    pending = [engine for engine in _state["engines"] if id(engine) not in _state["instrumented_engines"]]
    if not pending:
        return
    _allow_sync_sqlalchemy_instrumentation()
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

    instrumentor = SQLAlchemyInstrumentor()
    if instrumentor.is_instrumented_by_opentelemetry:
        return
    kwargs = {
        "enable_commenter": False,
        "capture_parameters": False,
        "tracer_provider": _state.get("tracer_provider"),
        "meter_provider": _state.get("meter_provider"),
    }
    if len(pending) == 1:
        kwargs["engine"] = pending[0]
    else:
        kwargs["engines"] = pending
    instrumentor.instrument(**kwargs)
    _state["sqlalchemy"] = bool(instrumentor.is_instrumented_by_opentelemetry)
    if _state["sqlalchemy"]:
        for engine in pending:
            _state["instrumented_engines"].add(id(engine))


def configure(app=None, *, cron: bool = False) -> None:
    """Install exporters when the endpoint is set. A second call does not double-wrap."""

    if not _endpoint():
        return
    try:
        if not _state["configured"]:
            _install(cron=cron)
            _state["configured"] = True
            _state["cron"] = cron
        if app is not None:
            _instrument_app(app)
        _instrument_engines()
    except Exception:
        _fail("OpenTelemetry configure failed")


def instrument_engine(engine) -> None:
    """Instrument one SQLAlchemy engine. No-ops when the endpoint is unset."""

    if engine is None or not _endpoint():
        return
    try:
        if all(existing is not engine for existing in _state["engines"]):
            _state["engines"].append(engine)
        if _state["configured"]:
            _instrument_engines()
    except Exception:
        _fail("OpenTelemetry engine instrumentation failed")


def _restore_streams() -> None:
    stdout = _state.get("stdout")
    stderr = _state.get("stderr")
    if stdout is not None and sys.stdout is stdout:
        sys.stdout = stdout._original
    if stderr is not None and sys.stderr is stderr:
        sys.stderr = stderr._original
    _state["stdout"] = None
    _state["stderr"] = None


def _uninstrument() -> None:
    if _state.get("httpx"):
        try:
            from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

            HTTPXClientInstrumentor().uninstrument()
        except Exception:
            pass
        _state["httpx"] = False
    if _state.get("urllib"):
        try:
            from opentelemetry.instrumentation.urllib import URLLibInstrumentor

            URLLibInstrumentor().uninstrument()
        except Exception:
            pass
        _state["urllib"] = False
    if _state.get("sqlalchemy"):
        try:
            from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

            SQLAlchemyInstrumentor().uninstrument()
        except Exception:
            pass
        _state["sqlalchemy"] = False
    apps = list(_state["apps"])
    _state["apps"] = []
    if apps:
        try:
            from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

            for app in apps:
                FastAPIInstrumentor.uninstrument_app(app)
        except Exception:
            pass


def shutdown() -> None:
    """Flush exporters. Failures are logged and do not propagate."""

    for stream in (_state.get("stdout"), _state.get("stderr")):
        if stream is not None:
            try:
                stream.drain()
            except Exception:
                pass
    for provider in list(_state.get("providers") or []):
        try:
            provider.shutdown()
        except Exception:
            _fail("OpenTelemetry shutdown failed")
    _restore_streams()
    _uninstrument()
    _state["configured"] = False
    _state["cron"] = False
    _state["providers"] = []
    _state["db_histogram"] = None
    _state["cron_counter"] = None
    _state["logger"] = None
    _state["tracer_provider"] = None
    _state["meter_provider"] = None
    _state["instrumented_engines"].clear()
    _state["db_stats"] = None


def _record_cron(status: int) -> None:
    counter = _state.get("cron_counter")
    if counter is None:
        return
    try:
        counter.add(1, {"outcome": "success" if status == 0 else "failure"})
    except Exception:
        _fail("OpenTelemetry cron metric failed")


def _status_code(exc: SystemExit) -> int:
    code = exc.code
    if code is None or code == 0:
        return 0
    if isinstance(code, int):
        return code
    return 1


def _run_script(script: str, script_args: list[str]) -> None:
    sys.argv = [script, *script_args]
    runpy.run_path(script, run_name="__main__")


def _run_configured(script: str, script_args: list[str]) -> None:
    from opentelemetry import trace
    from opentelemetry.trace import Status, StatusCode

    status = 0
    exit_exc: SystemExit | None = None
    try:
        tracer = trace.get_tracer("app.telemetry")
        with tracer.start_as_current_span(os.path.basename(script)) as span:
            try:
                _run_script(script, script_args)
                span.set_attribute("outcome", "success")
            except SystemExit as exc:
                exit_exc = exc
                status = _status_code(exc)
                span.set_attribute("outcome", "success" if status == 0 else "failure")
                if status != 0:
                    span.set_status(Status(StatusCode.ERROR))
            except Exception as exc:
                status = 1
                span.set_attribute("outcome", "failure")
                span.set_attribute("exception.type", type(exc).__name__)
                span.set_status(Status(StatusCode.ERROR))
                raise
    finally:
        try:
            _record_cron(status)
        except Exception:
            _fail("OpenTelemetry cron metric failed")
        try:
            shutdown()
        except Exception:
            _fail("OpenTelemetry shutdown failed")
    if exit_exc is not None:
        raise exit_exc


def main(argv: list[str] | None = None) -> None:
    """Run a refresh script. Re-raises the script's SystemExit."""

    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0].startswith("-"):
        sys.__stderr__.write("usage: python -m app.telemetry refresh_<job>.py\n")
        raise SystemExit(2)
    script, script_args = args[0], args[1:]
    if not _endpoint():
        _run_script(script, script_args)
        return
    configure(cron=True)
    if not _state["configured"]:
        try:
            _run_script(script, script_args)
        finally:
            try:
                shutdown()
            except Exception:
                _fail("OpenTelemetry shutdown failed")
        return
    _run_configured(script, script_args)


if __name__ == "__main__":
    main()
