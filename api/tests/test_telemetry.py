"""Telemetry stays off without an endpoint, and export failures do not change responses."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from opentelemetry.sdk.metrics.export import MetricExporter
from opentelemetry.sdk.logs.export import LogRecordExporter, LogRecordExportResult

from app.telemetry import configure, instrument_engine, keep_span, main, prepare_log_line, redact_attributes, shutdown

API_ROOT = Path(__file__).resolve().parents[1]


class _Kind:
    def __init__(self, name: str) -> None:
        self.name = name


class _Code:
    def __init__(self, name: str) -> None:
        self.name = name


class _Status:
    def __init__(self, name: str) -> None:
        self.status_code = _Code(name)
        self.description = None


class _Span:
    def __init__(
        self,
        *,
        kind: str = "INTERNAL",
        attributes=None,
        parent=None,
        start: int = 0,
        end: int = 0,
        status: str = "UNSET",
    ):
        self.kind = _Kind(kind)
        self.attributes = attributes or {}
        self.parent = parent
        self.start_time = start
        self.end_time = end
        self.status = _Status(status)


class _RaisingSpan:
    def export(self, spans):
        raise RuntimeError("boom")

    def shutdown(self):
        raise RuntimeError("boom")

    def force_flush(self, timeout_millis: int = 30000):
        raise RuntimeError("boom")


class _RaisingMetric(MetricExporter):
    def export(self, metrics_data, timeout_millis: float = 10_000, **kwargs):
        raise RuntimeError("boom")

    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        raise RuntimeError("boom")

    def shutdown(self, timeout_millis: float = 30_000, **kwargs) -> None:
        raise RuntimeError("boom")


class _RecordingLog(LogRecordExporter):
    def __init__(self, bodies: list[str]) -> None:
        self._bodies = bodies

    def export(self, batch):
        for record in batch:
            log_record = getattr(record, "log_record", record)
            body = getattr(log_record, "body", None)
            if body is not None:
                self._bodies.append(str(body))
        return LogRecordExportResult.SUCCESS

    def shutdown(self, timeout_millis: float = 30_000, **kwargs) -> None:
        return None

    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        return True


def _raising_exporters():
    return _RaisingSpan(), _RaisingMetric(), _RecordingLog([])


class TelemetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env = dict(os.environ)
        self._stdout = sys.stdout
        self._stderr = sys.stderr
        os.environ.pop("OTEL_EXPORTER_OTLP_ENDPOINT", None)

    def tearDown(self) -> None:
        try:
            shutdown()
        finally:
            os.environ.clear()
            os.environ.update(self._env)
            sys.stdout = self._stdout
            sys.stderr = self._stderr

    def test_endpoint_unset_does_not_enable_telemetry(self) -> None:
        env = os.environ.copy()
        env.pop("OTEL_EXPORTER_OTLP_ENDPOINT", None)
        env["PYTHONPATH"] = str(API_ROOT)
        env.update(
            {
                "POSTGRES_USER": "local",
                "POSTGRES_PASSWORD": "local",
                "POSTGRES_HOST": "127.0.0.1",
                "POSTGRES_PORT": "5432",
                "POSTGRES_DB": "local",
            }
        )
        probe = textwrap.dedent(
            """
            import os, sys, urllib.request
            os.environ.pop("OTEL_EXPORTER_OTLP_ENDPOINT", None)
            stdout = sys.stdout
            urlopen = urllib.request.urlopen
            import app.main
            from app.telemetry import configure, instrument_engine
            configure()
            instrument_engine(object())
            assert sys.stdout is stdout
            assert urllib.request.urlopen is urlopen
            assert "opentelemetry.sdk.trace" not in sys.modules
            assert "opentelemetry.sdk.logs" not in sys.modules
            print("ok")
            """
        )
        result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=API_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ok", result.stdout)

        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / "refresh_scores.py"
            script.write_text(
                "import sys\nassert 'opentelemetry.sdk.trace' not in sys.modules\nsys.exit(0)\n",
                encoding="utf-8",
            )
            forwarded = subprocess.run(
                [sys.executable, "-m", "app.telemetry", script.name],
                cwd=directory,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(forwarded.returncode, 0, forwarded.stderr)
        self.assertNotIn("opentelemetry", forwarded.stderr.lower())

        provider_before = _tracer_provider()
        stdout = sys.stdout
        urlopen = urllib.request.urlopen
        configure()
        instrument_engine(object())
        self.assertIs(_tracer_provider(), provider_before)
        self.assertIs(sys.stdout, stdout)
        self.assertIs(urllib.request.urlopen, urlopen)

    def test_export_failure_keeps_response_and_exit_code(self) -> None:
        os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = "http://127.0.0.1:9"
        os.environ["OTEL_BSP_SCHEDULE_DELAY"] = "60000"
        os.environ["OTEL_BLRP_SCHEDULE_DELAY"] = "60000"
        os.environ["OTEL_BSP_EXPORT_TIMEOUT"] = "1000"
        os.environ["OTEL_BLRP_EXPORT_TIMEOUT"] = "1000"
        with patch("app.telemetry._exporters", _raising_exporters):
            app = FastAPI()

            @app.get("/ping")
            def ping() -> dict[str, bool]:
                return {"ok": True}

            configure(app, cron=True)
            engine = create_engine("sqlite://")
            instrument_engine(engine)
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            response = TestClient(app).get("/ping")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"ok": True})

            with tempfile.TemporaryDirectory() as directory:
                script = Path(directory) / "refresh_scores.py"
                script.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
                with self.assertRaises(SystemExit) as caught:
                    main([str(script)])
                self.assertEqual(caught.exception.code, 0)
                script.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
                with self.assertRaises(SystemExit) as failed:
                    main([str(script)])
                self.assertEqual(failed.exception.code, 1)

    def test_log_bridge_filters_lines(self) -> None:
        os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = "http://127.0.0.1:9"
        os.environ["OTEL_BSP_SCHEDULE_DELAY"] = "60000"
        os.environ["OTEL_BLRP_SCHEDULE_DELAY"] = "60000"
        bodies: list[str] = []
        stdout = io.StringIO()
        stderr = io.StringIO()
        sys.stdout = stdout
        sys.stderr = stderr

        def exporters():
            return _RaisingSpan(), _RaisingMetric(), _RecordingLog(bodies)

        with patch("app.telemetry._exporters", exporters):
            configure(cron=True)
            print("Score refresh success 2026-12-05T10:13:00Z", flush=True)
            print("There is no coach id, phone, or email.", flush=True)
            print("GET /health", flush=True)
            print("SELECT secret FROM team", flush=True)
            print("Authorization: Basic secret", flush=True)
            print("apiKey=secret", flush=True)
            print("coach@club.com", flush=True)
            shutdown()

        exported = "\n".join(bodies)
        self.assertIn("Score refresh success 2026-12-05T10:13:00Z", exported)
        self.assertIn("There is no coach id, phone, or email.", exported)
        self.assertNotIn("GET /health", exported)
        self.assertNotIn("SELECT ", exported)
        self.assertNotIn("Authorization", exported)
        self.assertNotIn("apiKey=", exported)
        self.assertNotIn("coach@club.com", exported)
        written = stdout.getvalue()
        self.assertIn("Score refresh success 2026-12-05T10:13:00Z", written)
        self.assertIn("GET /health", written)
        self.assertIn("apiKey=secret", written)

    def test_span_redaction_and_cron_filter(self) -> None:
        redacted = redact_attributes(
            {
                "url.full": "https://api.geoapify.com/v1/geocode/search?apiKey=secret&text=1+Main",
                "http.url": "https://api.athleteone.com/v1/events?token=abc",
                "apiKey": "secret",
                "db.statement.parameters": "{'id': 1}",
                "db.query.parameter.id": "1",
                "db.statement": "SELECT id FROM team WHERE id = :id",
                "http.target": "/teams?x=1",
                "http.route": "/teams/{team_id}",
                "url.query": "x=1",
            },
            server=True,
        )
        self.assertEqual(redacted["url.full"], "https://api.geoapify.com/v1/geocode/search")
        self.assertEqual(redacted["http.url"], "https://api.athleteone.com/v1/events")
        self.assertNotIn("apiKey", redacted)
        self.assertNotIn("db.statement.parameters", redacted)
        self.assertNotIn("db.query.parameter.id", redacted)
        self.assertNotIn("url.query", redacted)
        self.assertEqual(redacted["http.target"], "/teams")
        self.assertEqual(redacted["http.route"], "/teams/{team_id}")
        self.assertEqual(redacted["db.statement"], "SELECT id FROM team WHERE id = :id")

        leaked = redact_attributes({"db.statement": "SELECT 'coach@club.com'"})
        self.assertNotIn("db.statement", leaked)

        parent = type("Parent", (), {"is_valid": True})()
        fast_sql = _Span(
            kind="CLIENT",
            parent=parent,
            attributes={"db.system": "postgresql", "db.statement": "SELECT 1"},
            start=0,
            end=1_000_000,
        )
        self.assertFalse(keep_span(fast_sql, cron=True))
        self.assertTrue(keep_span(fast_sql, cron=False))

        catalog = _Span(
            kind="CLIENT",
            parent=parent,
            attributes={"db.statement": "SELECT 1 FROM information_schema.columns"},
            start=0,
            end=10_000_000,
        )
        self.assertFalse(keep_span(catalog, cron=False))
        self.assertFalse(keep_span(catalog, cron=True))

        athlete = _Span(
            kind="CLIENT",
            parent=parent,
            attributes={"server.address": "api.athleteone.com"},
            start=0,
            end=1_000_000,
        )
        self.assertTrue(keep_span(athlete, cron=True))
        geoapify = _Span(
            kind="CLIENT",
            parent=parent,
            attributes={"url.full": "https://api.geoapify.com/v1/geocode/search?apiKey=secret"},
            start=0,
            end=1_000_000,
        )
        self.assertTrue(keep_span(geoapify, cron=True))
        zip_fast = _Span(
            kind="CLIENT",
            parent=parent,
            attributes={"server.address": "api.zippopotam.us"},
            start=0,
            end=1_000_000,
        )
        self.assertFalse(keep_span(zip_fast, cron=True))
        self.assertFalse(keep_span(_Span(kind="INTERNAL", parent=parent), cron=True))
        self.assertTrue(keep_span(_Span(kind="INTERNAL", parent=None), cron=True))

        self.assertEqual(
            prepare_log_line("Score refresh success 2026-12-05T10:13:00Z"),
            "Score refresh success 2026-12-05T10:13:00Z",
        )
        self.assertIsNone(prepare_log_line("GET /health"))
        self.assertIsNone(prepare_log_line("SELECT 1"))
        self.assertIsNone(prepare_log_line("Authorization: Basic secret"))
        self.assertIsNone(prepare_log_line("apiKey=secret"))
        self.assertIsNone(prepare_log_line("coach@club.com"))
        self.assertEqual(
            prepare_log_line("Fetched https://example.com/path?x=1 today"),
            "Fetched https://example.com/path today",
        )
        self.assertIsNone(prepare_log_line("https://api.geoapify.com/v1/geocode/search?text=1+Main"))
        self.assertIsNone(prepare_log_line('{"status":"ok"}'))
        self.assertEqual(prepare_log_line("{not json"), "{not json")

    def test_metric_view_keeps_cgroup_gauges(self) -> None:
        from opentelemetry.metrics import Observation
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import InMemoryMetricReader

        from app.telemetry import _CGROUP_GAUGES, _views

        reader = InMemoryMetricReader()
        provider = MeterProvider(metric_readers=[reader], views=_views(), shutdown_on_exit=False)
        meter = provider.get_meter("app.telemetry")
        labels = {
            "http.route": "/teams/{team_id}",
            "url.full": "https://example.test/teams?x=1",
            "team.id": "4",
        }

        def observe(value: float):
            def callback(_options):
                yield Observation(value, labels)

            return callback

        meter.create_observable_gauge("process.cgroup.memory.usage", unit="By", callbacks=[observe(4096)])
        meter.create_observable_gauge("process.cgroup.memory.limit", unit="By", callbacks=[observe(8192)])
        meter.create_observable_gauge("process.cgroup.cpu.usage", unit="s", callbacks=[observe(2.5)])
        meter.create_observable_gauge("system.memory.usage", unit="By", callbacks=[observe(1)])
        meter.create_observable_gauge("system.cpu.time", unit="s", callbacks=[observe(1)])

        def server(_options):
            yield Observation(1, labels)

        meter.create_observable_gauge("http.server.request.duration", unit="s", callbacks=[server])
        try:
            metrics = _metrics_by_name(reader.get_metrics_data())
        finally:
            provider.shutdown()

        for name in _CGROUP_GAUGES:
            self.assertIn(name, metrics)
            points = list(metrics[name].data.data_points)
            self.assertEqual(len(points), 1)
            self.assertEqual(dict(points[0].attributes or {}), {})
        self.assertEqual(metrics["process.cgroup.memory.usage"].unit, "By")
        self.assertEqual(metrics["process.cgroup.memory.limit"].unit, "By")
        self.assertEqual(metrics["process.cgroup.cpu.usage"].unit, "s")
        self.assertEqual(list(metrics["process.cgroup.memory.usage"].data.data_points)[0].value, 4096)
        self.assertEqual(list(metrics["process.cgroup.memory.limit"].data.data_points)[0].value, 8192)
        self.assertEqual(list(metrics["process.cgroup.cpu.usage"].data.data_points)[0].value, 2.5)
        self.assertNotIn("system.memory.usage", metrics)
        self.assertNotIn("system.cpu.time", metrics)
        server_points = list(metrics["http.server.request.duration"].data.data_points)
        self.assertEqual(dict(server_points[0].attributes), {"http.route": "/teams/{team_id}"})

    def test_missing_cgroup_file_does_not_crash(self) -> None:
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import InMemoryMetricReader

        from app.telemetry import _CGROUP_GAUGES, _cgroup_cpu_seconds, _cgroup_memory_limit, _cgroup_memory_usage, _install_cgroup_gauges, _views

        missing = "/tmp/ecnl-no-such-cgroup"
        reader = InMemoryMetricReader()
        provider = MeterProvider(metric_readers=[reader], views=_views(), shutdown_on_exit=False)
        meter = provider.get_meter("app.telemetry")
        _install_cgroup_gauges(meter)
        try:
            with patch("app.telemetry._CGROUP_MEMORY_USAGE", f"{missing}/memory.current"), patch(
                "app.telemetry._CGROUP_MEMORY_LIMIT", f"{missing}/memory.max"
            ), patch("app.telemetry._CGROUP_CPU_STAT", f"{missing}/cpu.stat"):
                self.assertIsNone(_cgroup_memory_usage())
                self.assertIsNone(_cgroup_memory_limit())
                self.assertIsNone(_cgroup_cpu_seconds())
                metrics = _metrics_by_name(reader.get_metrics_data())
        finally:
            provider.shutdown()
        for name in _CGROUP_GAUGES:
            self.assertNotIn(name, metrics)

    def test_memory_max_word_does_not_emit_limit(self) -> None:
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import InMemoryMetricReader

        from app.telemetry import _cgroup_cpu_seconds, _cgroup_memory_limit, _cgroup_memory_usage, _install_cgroup_gauges, _views

        reader = InMemoryMetricReader()
        provider = MeterProvider(metric_readers=[reader], views=_views(), shutdown_on_exit=False)
        meter = provider.get_meter("app.telemetry")
        _install_cgroup_gauges(meter)
        try:
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                usage = root / "memory.current"
                limit = root / "memory.max"
                cpu = root / "cpu.stat"
                usage.write_text("4096\n", encoding="utf-8")
                limit.write_text("max", encoding="utf-8")
                cpu.write_text("usage_usec 2500000\nuser_usec 1\nsystem_usec 1\n", encoding="utf-8")
                with patch("app.telemetry._CGROUP_MEMORY_USAGE", str(usage)), patch(
                    "app.telemetry._CGROUP_MEMORY_LIMIT", str(limit)
                ), patch("app.telemetry._CGROUP_CPU_STAT", str(cpu)):
                    self.assertEqual(_cgroup_memory_usage(), 4096)
                    self.assertIsNone(_cgroup_memory_limit())
                    self.assertEqual(_cgroup_cpu_seconds(), 2.5)
                    metrics = _metrics_by_name(reader.get_metrics_data())
                limit.write_text("8192\n", encoding="utf-8")
                with patch("app.telemetry._CGROUP_MEMORY_USAGE", str(usage)), patch(
                    "app.telemetry._CGROUP_MEMORY_LIMIT", str(limit)
                ), patch("app.telemetry._CGROUP_CPU_STAT", str(cpu)):
                    numbered = _metrics_by_name(reader.get_metrics_data())
        finally:
            provider.shutdown()

        self.assertIn("process.cgroup.memory.usage", metrics)
        self.assertNotIn("process.cgroup.memory.limit", metrics)
        self.assertIn("process.cgroup.cpu.usage", metrics)
        self.assertEqual(list(metrics["process.cgroup.memory.usage"].data.data_points)[0].value, 4096)
        self.assertEqual(list(metrics["process.cgroup.cpu.usage"].data.data_points)[0].value, 2.5)
        self.assertEqual(dict(list(metrics["process.cgroup.memory.usage"].data.data_points)[0].attributes or {}), {})
        self.assertEqual(dict(list(metrics["process.cgroup.cpu.usage"].data.data_points)[0].attributes or {}), {})
        self.assertEqual(list(numbered["process.cgroup.memory.limit"].data.data_points)[0].value, 8192)

    def test_cron_does_not_install_cgroup_gauges(self) -> None:
        os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = "http://127.0.0.1:9"
        os.environ["OTEL_BSP_SCHEDULE_DELAY"] = "60000"
        os.environ["OTEL_BLRP_SCHEDULE_DELAY"] = "60000"
        with patch("app.telemetry._exporters", _raising_exporters), patch("app.telemetry._install_cgroup_gauges") as install:
            configure(cron=True)
            install.assert_not_called()
        shutdown()
        with patch("app.telemetry._exporters", _raising_exporters), patch("app.telemetry._install_cgroup_gauges") as install:
            configure(cron=False)
            install.assert_called_once()


def _metrics_by_name(data):
    found = {}
    if data is None:
        return found
    for resource_metrics in data.resource_metrics:
        for scope_metrics in resource_metrics.scope_metrics:
            for metric in scope_metrics.metrics:
                found[metric.name] = metric
    return found


def _tracer_provider():
    from opentelemetry import trace

    return trace.get_tracer_provider()


if __name__ == "__main__":
    unittest.main()
