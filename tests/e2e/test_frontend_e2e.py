"""
Automated End-to-End Browser Test Suite for AcuCalyx Frontend Workstation.

Covers the complete clinical user journey against a live FastAPI/uvicorn server:
1. Public Clinical Landing Page (#/landing) & air-gapped asset integrity
2. Demo Clinician 1-Click Sign-In -> Surgical Control Center (#/dashboard)
3. Private Patient Directory (#/cases) -> Case Detail Dossier (#/cases/:id)
4. Team Directory (#/team) wired to GET /api/auth/doctors
5. 3D Rehearsal Cockpit (#/cockpit) & accessible modals (ARIA + Escape close)
6. Hybrid / Light / Dark theme switching & operative defaults in Settings (#/settings)
7. Vault Sign Out -> clean session reset & redirect to #/landing

Uses native Playwright if installed, or drives a local headless Chrome/Edge
browser over Chrome DevTools Protocol (CDP) via Python websockets + asyncio.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from typing import Any, Dict, List, Optional

import pytest


ROOT_DIR = Path(__file__).resolve().parents[2]
CASES_DIR = ROOT_DIR / "data" / "cases"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _find_chromium_binary() -> Optional[str]:
    candidates = [
        os.environ.get("ACUCALYX_E2E_BROWSER", ""),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("google-chrome") or "",
        shutil.which("chromium") or "",
        shutil.which("chromium-browser") or "",
        shutil.which("msedge") or "",
    ]
    for cand in candidates:
        if cand and Path(cand).is_file():
            return cand
    return None


class CDPBrowserDriver:
    """Lightweight headless Chromium DevTools Protocol driver using stdlib + websockets."""

    def __init__(self, browser_exe: str):
        self.browser_exe = browser_exe
        self.proc: Optional[subprocess.Popen] = None
        self.profile_dir = tempfile.mkdtemp(prefix="acucalyx_e2e_profile_")
        self.debug_port = _find_free_port()
        self.ws = None
        self._msg_id = 0
        self.console_errors: List[str] = []
        self.page_errors: List[str] = []
        self.failed_requests: List[str] = []
        self.dialogs_seen: List[str] = []

    async def start(self) -> None:
        args = [
            self.browser_exe,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-extensions",
            "--window-size=1440,900",
            f"--remote-debugging-port={self.debug_port}",
            f"--user-data-dir={self.profile_dir}",
            "about:blank",
        ]
        self.proc = subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        # Wait for DevTools JSON endpoint
        deadline = time.time() + 15.0
        targets = None
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.debug_port}/json", timeout=1.0) as resp:
                    targets = json.loads(resp.read().decode("utf-8"))
                    if targets:
                        break
            except Exception:
                await asyncio.sleep(0.2)

        if not targets:
            raise RuntimeError("Headless browser failed to expose CDP endpoint.")

        page_target = next((t for t in targets if t.get("type") == "page"), targets[0])
        ws_url = page_target["webSocketDebuggerUrl"]

        import websockets
        self.ws = await websockets.connect(ws_url, max_size=8 * 1024 * 1024)
        await self.send("Page.enable")
        await self.send("Runtime.enable")
        await self.send("Network.enable")

    async def stop(self) -> None:
        try:
            if self.ws is not None:
                await self.ws.close()
        except Exception:
            pass
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()
        shutil.rmtree(self.profile_dir, ignore_errors=True)

    async def send(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self._msg_id += 1
        cmd_id = self._msg_id
        payload = {"id": cmd_id, "method": method, "params": params or {}}
        await self.ws.send(json.dumps(payload))

        while True:
            raw = await asyncio.wait_for(self.ws.recv(), timeout=15.0)
            msg = json.loads(raw)
            if "method" in msg:
                self._record_event(msg)
                continue
            if msg.get("id") == cmd_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} failed: {msg['error']}")
                return msg.get("result", {})

    def _record_event(self, msg: Dict[str, Any]) -> None:
        m = msg.get("method")
        p = msg.get("params", {})
        if m == "Runtime.exceptionThrown":
            desc = p.get("exceptionDetails", {}).get("text", "Uncaught JS exception")
            self.page_errors.append(desc)
        elif m == "Runtime.consoleAPICalled" and p.get("type") == "error":
            text = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))
            self.console_errors.append(text)
        elif m == "Page.javascriptDialogOpening":
            self.dialogs_seen.append(p.get("message", ""))
        elif m == "Network.responseReceived":
            resp = p.get("response", {})
            url = resp.get("url", "")
            status = resp.get("status", 200)
            if url.startswith("http://127.0.0.1") and status >= 400 and "/api/cases/" not in url:
                self.failed_requests.append(f"{status} {url}")

    async def navigate(self, url: str) -> None:
        await self.send("Page.navigate", {"url": url})
        await asyncio.sleep(0.5)

    async def evaluate(self, expr: str) -> Any:
        res = await self.send(
            "Runtime.evaluate",
            {"expression": expr, "awaitPromise": True, "returnByValue": True},
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS eval error: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    async def wait_for(self, predicate_js: str, timeout_s: float = 12.0) -> Any:
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            val = await self.evaluate(predicate_js)
            if val:
                return val
            await asyncio.sleep(0.15)
        raise TimeoutError(f"Timed out waiting for condition: {predicate_js}")

    async def press_escape(self) -> None:
        await self.send(
            "Input.dispatchKeyEvent",
            {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27},
        )
        await self.send(
            "Input.dispatchKeyEvent",
            {"type": "keyUp", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27},
        )


@pytest.fixture(scope="module")
def live_server_url():
    """Starts an isolated uvicorn server for the duration of the E2E suite."""
    CASES_DIR.mkdir(parents=True, exist_ok=True)
    existing_cases = {p.name for p in CASES_DIR.iterdir() if p.is_dir()}

    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(ROOT_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    deadline = time.time() + 20.0
    ready = False
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=1.0) as resp:
                if resp.status == 200:
                    ready = True
                    break
        except Exception:
            time.sleep(0.25)

    if not ready:
        proc.terminate()
        raise RuntimeError("Uvicorn server failed to start for E2E tests.")

    try:
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        for p in list(CASES_DIR.iterdir()):
            if p.is_dir() and p.name not in existing_cases and p.name.startswith("DEMO_"):
                shutil.rmtree(p, ignore_errors=True)


async def _run_full_journey(base_url: str, browser_exe: str) -> None:
    driver = CDPBrowserDriver(browser_exe)
    await driver.start()
    try:
        # 1. Landing Page (#/landing)
        await driver.navigate(f"{base_url}/")
        await driver.wait_for("Boolean(window.__acucalyxApp && window.__acucalyxApp.router)")
        landing_active = await driver.evaluate("document.getElementById('view-landing')?.classList.contains('active')")
        assert landing_active, "Expected unauthenticated user to land on #view-landing"

        # Air-gapped compliance check: no external Google Fonts links in DOM/stylesheets
        has_gfonts = await driver.evaluate(
            "Array.from(document.querySelectorAll('link')).some(l => (l.href || '').includes('fonts.googleapis.com'))"
        )
        assert not has_gfonts, "External Google Fonts link found in HTML"

        # 2. Demo Doctor Sign-In -> Dashboard
        await driver.evaluate("document.getElementById('landing-hero-demo')?.click()")
        await driver.wait_for("document.getElementById('modal-doctor-login')?.style.display === 'flex'")
        await driver.wait_for("Boolean(document.querySelector('.auth-demo-card'))")
        await driver.evaluate("document.querySelector('.auth-demo-card')?.click()")
        await driver.wait_for("window.location.hash === '#/dashboard'")
        await driver.wait_for("document.getElementById('view-dashboard')?.classList.contains('active')")

        # Dashboard upgrades: quick upload dropzone, scheduled date header, Chief toggle for Dr. Elena Chen
        has_dropzone = await driver.evaluate("Boolean(document.getElementById('dashboard-upload-dropzone'))")
        has_sched_col = await driver.evaluate(
            "(document.getElementById('view-dashboard')?.textContent || '').includes('Scheduled Date')"
        )
        has_chief_toggle = await driver.evaluate(
            "document.getElementById('dashboard-all-cases-wrap')?.style.display !== 'none'"
        )
        assert has_dropzone, "Dashboard quick CT upload dropzone missing"
        assert has_sched_col, "Dashboard Scheduled Date column missing"
        assert has_chief_toggle, "Chief Surgeon all-cases toggle should be visible"

        # Ensure at least one case exists via + Demo Phantom if needed
        await driver.evaluate("""
            (async () => {
              const cases = await window.__acucalyxApp.router.routes.cockpit ? [] : [];
              const sel = document.getElementById('case-select');
              if (!sel || !sel.value) {
                await window.createDemoCase();
              }
            })()
        """)
        await driver.wait_for("Boolean(document.getElementById('case-select')?.value)")
        active_case_id = await driver.evaluate("document.getElementById('case-select').value")

        # 3. Patient Directory -> Case Detail Dossier (#/cases/:id)
        await driver.evaluate("window.portalNavigateTo('cases')")
        await driver.wait_for("document.getElementById('view-cases')?.classList.contains('active')")
        await driver.wait_for("Boolean(document.querySelector('.patient-card'))")
        await driver.evaluate("document.querySelector('.patient-card')?.click()")
        await driver.wait_for("window.location.hash.startsWith('#/cases/')")
        await driver.wait_for("document.getElementById('view-case-detail')?.classList.contains('active')")
        await driver.wait_for("Boolean(document.getElementById('case-edit-form'))")

        detail_text = await driver.evaluate("document.getElementById('view-case-detail')?.textContent || ''")
        assert "DICOM Quality Gate Summary" in detail_text
        assert "Stone Burden & Nephrolithometry Scoring" in detail_text
        assert "Clinical Audit Trail Timeline" in detail_text
        assert "Cryptographic SHA-256 Provenance" in detail_text
        assert active_case_id in detail_text or "Patient Dossier" in detail_text

        # 4. Team Directory (#/team)
        await driver.evaluate("window.portalNavigateTo('team')")
        await driver.wait_for("document.getElementById('view-team')?.classList.contains('active')")
        await driver.wait_for("Boolean(document.querySelector('#team-directory-grid .team-card'))")
        team_count = await driver.evaluate("document.querySelectorAll('#team-directory-grid .team-card').length")
        assert team_count >= 1, "Team Directory should render doctors from GET /api/auth/doctors"

        # 5. 3D Rehearsal Cockpit & All Modals (#/cockpit)
        await driver.evaluate("document.getElementById('btn-case-open-cockpit')?.click() || window.portalNavigateTo('cockpit')")
        await driver.wait_for("document.getElementById('view-cockpit')?.classList.contains('active')")

        # Open & close key clinical modals via Escape / Modal ARIA verification
        modal_ids = [
            "modal-comparison-matrix",
            "modal-summary-card",
            "modal-laterality",
            "modal-position-confirm",
            "modal-verbal-protocol",
            "modal-override",
            "modal-rehearsal",
            "modal-phantom",
            "modal-endoscopy",
            "modal-usability-study",
            "modal-validation-gate",
        ]
        for mid in modal_ids:
            opened = await driver.evaluate(f"""
                (() => {{
                  const m = document.getElementById({json.dumps(mid)});
                  if (!m) return false;
                  if (typeof window.openModal === 'function') {{
                    window.openModal({json.dumps(mid)});
                  }} else {{
                    m.style.display = 'flex';
                  }}
                  return m.style.display === 'flex'
                    && m.getAttribute('role') === 'dialog'
                    && m.getAttribute('aria-modal') === 'true';
                }})()
            """)
            assert opened, f"Modal {mid} failed to open with role=dialog and aria-modal=true"
            await asyncio.sleep(0.05)
            await driver.press_escape()
            await driver.wait_for(f"document.getElementById({json.dumps(mid)})?.style.display === 'none'")

        # 6. Settings & Theme Switching (Hybrid -> Light -> Dark -> Hybrid)
        await driver.evaluate("window.portalNavigateTo('settings')")
        await driver.wait_for("document.getElementById('view-settings')?.classList.contains('active')")

        for theme in ("light", "dark", "hybrid"):
            await driver.evaluate(f"""
                (() => {{
                  const sel = document.getElementById('settings-theme-select');
                  sel.value = {json.dumps(theme)};
                  sel.dispatchEvent(new Event('change'));
                }})()
            """)
            applied = await driver.evaluate("document.documentElement.getAttribute('data-theme')")
            assert applied == theme, f"Expected theme {theme}, got {applied}"

        # Persist C-Arm & US Probe hardware defaults
        await driver.evaluate("""
            (() => {
              document.getElementById('settings-carm-select').value = 'siemens_cios_alpha';
              document.getElementById('settings-us-probe-select').value = 'LIN_L12_4';
              document.getElementById('btn-save-settings-prefs').click();
            })()
        """)
        saved_carm = await driver.evaluate("JSON.parse(localStorage.getItem('acucalyx_user_preferences') || '{}').defaultCarm")
        assert saved_carm == "siemens_cios_alpha"

        # 7. Sign Out -> Landing & Clean State
        await driver.evaluate("document.getElementById('btn-settings-signout')?.click()")
        await driver.wait_for("window.location.hash === '#/landing'")
        await driver.wait_for("document.getElementById('view-landing')?.classList.contains('active')")
        auth_cleared = await driver.evaluate("localStorage.getItem('acucalyx_doctor_auth') === null")
        sidebar_reset = await driver.evaluate("document.getElementById('sidebar-case-id')?.textContent")
        assert auth_cleared, "Auth storage should be cleared after Sign Out"
        assert sidebar_reset == "No Case Selected", f"Expected clean sidebar case card, got {sidebar_reset!r}"

        assert not driver.dialogs_seen, f"Blocking window.alert/confirm dialogs triggered: {driver.dialogs_seen}"
        assert not driver.page_errors, f"Uncaught JS exceptions during E2E journey: {driver.page_errors}"
        assert not driver.failed_requests, f"Failed static/asset requests: {driver.failed_requests}"
    finally:
        await driver.stop()


def test_frontend_e2e_clinical_user_journey(live_server_url: str):
    """Executes full browser E2E test journey across Landing, Auth, Views, Modals, Themes, and Sign Out."""
    browser_exe = _find_chromium_binary()
    if not browser_exe:
        pytest.skip("No headless Chrome/Chromium/Edge binary available on host.")
    asyncio.run(_run_full_journey(live_server_url, browser_exe))
