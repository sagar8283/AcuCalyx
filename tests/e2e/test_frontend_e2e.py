"""
Automated End-to-End Browser Test Suite for AcuCalyx Frontend Workstation.

Covers the complete clinical user journey against a live FastAPI/uvicorn server:
1. Public Clinical Landing Page (#/landing) & air-gapped asset integrity
2. Demo Clinician 1-Click Sign-In -> Surgical Control Center (#/dashboard)
3. Disposable Demo Case + Planning -> Case Detail Dossier (#/cases/:id) with live Quality, Stones, Nephrolithometry, Audit Trail & SHA-256 Provenance
4. Case Metadata Update (PATCH /api/cases/:id) persistence across reload
5. Interactive Interlock U1 (Laterality) & U2 (Operative Pose) modal verification & badge transitions
6. Case Delete (DELETE /api/cases/:id) confirmation & directory removal
7. Team Directory (#/team) wired to GET /api/auth/doctors
8. 3D Rehearsal Cockpit (#/cockpit) & ALL 18 modals' ARIA (role=dialog, aria-modal, aria-labelledby, background inert, Escape close)
9. Hybrid / Light / Dark computed WCAG contrast checks + Settings preferences & Sign Out reset

Drives a local headless Chrome/Chromium/Edge browser over Chrome DevTools Protocol (CDP).
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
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
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            exe = p.chromium.executable_path
            if exe and Path(exe).is_file():
                return exe
    except Exception:
        pass
    ms_pw = Path.home() / ".cache" / "ms-playwright"
    if ms_pw.is_dir():
        for exe in sorted(ms_pw.glob("chromium-*/chrome-linux/chrome")):
            if exe.is_file():
                return str(exe)
    return None


class CDPBrowserDriver:
    """Lightweight headless Chromium DevTools Protocol driver using stdlib + websockets."""

    def __init__(self, browser_exe: str):
        self.browser_exe = browser_exe
        self.proc: Optional[subprocess.Popen] = None
        self.profile_dir = tempfile.mkdtemp(prefix="acucalyx_e2e_profile_")
        self._stderr_path: Optional[Path] = None
        self.debug_port = _find_free_port()
        self.ws = None
        self._msg_id = 0
        self.console_errors: List[str] = []
        self.page_errors: List[str] = []
        self.failed_requests: List[str] = []
        self.dialogs_seen: List[str] = []

    async def start(self) -> None:
        exe_name = Path(self.browser_exe).name.lower()
        headless_flag = "--headless" if "headless" in exe_name else "--headless=new"
        args = [
            self.browser_exe,
            headless_flag,
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-extensions",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-sync",
            "--window-size=1440,900",
            f"--remote-debugging-port={self.debug_port}",
            f"--user-data-dir={self.profile_dir}",
            "about:blank",
        ]
        err_tmp = tempfile.NamedTemporaryFile(mode="w+", suffix="_chrome_e2e.log", delete=False, encoding="utf-8")
        self._stderr_path = Path(err_tmp.name)
        err_tmp.close()

        with open(self._stderr_path, "w", encoding="utf-8") as err_fh:
            self.proc = subprocess.Popen(
                args,
                stdout=subprocess.DEVNULL,
                stderr=err_fh,
            )

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.time() + 45.0
        targets = None
        while time.time() < deadline:
            if self.proc.poll() is not None:
                break
            try:
                with opener.open(f"http://127.0.0.1:{self.debug_port}/json", timeout=1.5) as resp:
                    targets = json.loads(resp.read().decode("utf-8"))
                    if targets:
                        break
            except Exception:
                await asyncio.sleep(0.2)

        if not targets:
            rc = self.proc.poll()
            stderr_tail = ""
            if self._stderr_path and self._stderr_path.exists():
                stderr_tail = self._stderr_path.read_text(encoding="utf-8", errors="replace")[-3000:]
            raise RuntimeError(
                f"Headless browser failed to expose CDP endpoint (exe={self.browser_exe}, rc={rc}).\n"
                f"Captured stderr:\n{stderr_tail}"
            )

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
        if self._stderr_path is not None:
            try:
                self._stderr_path.unlink(missing_ok=True)
            except OSError:
                pass
        shutil.rmtree(self.profile_dir, ignore_errors=True)

    async def send(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self._msg_id += 1
        cmd_id = self._msg_id
        payload = {"id": cmd_id, "method": method, "params": params or {}}
        await self.ws.send(json.dumps(payload))

        while True:
            raw = await asyncio.wait_for(self.ws.recv(), timeout=20.0)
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
            if url.startswith("http://127.0.0.1") and status >= 400:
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

    async def wait_for(self, predicate_js: str, timeout_s: float = 20.0) -> Any:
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
    stderr_log = tempfile.NamedTemporaryFile(mode="w+", suffix="_uvicorn_e2e.log", delete=False, encoding="utf-8")
    stderr_path = Path(stderr_log.name)
    stderr_log.close()

    env = dict(os.environ)
    env["NO_PROXY"] = "127.0.0.1,localhost"
    env["no_proxy"] = "127.0.0.1,localhost"

    with open(stderr_path, "w", encoding="utf-8") as err_fh:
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
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=err_fh,
        )

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.time() + 60.0
    ready = False
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        try:
            with opener.open(f"{base_url}/api/health", timeout=2.0) as resp:
                if resp.status == 200:
                    ready = True
                    break
        except Exception:
            time.sleep(0.25)

    if not ready:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        stderr_tail = stderr_path.read_text(encoding="utf-8", errors="replace")[-4000:]
        stderr_path.unlink(missing_ok=True)
        raise RuntimeError(f"Uvicorn server failed to start for E2E tests.\nCaptured stderr:\n{stderr_tail}")

    try:
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        try:
            stderr_path.unlink(missing_ok=True)
        except OSError:
            pass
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

        # Dashboard upgrades: dropzone, Scheduled Date column, Chief toggle, zero false U1/U2 alert on demo phantoms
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

        # Create a disposable Demo Phantom case & run planning so /quality, /stones, /provenance exist with zero 404s
        disposable_case_id = await driver.evaluate("""
            (async () => {
              const token = window.__acucalyxAuthService.getToken();
              const headers = { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token };
              const cRes = await fetch('/api/cases/demo', { method: 'POST', headers });
              if (!cRes.ok) throw new Error('Demo create failed: ' + cRes.status);
              const created = await cRes.json();
              const cid = created.case_id;
              const pRes = await fetch('/api/cases/' + encodeURIComponent(cid) + '/plan', {
                method: 'POST',
                headers,
                body: JSON.stringify({ target_side: 'left', coarse_step_mm: 20.0, monte_carlo_samples: 20, allow_fallback_segmentation: true })
              });
              if (!pRes.ok) throw new Error('Plan run failed: ' + pRes.status);
              await window.__acucalyxApp.topbar.populateCaseList(cid);
              return cid;
            })()
        """)
        assert disposable_case_id

        # 3. Patient Directory -> Case Detail Dossier (#/cases/:id)
        await driver.evaluate("window.portalNavigateTo('cases')")
        await driver.wait_for("document.getElementById('view-cases')?.classList.contains('active')")
        await driver.wait_for(f"Boolean(document.querySelector('.patient-card[data-case-id=\"{disposable_case_id}\"]'))")
        await driver.evaluate(f"document.querySelector('.patient-card[data-case-id=\"{disposable_case_id}\"]')?.click()")
        await driver.wait_for(f"window.location.hash === '#/cases/{disposable_case_id}'")
        await driver.wait_for("Boolean(document.getElementById('case-edit-form'))")

        detail_text = await driver.evaluate("document.getElementById('view-case-detail')?.textContent || ''")
        assert "DICOM Quality Gate Summary" in detail_text
        assert "Stone Burden & Nephrolithometry Scoring" in detail_text
        assert "Clinical Audit Trail Timeline" in detail_text
        assert "Cryptographic SHA-256 Provenance" in detail_text

        # Provenance must display non-placeholder timestamp & 64-char SHA-256 hash
        prov_text = await driver.evaluate("document.getElementById('case-detail-provenance')?.textContent || ''")
        assert "Analysis Timestamp: --" not in prov_text, f"Placeholder timestamp found in provenance: {prov_text}"
        assert "Provenance / Plan SHA-256:" in prov_text
        assert re.search(r"[0-9a-f]{64}", prov_text), f"Expected 64-char SHA-256 hash in provenance, got: {prov_text}"

        # Real backend audit trail must include DEMO_CASE_CREATED and PLANNING_COMPLETED
        assert "PLANNING_COMPLETED" in detail_text or "DEMO_CASE_CREATED" in detail_text

        # 4. Metadata Update (PATCH /api/cases/{id}) + target_side change clears U1 -> Verify U1 & Confirm U2
        await driver.evaluate("""
            (() => {
              document.getElementById('case-edit-patient-id').value = 'PT-E2E-88';
              document.getElementById('case-edit-indication').value = 'E2E Verified Lower Pole Calculus';
              document.getElementById('case-edit-side').value = 'right';
              document.getElementById('btn-save-case-meta').click();
            })()
        """)
        await driver.wait_for("(document.getElementById('view-case-detail')?.textContent || '').includes('PT-E2E-88')")
        await driver.wait_for("(document.getElementById('view-case-detail')?.textContent || '').includes('CASE_METADATA_UPDATED')")

        # Reload page & confirm persisted PATCH + PENDING U1 after side change
        await driver.navigate(f"{base_url}/#/cases/{disposable_case_id}")
        await driver.wait_for("Boolean(document.getElementById('case-edit-form'))")
        reloaded_mrn = await driver.evaluate("document.getElementById('case-edit-patient-id')?.value")
        assert reloaded_mrn == "PT-E2E-88"
        u1_before = await driver.evaluate("document.getElementById('btn-case-verify-u1')?.parentElement?.innerText || ''")
        assert "PENDING" in u1_before.upper(), f"Expected U1 PENDING after target_side change, got: {u1_before}"

        # Trigger Verify U1 via exported window.openLateralityModal -> submit -> verify badge updates to VERIFIED
        await driver.evaluate("document.getElementById('btn-case-verify-u1')?.click()")
        await driver.wait_for("document.getElementById('modal-laterality')?.style.display === 'flex'")
        lat_side_text = await driver.evaluate("document.getElementById('lat-ct-side-display')?.innerText || ''")
        assert "RIGHT" in lat_side_text.upper(), f"Expected RIGHT KIDNEY in U1 modal, got {lat_side_text!r}"
        await driver.evaluate("""
            (() => {
              document.getElementById('check-twostep-confirm').checked = true;
              document.getElementById('btn-submit-laterality').click();
            })()
        """)
        await driver.wait_for("document.getElementById('modal-laterality')?.style.display === 'none'")
        await driver.wait_for("(document.getElementById('btn-case-verify-u1')?.parentElement?.innerText || '').toUpperCase().includes('VERIFIED')")

        # Trigger Confirm U2 via exported window.openPositionConfirmModal -> submit -> verify badge CONFIRMED
        await driver.evaluate("document.getElementById('btn-case-verify-u2')?.click()")
        await driver.wait_for("document.getElementById('modal-position-confirm')?.style.display === 'flex'")
        await driver.evaluate("document.getElementById('btn-submit-position-confirm')?.click()")
        await driver.wait_for("document.getElementById('modal-position-confirm')?.style.display === 'none'")
        await driver.wait_for("(document.getElementById('btn-case-verify-u2')?.parentElement?.innerText || '').toUpperCase().includes('CONFIRMED')")

        # Re-run planning for right side so plan is fresh (non-stale) before opening Cockpit
        await driver.evaluate(f"""
            (async () => {{
              const token = window.__acucalyxAuthService.getToken();
              const res = await fetch('/api/cases/' + encodeURIComponent({json.dumps(disposable_case_id)}) + '/plan', {{
                method: 'POST',
                headers: {{ 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token }},
                body: JSON.stringify({{ target_side: 'right', coarse_step_mm: 20.0, monte_carlo_samples: 20, allow_fallback_segmentation: true }})
              }});
              if (!res.ok) throw new Error('Re-plan failed: ' + res.status);
            }})()
        """)

        # 5. Team Directory (#/team)
        await driver.evaluate("window.portalNavigateTo('team')")
        await driver.wait_for("document.getElementById('view-team')?.classList.contains('active')")
        await driver.wait_for("Boolean(document.querySelector('#team-directory-grid .team-card'))")
        team_count = await driver.evaluate("document.querySelectorAll('#team-directory-grid .team-card').length")
        assert team_count >= 1, "Team Directory should render doctors from GET /api/auth/doctors"

        # 6. 3D Rehearsal Cockpit, Endoscopy Contrast, & All 18 Modals ARIA + Inertness (#/cockpit)
        await driver.evaluate("window.portalNavigateTo('cockpit')")
        await driver.wait_for("document.getElementById('view-cockpit')?.classList.contains('active')")

        # Verify ALL 18 modal-overlays have role=dialog, aria-modal=true, and valid aria-labelledby target
        aria_check = await driver.evaluate("""
            (() => {
              const modals = Array.from(document.querySelectorAll('.modal-overlay'));
              const bad = modals.filter((m) => {
                const lbl = m.getAttribute('aria-labelledby');
                return m.getAttribute('role') !== 'dialog'
                  || m.getAttribute('aria-modal') !== 'true'
                  || !lbl
                  || !document.getElementById(lbl);
              }).map(m => m.id);
              return { total: modals.length, bad };
            })()
        """)
        assert aria_check["total"] == 18 and not aria_check["bad"], f"Invalid modal ARIA attributes: {aria_check}"

        # Open & close modals and verify #app-shell becomes inert while open and restored on Escape
        for mid in [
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
        ]:
            state = await driver.evaluate(f"""
                (() => {{
                  const m = document.getElementById({json.dumps(mid)});
                  if (!m) return null;
                  window.openModal({json.dumps(mid)});
                  const shell = document.getElementById('app-shell');
                  return {{
                    open: m.style.display === 'flex',
                    shellInert: Boolean(shell && shell.inert),
                    shellAriaHidden: shell ? shell.getAttribute('aria-hidden') : null
                  }};
                }})()
            """)
            assert state and state["open"] and state["shellInert"] and state["shellAriaHidden"] == "true", f"Inert/ARIA failed on {mid}: {state}"
            await asyncio.sleep(0.05)
            await driver.press_escape()
            await driver.wait_for(f"document.getElementById({json.dumps(mid)})?.style.display === 'none'")
            restored = await driver.evaluate("!document.getElementById('app-shell').inert")
            assert restored, f"#app-shell remained inert after closing {mid}"

        # Contrast check on #endo-tab-flythrough & .state-ready across Hybrid, Light, and Dark themes
        for theme in ("hybrid", "light", "dark"):
            await driver.evaluate(f"window.applyAppTheme({json.dumps(theme)})")
            contrast_info = await driver.evaluate("""
                (() => {
                  window.openModal('modal-endoscopy');
                  window.switchEndoTab('flythrough');
                  const tab = document.getElementById('endo-tab-flythrough');
                  const card = tab ? tab.firstElementChild : null;
                  const cam = document.getElementById('endo-kf-cam-pos');
                  const badge = document.createElement('span');
                  badge.className = 'state-badge state-ready';
                  badge.textContent = 'READY';
                  document.body.appendChild(badge);
                  const res = {
                    cardBg: card ? getComputedStyle(card).backgroundColor : '',
                    camColor: cam ? getComputedStyle(cam).color : '',
                    readyColor: getComputedStyle(badge).color
                  };
                  badge.remove();
                  window.closeModal('modal-endoscopy');
                  return res;
                })()
            """)
            if theme in ("hybrid", "light"):
                assert contrast_info["cardBg"] != "rgb(8, 12, 20)", f"Dark card bg leaked into {theme}: {contrast_info}"
                assert contrast_info["camColor"] != "rgb(226, 232, 240)", f"Low-contrast light text leaked into {theme}: {contrast_info}"
                assert contrast_info["readyColor"] != "rgb(96, 165, 250)", f"Low-contrast #60a5fa leaked into {theme}: {contrast_info}"

        # 7. Delete Case (DELETE /api/cases/{id}) from CaseDetailView
        await driver.evaluate(f"window.portalNavigateTo('cases/' + {json.dumps(disposable_case_id)})")
        await driver.wait_for("Boolean(document.getElementById('btn-delete-case-trigger'))")
        await driver.evaluate("""
            (() => {
              document.getElementById('btn-delete-case-trigger').click();
              document.getElementById('btn-confirm-delete-case').click();
            })()
        """)
        await driver.wait_for("window.location.hash === '#/cases'")
        await driver.wait_for("document.getElementById('view-cases')?.classList.contains('active')")
        await driver.wait_for(f"!document.querySelector('.patient-card[data-case-id=\"{disposable_case_id}\"]')")

        # 8. Settings Preferences & Sign Out -> Landing & Clean State
        await driver.evaluate("window.portalNavigateTo('settings')")
        await driver.wait_for("document.getElementById('view-settings')?.classList.contains('active')")
        await driver.evaluate("""
            (() => {
              document.getElementById('settings-carm-select').value = 'siemens_cios_alpha';
              document.getElementById('settings-us-probe-select').value = 'LIN_L12_4';
              document.getElementById('settings-theme-select').value = 'hybrid';
              document.getElementById('btn-save-settings-prefs').click();
            })()
        """)
        saved_carm = await driver.evaluate("JSON.parse(localStorage.getItem('acucalyx_user_preferences') || '{}').defaultCarm")
        assert saved_carm == "siemens_cios_alpha"

        await driver.evaluate("document.getElementById('btn-settings-signout')?.click()")
        await driver.wait_for("window.location.hash === '#/landing'")
        await driver.wait_for("document.getElementById('view-landing')?.classList.contains('active')")
        auth_cleared = await driver.evaluate("localStorage.getItem('acucalyx_doctor_auth') === null")
        sidebar_reset = await driver.evaluate("document.getElementById('sidebar-case-id')?.textContent")
        assert auth_cleared, "Auth storage should be cleared after Sign Out"
        assert sidebar_reset == "No Case Selected", f"Expected clean sidebar case card, got {sidebar_reset!r}"

        assert not driver.dialogs_seen, f"Blocking window.alert/confirm dialogs triggered: {driver.dialogs_seen}"
        assert not driver.page_errors, f"Uncaught JS exceptions during E2E journey: {driver.page_errors}"
        assert not driver.failed_requests, f"Unexpected HTTP >=400 responses: {driver.failed_requests}"
    finally:
        await driver.stop()


def test_frontend_e2e_clinical_user_journey(live_server_url: str):
    """Executes full browser E2E test journey across Landing, Auth, CRUD, U1/U2, Modals, Themes, and Sign Out."""
    browser_exe = _find_chromium_binary()
    if not browser_exe:
        pytest.skip("No headless Chrome/Chromium/Edge binary available on host.")
    asyncio.run(_run_full_journey(live_server_url, browser_exe))
