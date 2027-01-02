#!/usr/bin/env python3
"""Headless Chromium Playwright E2E smoke verifier for Stock Dashboard."""

from __future__ import annotations

import argparse
import functools
import hashlib
import http.server
import json
import shutil
import socketserver
import sys
import threading
from pathlib import Path
from typing import ClassVar
from urllib.parse import urlparse


class QuietStaticHandler(http.server.SimpleHTTPRequestHandler):
    extensions_map: ClassVar[dict[str, str]] = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "application/javascript",
        ".mjs": "application/javascript",
    }

    def log_message(self, fmt: str, *args) -> None:
        return


class ReusableTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def start_server(serve_dir: Path) -> tuple[ReusableTCPServer, int]:
    handler = functools.partial(QuietStaticHandler, directory=str(serve_dir))
    server = ReusableTCPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def is_external_font_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in ("fonts.googleapis.com", "fonts.gstatic.com")


EXTERNAL_MARKET_HOSTS = {
    "api.allorigins.win",
    "corsproxy.org",
    "cors.eu.org",
    "thingproxy.freeboard.io",
    "api.codetabs.com",
    "mis.twse.com.tw",
    "query1.finance.yahoo.com",
    "api.finmindtrade.com",
}


def build_ephemeral_split_json(serve_dir: Path) -> dict[str, str]:
    """Derive missing gitignored split JSON payloads in memory matching fetch-data.mjs."""
    derived: dict[str, str] = {}
    data_path = serve_dir / "data.json"
    if data_path.is_file() and (
        not (serve_dir / "live.json").is_file() or not (serve_dir / "history.json").is_file()
    ):
        raw_data = json.loads(data_path.read_text(encoding="utf-8"))
        quotes = raw_data.get("quotes") or {}
        history_quotes: dict[str, dict] = {}
        live_quotes: dict[str, dict] = {}
        for k, q in quotes.items():
            if not isinstance(q, dict):
                continue
            rest = dict(q)
            h_entry: dict[str, object] = {}
            if "daily" in rest:
                h_entry["daily"] = rest.pop("daily")
            if "history" in rest:
                h_entry["history"] = rest.pop("history")
            if h_entry:
                history_quotes[k] = h_entry
            if isinstance(rest.get("intraday"), list) and len(rest["intraday"]) > 180:
                rest["intraday"] = rest["intraday"][-180:]
            live_quotes[k] = rest

        history_hash = hashlib.sha1(json.dumps(history_quotes).encode("utf-8")).hexdigest()[:12]
        version = raw_data.get("version", 3)
        generated_at = raw_data.get("generatedAt")
        if not (serve_dir / "history.json").is_file():
            derived["/history.json"] = json.dumps(
                {
                    "version": version,
                    "generatedAt": generated_at,
                    "historyHash": history_hash,
                    "quotes": history_quotes,
                },
                ensure_ascii=False,
            )
        if not (serve_dir / "live.json").is_file():
            derived["/live.json"] = json.dumps(
                {
                    "version": version,
                    "generatedAt": generated_at,
                    "historyHash": history_hash,
                    "quotes": live_quotes,
                },
                ensure_ascii=False,
            )

    gooaye_path = serve_dir / "gooaye-data.json"
    if gooaye_path.is_file() and (
        not (serve_dir / "gooaye-meta.json").is_file() or not (serve_dir / "gooaye-episodes.json").is_file()
    ):
        raw_g = json.loads(gooaye_path.read_text(encoding="utf-8"))
        episodes = raw_g.pop("episodes", [])
        if not (serve_dir / "gooaye-meta.json").is_file():
            derived["/gooaye-meta.json"] = json.dumps(raw_g, ensure_ascii=False)
        if not (serve_dir / "gooaye-episodes.json").is_file():
            derived["/gooaye-episodes.json"] = json.dumps(
                episodes if isinstance(episodes, list) else [],
                ensure_ascii=False,
            )
    return derived


def setup_routes(page, base_url: str, derived: dict[str, str]) -> None:
    def handle_route(route):
        url = route.request.url
        parsed = urlparse(url)
        if url.startswith(base_url) and parsed.path in derived:
            return route.fulfill(
                status=200,
                content_type="application/json; charset=utf-8",
                body=derived[parsed.path],
            )
        host = (parsed.hostname or "").lower()
        if host in EXTERNAL_MARKET_HOSTS:
            return route.fulfill(status=200, content_type="application/json", body="{}")
        return route.continue_()

    for path_key in derived:
        page.route(f"{base_url.rstrip('/')}{path_key}*", handle_route)
    for host in EXTERNAL_MARKET_HOSTS:
        page.route(f"https://{host}/**", handle_route)


def run_smoke(serve_dir: Path, out_dir: Path) -> dict:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    expected_shots = ["desktop-market.png", "desktop-gooaye.png", "desktop-backtest.png", "mobile-market.png"]
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in [*expected_shots, "report.json"]:
        (out_dir / stale).unlink(missing_ok=True)

    derived = build_ephemeral_split_json(serve_dir)
    server, port = start_server(serve_dir)
    base_url = f"http://127.0.0.1:{port}/"

    console_errors: list[str] = []
    page_errors: list[str] = []
    local_http_errors: list[str] = []
    external_warnings: list[str] = []
    assertions: dict[str, object] = {"derivedSplitFiles": sorted(derived.keys())}
    fatal_error: str | None = None

    def attach_listeners(page, tag: str) -> None:
        def on_console(msg):
            if msg.type == "error":
                loc_url = (msg.location or {}).get("url", "")
                if loc_url and is_external_font_url(loc_url):
                    external_warnings.append(f"[{tag}] {msg.text} ({loc_url})")
                else:
                    console_errors.append(f"[{tag}] {msg.text} ({loc_url})")

        def on_pageerror(err):
            page_errors.append(f"[{tag}] {err}")

        def on_response(resp):
            if resp.status >= 400:
                if resp.url.startswith(base_url):
                    local_http_errors.append(f"[{tag}] HTTP {resp.status} {resp.url}")
                elif is_external_font_url(resp.url):
                    external_warnings.append(f"[{tag}] HTTP {resp.status} {resp.url}")

        def on_requestfailed(req):
            if req.url.startswith(base_url):
                failure = req.failure or "request failed"
                local_http_errors.append(f"[{tag}] FAILED {failure} {req.url}")
            elif is_external_font_url(req.url):
                failure = req.failure or "request failed"
                external_warnings.append(f"[{tag}] FAILED {failure} {req.url}")

        page.on("console", on_console)
        page.on("pageerror", on_pageerror)
        page.on("response", on_response)
        page.on("requestfailed", on_requestfailed)

    try:
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(headless=True)
            except Exception:
                chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
                if not chrome_bin:
                    raise
                browser = pw.chromium.launch(headless=True, executable_path=chrome_bin)

            try:
                # --- Desktop 1440x900 ---
                ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                page = ctx.new_page()
                attach_listeners(page, "desktop")
                setup_routes(page, base_url, derived)
                page.goto(base_url, wait_until="domcontentloaded", timeout=15000)

                title = page.title().strip()
                assert "台美股即時看盤" in title, f"Unexpected title: {title}"
                assertions["title"] = title

                page.wait_for_function(
                    "() => (document.getElementById('grid-tw')?.children.length || 0) > 0 && (document.getElementById('grid-usidx')?.children.length || 0) > 0",
                    timeout=10000,
                )
                page.wait_for_function(
                    "() => (document.getElementById('status-text')?.textContent || '').trim() !== '載入中…'",
                    timeout=10000,
                )
                assertions["market_tw_cards"] = page.locator("#grid-tw").locator("> *").count()
                assertions["market_usidx_cards"] = page.locator("#grid-usidx").locator("> *").count()

                scheme_before = page.locator("#scheme-label").inner_text().strip()
                page.locator("#btn-scheme").click()
                page.wait_for_function(
                    "(prev) => (document.getElementById('scheme-label')?.textContent || '').trim() !== prev",
                    arg=scheme_before,
                    timeout=5000,
                )
                scheme_after = page.locator("#scheme-label").inner_text().strip()
                assertions["scheme_toggle"] = f"{scheme_before} -> {scheme_after}"
                page.screenshot(path=str(out_dir / "desktop-market.png"), full_page=False)

                # Gooaye view
                page.locator("#nav-gooaye").click()
                page.wait_for_function(
                    "() => !document.getElementById('view-gooaye')?.hidden && (document.getElementById('gooaye-pillars')?.children.length || 0) > 0",
                    timeout=10000,
                )
                page.wait_for_function(
                    "() => (document.getElementById('gooaye-ep-list')?.children.length || 0) > 0",
                    timeout=10000,
                )
                score_before = page.locator("#gooaye-check-score").inner_text().strip()
                first_check = page.locator("#gooaye-checklist input[type='checkbox'], #gooaye-checklist label, #gooaye-checklist > *").first
                first_check.click()
                page.wait_for_function(
                    "(prev) => (document.getElementById('gooaye-check-score')?.textContent || '').trim() !== prev",
                    arg=score_before,
                    timeout=5000,
                )
                assertions["gooaye_checklist"] = f"{score_before} -> {page.locator('#gooaye-check-score').inner_text().strip()}"

                ep_before = page.locator("#gooaye-ep-count").inner_text().strip()
                page.locator("#gooaye-search").fill("正二")
                page.wait_for_function(
                    "(prev) => (document.getElementById('gooaye-ep-count')?.textContent || '').trim() !== prev",
                    arg=ep_before,
                    timeout=5000,
                )
                assertions["gooaye_search"] = f"{ep_before} -> {page.locator('#gooaye-ep-count').inner_text().strip()}"
                page.screenshot(path=str(out_dir / "desktop-gooaye.png"), full_page=False)

                # Backtest view (lazy loaded)
                page.locator("#nav-backtest").click()
                page.wait_for_function(
                    "() => !document.getElementById('view-backtest')?.hidden && (document.getElementById('bt-scenarios')?.children.length || 0) > 0",
                    timeout=10000,
                )
                assertions["backtest_scenarios"] = page.locator("#bt-scenarios").locator("> *").count()
                page.screenshot(path=str(out_dir / "desktop-backtest.png"), full_page=False)
                ctx.close()

                # --- Mobile 390x844 ---
                mctx = browser.new_context(viewport={"width": 390, "height": 844})
                mpage = mctx.new_page()
                attach_listeners(mpage, "mobile")
                setup_routes(mpage, base_url, derived)
                mpage.goto(base_url, wait_until="domcontentloaded", timeout=15000)
                mpage.wait_for_function(
                    "() => (document.getElementById('grid-tw')?.children.length || 0) > 0",
                    timeout=10000,
                )
                assertions["mobile_tw_cards"] = mpage.locator("#grid-tw").locator("> *").count()
                mpage.screenshot(path=str(out_dir / "mobile-market.png"), full_page=False)
                mctx.close()
            finally:
                browser.close()

        missing_or_empty = [
            name for name in expected_shots if not (out_dir / name).is_file() or (out_dir / name).stat().st_size == 0
        ]
        assert not missing_or_empty, f"Missing/empty screenshots: {missing_or_empty}"
    except (AssertionError, OSError, RuntimeError, TimeoutError, ValueError, PlaywrightError) as exc:
        fatal_error = f"{type(exc).__name__}: {exc}"
    finally:
        server.shutdown()
        server.server_close()

        existing_shots = [
            name for name in expected_shots if (out_dir / name).is_file() and (out_dir / name).stat().st_size > 0
        ]
        passed = (
            fatal_error is None
            and len(existing_shots) == len(expected_shots)
            and len(console_errors) == 0
            and len(page_errors) == 0
            and len(local_http_errors) == 0
        )
        report = {
            "status": "PASS" if passed else "FAIL",
            "serveDir": str(serve_dir),
            "assertions": assertions,
            "screenshots": existing_shots,
            "consoleErrors": console_errors,
            "pageErrors": page_errors,
            "localHttpErrors": local_http_errors,
            "externalWarnings": external_warnings,
        }
        if fatal_error is not None:
            report["error"] = fatal_error
        (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run headless Playwright smoke E2E against Stock Dashboard.")
    parser.add_argument("--dir", default="site", help="Directory to serve (default: site)")
    parser.add_argument("--out-dir", default="smoke-evidence", help="Output directory for screenshots and report.json")
    args = parser.parse_args()

    serve_dir = Path(args.dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    if not (serve_dir / "index.html").is_file():
        print(f"FAIL: index.html not found in {serve_dir}", file=sys.stderr)
        return 1

    report = run_smoke(serve_dir, out_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
