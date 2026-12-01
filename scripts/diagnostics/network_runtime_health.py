#!/usr/bin/env python3
"""Read-only network snapshot. Run with venv/bin/python; exit 2 means degraded.

Each service probe has a wall-clock deadline. Credentials travel over stdin to
isolated children and never appear in the report or command line. No app import,
task submission, service restart, or configuration change is performed.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from datetime import datetime
from urllib.parse import urlparse
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[2]
SERVICES = {
    "postgres_pool": ("postgres", "DATABASE_URL"),
    "postgres_direct": ("postgres", "DIRECT_DATABASE_URL"),
    "redis_cache": ("redis", "REDIS_URL"),
    "redis_broker": ("redis", "CELERY_BROKER_URL"),
    "redis_result": ("redis", "CELERY_RESULT_BACKEND"),
}


def timestamp():
    return datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")


def load_values(path=None):
    from dotenv import dotenv_values

    return {**dotenv_values(path or ROOT / ".env"), **os.environ}


def run_command(command, timeout):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        return {"ok": result.returncode == 0, "stdout": result.stdout}
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout or ""
        if isinstance(output, bytes):
            output = output.decode(errors="replace")
        return {"ok": False, "stdout": output, "error_type": "TimeoutExpired"}
    except OSError as exc:
        return {"ok": False, "stdout": "", "error_type": type(exc).__name__}


def summarize_ping(output, *, expected_count, command_ok):
    rtts, kinds = [], set()
    for line in output.splitlines():
        match = re.search(r"\bvia (.+?) in ([\d.]+)(ms|s)\b", line)
        if not match:
            continue
        via, number, unit = match.groups()
        rtts.append(float(number) * (1000 if unit == "s" else 1))
        kinds.add("relay" if "derp" in via.lower() or "relay" in via.lower() else "direct")
    return {
        "ok": bool(command_ok and len(rtts) == expected_count),
        "kind": next(iter(kinds)) if len(kinds) == 1 else "mixed" if kinds else "unknown",
        "sent": expected_count,
        "received": len(rtts),
        "rtt_ms": rtts,
        "loss_percent": round(100 * max(0, expected_count - len(rtts)) / expected_count, 1),
    }


def probe_protocol(kind, url, timeout):
    started = time.monotonic()
    resource = None
    try:
        if kind == "postgres":
            import psycopg2

            resource = psycopg2.connect(
                url,
                connect_timeout=max(1, math.ceil(timeout)),
                application_name="network_runtime_health",
                options=f"-c statement_timeout={max(1, int(timeout * 1000))}",
            )
            resource.autocommit = True
            connected = time.monotonic()
            with resource.cursor() as cursor:
                cursor.execute("SELECT 1")
                ok = cursor.fetchone() == (1,)
            finished = time.monotonic()
            return {
                "ok": ok,
                "connect_ms": round((connected - started) * 1000, 1),
                "query_ms": round((finished - connected) * 1000, 1),
                "elapsed_ms": round((finished - started) * 1000, 1),
            }
        if kind != "redis":
            raise ValueError("unsupported protocol")
        import redis

        resource = redis.Redis.from_url(url, socket_connect_timeout=timeout, socket_timeout=timeout)
        ok = resource.ping() is True
        return {"ok": ok, "elapsed_ms": round((time.monotonic() - started) * 1000, 1)}
    except Exception as exc:
        return {"ok": False, "error_type": type(exc).__name__}
    finally:
        if resource is not None:
            resource.close()


def run_probe(kind, url, timeout):
    try:
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--probe"],
            input=json.dumps({"kind": kind, "url": url, "timeout": timeout}),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if result.returncode != 0:
            return {"ok": False, "error_type": "ProbeProcessError"}
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict) or not isinstance(payload.get("ok"), bool):
            return {"ok": False, "error_type": "InvalidProbeResponse"}
        return payload
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return {"ok": False, "error_type": type(exc).__name__}


def collect_report(values, *, timeout=3.0, slow_ms=500.0, command_runner=None, probe_runner=None):
    command_runner = command_runner or run_command
    probe_runner = probe_runner or run_probe
    report = {"checked_at": timestamp(), "slow_threshold_ms": slow_ms}
    status = command_runner(["tailscale", "status", "--json"], timeout)
    issues = []
    payload = {}
    try:
        if not status["ok"]:
            raise ValueError("status unavailable")
        payload = json.loads(status["stdout"])
        if payload.get("BackendState") != "Running":
            issues.append("backend_not_running")
        if not (payload.get("Self") or {}).get("Online"):
            issues.append("self_offline")
        if not (payload.get("TailscaleIPs") or (payload.get("Self") or {}).get("TailscaleIPs")):
            issues.append("missing_tailscale_ip")
        health = payload.get("Health") or []
        if health:
            issues.append("health_warnings")
        if any("coordination" in str(item).lower() or "network map" in str(item).lower() for item in health):
            issues.append("coordination_unreachable")
    except (ValueError, TypeError, AttributeError):
        issues.append("status_unavailable")
    report["coordination"] = {"ok": not issues, "issues": issues}

    target = None
    try:
        target = str(ipaddress.ip_address(urlparse(values.get("DIRECT_DATABASE_URL") or "").hostname))
    except (ValueError, TypeError):
        pass
    if target:
        route = command_runner(["route", "-n", "get", target], timeout)
        output = route.get("stdout", "")
        match = re.search(r"^\s*interface:\s*(\S+)", output, re.MULTILINE)
        interface = match.group(1) if match else None
        report["route"] = {
            "ok": bool(route["ok"] and interface and interface.startswith("utun") and "198.18." not in output),
            "interface": interface,
            "proxy_tun_detected": "198.18." in output,
        }
        count = 3
        ping = command_runner(
            ["tailscale", "ping", f"--c={count}", "--until-direct=false", "--timeout=2s", target],
            10,
        )
        report["path"] = summarize_ping(ping.get("stdout", ""), expected_count=count, command_ok=ping["ok"])
        report["path"]["slow"] = any(value > slow_ms for value in report["path"]["rtt_ms"])
        report["path"]["ok"] = report["path"]["ok"] and not report["path"]["slow"]
    else:
        report["route"] = {"ok": False, "error_type": "MissingTargetIP"}
        report["path"] = {"ok": False, "kind": "unknown", "error_type": "MissingTargetIP"}

    report["services"] = {}
    for label, (kind, key) in SERVICES.items():
        url = values.get(key)
        if not url:
            report["services"][label] = {"ok": False, "error_type": "MissingConfiguration"}
            continue
        result = probe_runner(kind, url, timeout)
        metrics = [result.get("connect_ms", 0), result.get("query_ms", 0)] if kind == "postgres" else [result.get("elapsed_ms", 0)]
        result["reachable"] = bool(result.get("ok"))
        result["slow"] = any(metric > slow_ms for metric in metrics)
        result["ok"] = bool(result.get("ok") and not result["slow"])
        report["services"][label] = result
    report["ok"] = all(section["ok"] for section in [
        report["coordination"], report["route"], report["path"], *report["services"].values(),
    ])
    return report


def positive_number(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("must be a positive finite number")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=positive_number, default=3.0, help="wall-clock seconds per service probe")
    parser.add_argument("--slow-ms", type=positive_number, default=500.0, help="warning threshold for RTT, DB connect/query, or cold Redis PING")
    parser.add_argument("--env", type=Path, help="dotenv file; defaults to project .env")
    parser.add_argument("--probe", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.probe:
            request = json.load(sys.stdin)
            report = probe_protocol(request["kind"], request["url"], request["timeout"])
            print(json.dumps(report))
            return 0
        report = collect_report(load_values(args.env), timeout=args.timeout, slow_ms=args.slow_ms)
    except Exception as exc:
        report = {"ok": False, "checked_at": timestamp(), "error_type": type(exc).__name__}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
