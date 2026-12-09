#!/usr/bin/env python3
"""诊断：点击批量登记 -> 首个定时任务开始 的耗时构成。"""
import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

FIX = Path("/workspace/verify/fixtures")
CHROMIUM = "/usr/bin/chromium"

DIAG_PROBE = r"""
(() => {
  window.__diag = { perf: null, longtasks: [] };
  try {
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) window.__diag.longtasks.push({ dur: Math.round(e.duration * 100) / 100 });
    }).observe({ entryTypes: ['longtask'] });
  } catch (e) {}
  let active = null;
  const nst = window.setTimeout.bind(window);
  window.setTimeout = function (handler, timeout, ...rest) {
    const scheduledAt = performance.now();
    const wrapped = function (...args) {
      if (active && active.firstStart === null && scheduledAt >= active.t0 - 1) {
        active.firstStart = performance.now();
        window.__diag.perf = {
          deltaMs: Math.round((active.firstStart - active.t0) * 1000) / 1000,
          timerDelay: Number(timeout) || 0,
        };
      }
      return typeof handler === 'function' ? handler.apply(this, args) : eval(handler);
    };
    return nst(wrapped, timeout, ...rest);
  };
  document.addEventListener('click', (ev) => {
    const btn = ev.target && ev.target.closest ? ev.target.closest('[data-testid="batch-register-btn"]') : null;
    if (!btn) return;
    const t0 = performance.now();
    window.__diag.clickT0 = t0;
    active = { t0, firstStart: null };
    window.__diag.perf = null;
    window.setTimeout(() => {
      if (window.__diag.perf === null) {
        window.__diag.perf = { deltaMs: Math.round((performance.now() - t0) * 1000) / 1000, timerDelay: 0, sentinel: true };
      }
    }, 0);
  }, true);
})();
"""


def run_once(pw, base, throttle, archive_name="archive-perf-1.json", tag=""):
    archive_text = (FIX / archive_name).read_text(encoding="utf-8")
    seed_js = (
        "try { localStorage.setItem('pipeline-patrol:entries', "
        + json.dumps(archive_text)
        + "); } catch (e) { window.__seedError = String(e); }"
    )
    browser = pw.chromium.launch(
        executable_path=CHROMIUM, headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
    )
    try:
        ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
        ctx.add_init_script(DIAG_PROBE + "\n" + seed_js)
        page = ctx.new_page()
        cdp = ctx.new_cdp_session(page)
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": throttle})
        t_load0 = time.perf_counter()
        page.goto(base + "/patrol", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_selector('[data-testid="batch-register-btn"]', timeout=60000)
        load_s = time.perf_counter() - t_load0
        page.wait_for_selector('[data-testid="route-select-RT-B051"]')
        page.check('[data-testid="route-select-RT-B051"]')
        page.check('[data-testid="route-select-RT-B052"]')
        page.wait_for_function(
            "() => document.querySelector('[data-testid=batch-selected-count]').textContent.includes('2')"
        )
        page.evaluate("() => { window.__diag.perf = null; }")
        page.click('[data-testid="batch-register-btn"]', timeout=15000)
        page.wait_for_function("() => window.__diag.perf !== null", timeout=20000)
        time.sleep(0.3)
        data = page.evaluate(
            """() => {
          const d = window.__diag;
          const clicks = performance.getEntriesByType('event')
            .filter(e => e.name === 'click' && e.startTime > (d.clickT0 || 0) - 200)
            .map(e => ({ start: Math.round(e.startTime*100)/100,
                         processingStart: Math.round((e.processingStart||0)*100)/100,
                         processingEnd: Math.round((e.processingEnd||0)*100)/100,
                         duration: Math.round(e.duration*100)/100 }));
          const paint = performance.getEntriesByType('paint').map(p => ({name:p.name, t:Math.round(p.startTime*100)/100}));
          return { perf: d.perf, longtasks: d.longtasks, clicks, paint, seedError: window.__seedError||null };
        }"""
        )
        print(json.dumps({"tag": tag, "base": base, "throttle": throttle, "loadS": round(load_s, 2), **data}, ensure_ascii=False), flush=True)
        ctx.close()
    finally:
        browser.close()


def main():
    modes = [
        ("dev@6", "http://127.0.0.1:5173", 6),
        ("prod@6-r1", "http://127.0.0.1:5190", 6),
        ("prod@6-r2", "http://127.0.0.1:5190", 6),
        ("prod@6-r3", "http://127.0.0.1:5190", 6),
        ("prod@1", "http://127.0.0.1:5190", 1),
        ("dev@1", "http://127.0.0.1:5173", 1),
    ]
    with sync_playwright() as pw:
        for tag, base, rate in modes:
            try:
                run_once(pw, base, rate, tag=tag)
            except Exception as exc:  # noqa: BLE001
                print(json.dumps({"tag": tag, "error": repr(exc)}), flush=True)
                time.sleep(1)


if __name__ == "__main__":
    main()
