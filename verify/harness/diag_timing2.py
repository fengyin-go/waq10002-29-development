#!/usr/bin/env python3
"""精细诊断：点击事件处理耗时 vs 探针定时器增量；对比有无 8000 条大档。"""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixtures import build_archive  # noqa: E402

CHROMIUM = "/usr/bin/chromium"

PROBE = r"""
(() => {
  window.__d2 = { perf: null, events: [], longtasks: [] };
  try {
    const po = new PerformanceObserver((list) => {
      for (const e of list.getEntries()) {
        if (e.entryType === 'event') window.__d2.events.push({
          name: e.name,
          procStart: Math.round((e.processingStart - (window.__d2.t0 || 0)) * 100) / 100,
          procEnd: Math.round((e.processingEnd - (window.__d2.t0 || 0)) * 100) / 100,
          dur: Math.round(e.duration * 100) / 100,
        });
        if (e.entryType === 'longtask') window.__d2.longtasks.push({
          at: Math.round((e.startTime - (window.__d2.t0 || 0)) * 100) / 100,
          dur: Math.round(e.duration * 100) / 100,
        });
      }
    });
    po.observe({ entryTypes: ['event', 'longtask'] });
  } catch (e) {}
  let active = null;
  const nst = window.setTimeout.bind(window);
  window.setTimeout = function (handler, timeout, ...rest) {
    const scheduledAt = performance.now();
    const wrapped = function (...args) {
      if (active && active.firstStart === null && scheduledAt >= active.t0 - 1) {
        active.firstStart = performance.now();
        window.__d2.perf = { deltaMs: Math.round((active.firstStart - active.t0) * 1000) / 1000 };
      }
      return typeof handler === 'function' ? handler.apply(this, args) : eval(handler);
    };
    return nst(wrapped, timeout, ...rest);
  };
  document.addEventListener('click', (ev) => {
    const btn = ev.target && ev.target.closest ? ev.target.closest('[data-testid="batch-register-btn"]') : null;
    if (!btn) return;
    const t0 = performance.now();
    window.__d2.t0 = t0;
    active = { t0, firstStart: null };
    window.__d2.perf = null;
    window.setTimeout(() => {
      if (window.__d2.perf === null) window.__d2.perf = { deltaMs: Math.round((performance.now() - t0) * 1000) / 1000, sentinel: true };
    }, 0);
  }, true);
})();
"""


def run(pw, base, throttle, archive_obj, tag):
    seed = "try{localStorage.setItem('pipeline-patrol:entries'," + json.dumps(json.dumps(archive_obj, ensure_ascii=False)) + ");}catch(e){window.__seedError=String(e);}"
    browser = pw.chromium.launch(executable_path=CHROMIUM, headless=True,
                                  args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"])
    try:
        ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
        ctx.add_init_script(PROBE + "\n" + seed)
        page = ctx.new_page()
        cdp = ctx.new_cdp_session(page)
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": throttle})
        page.goto(base + "/patrol", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_selector('[data-testid="batch-register-btn"]', timeout=60000)
        page.check('[data-testid="route-select-RT-B051"]')
        page.check('[data-testid="route-select-RT-B052"]')
        page.wait_for_function("() => document.querySelector('[data-testid=batch-selected-count]').textContent.includes('2')")
        page.evaluate("() => { window.__d2.perf = null; }")
        page.click('[data-testid="batch-register-btn"]', timeout=15000)
        page.wait_for_function("() => window.__d2.perf !== null", timeout=20000)
        page.wait_for_timeout(500)
        data = page.evaluate("() => window.__d2")
        print(json.dumps({"tag": tag, "perf": data.get("perf"),
                          "clickEvents": [e for e in data.get("events", []) if e["name"] == "click"],
                          "longtasksAroundClick": [lt for lt in data.get("longtasks", []) if -50 < lt["at"] < 2000],
                          "seedError": None}, ensure_ascii=False), flush=True)
        ctx.close()
    finally:
        browser.close()


def main():
    full = build_archive("adopt", "DIAG")
    empty = {"patrol": full["patrol"], "corridorReport": full["corridorReport"],
             "patrolBatch": [], "patrolTodo": [], "patrolCoverage": [],
             "patrolState": full["patrolState"], "pigging": []}
    with sync_playwright() as pw:
        run(pw, "http://127.0.0.1:5173", 6, full, "dev@6-full8000")
        run(pw, "http://127.0.0.1:5173", 6, empty, "dev@6-emptyPig")
        run(pw, "http://127.0.0.1:5190", 6, full, "prod@6-full8000")
        run(pw, "http://127.0.0.1:5190", 6, empty, "prod@6-emptyPig")


if __name__ == "__main__":
    main()
