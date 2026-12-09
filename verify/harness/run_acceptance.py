#!/usr/bin/env python3
"""巡检路线批量登记廊道待办 —— 端到端验收运行器。

演练内容（对应任务书）：
1. 生成/复用四份合成本地试验档（三份 perf 档各含 8000 条无关清管归档 + 一份严格分支档）。
2. Chromium 中经 CDP 把 CPU 调到原速度 1/6（rate=6），从三份独立试验档分别打开 /patrol。
3. 每份真实勾选 RT-B051/RT-B052 并实点一次「批量登记廊道待办」，
   计时口径：点击捕获时刻 -> 点击后首个定时任务回调开始（页内探针），取三个读数中位数，阈值 50ms。
4. 重开页面后按原号核对待办，并在清管记录页核对 8000 条归档与首尾原号。
5. 主场景（采用本批甲 T01 公共段）：查看原批、台账核对甲上报均不自动确认乙；
   乙在原路线点「确认记录」成功，原单/覆盖依据可见甲方上报号 CR-T01-RT-B051-S-X 与自有 S-B 上报号；
   重开后证据仍在；甲路线用自有上报确认。
6. 严格分支：缺甲 T01 S-X 时首次确认被拦下并说明 S-X 未办理、T02 不能顶替；
   乙经待办「办理上报」补齐后从同一原路线再次确认成功，且不采用 T02。

产出：results/acceptance-report.json、results/acceptance-report.md、results/shots/*.png。
退出码 0 表示全部断言与性能门槛通过。
"""
from __future__ import annotations

import json
import os
import signal
import statistics
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixtures import write_fixtures  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

VERIFY_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = Path("/workspace/frontend")
FIXTURE_DIR = VERIFY_DIR / "fixtures"
RESULT_DIR = VERIFY_DIR / "results"
SHOT_DIR = RESULT_DIR / "shots"
CHROMIUM = "/usr/bin/chromium"
PORT = int(os.environ.get("VERIFY_PORT", "5180"))
BASE_URL = f"http://127.0.0.1:{PORT}"
CPU_RATE = 6
MEDIAN_LIMIT_MS = 50.0

PROBE_JS = r"""
(() => {
  if (window.__batchProbeInstalled) return;
  window.__batchProbeInstalled = true;
  window.__batchPerf = null;
  let active = null;
  const nativeSetTimeout = window.setTimeout.bind(window);
  const nativeSetInterval = window.setInterval.bind(window);
  function wrapTimer(native, kind) {
    return function (handler, timeout, ...rest) {
      const scheduledAt = performance.now();
      const wrapped = function (...args) {
        if (active && active.firstStart === null && scheduledAt >= active.t0 - 1) {
          active.firstStart = performance.now();
          const delta = Math.round((active.firstStart - active.t0) * 1000) / 1000;
          window.__batchPerf = { deltaMs: delta, kind: kind, delay: Number(timeout) || 0 };
        }
        if (typeof handler === 'function') return handler.apply(this, args);
        return eval(handler);
      };
      return native(wrapped, timeout, ...rest);
    };
  }
  window.setTimeout = wrapTimer(nativeSetTimeout, 'setTimeout');
  window.setInterval = wrapTimer(nativeSetInterval, 'setInterval');
  document.addEventListener('click', (event) => {
    const target = event.target;
    const btn = target && target.closest ? target.closest('[data-testid="batch-register-btn"]') : null;
    if (!btn) return;
    const t0 = performance.now();
    active = { t0, firstStart: null };
    window.__batchPerf = null;
    // 哨兵：应用点击路径不排定时任务时，保证仍可测得「点击后首个定时任务开始」。
    window.setTimeout(() => {
      if (window.__batchPerf === null) {
        window.__batchPerf = {
          deltaMs: Math.round((performance.now() - t0) * 1000) / 1000,
          kind: 'sentinel',
          delay: 0,
        };
      }
    }, 0);
  }, true);
})();
"""

STORAGE_SNAPSHOT_JS = r"""
() => {
  const get = (k) => { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch (e) { return null; } };
  const batches = get('pipeline-patrol:slice:patrolBatch') || [];
  const todos = get('pipeline-patrol:slice:patrolTodo') || [];
  const coverage = get('pipeline-patrol:slice:patrolCoverage') || [];
  const reportsSlice = get('pipeline-patrol:slice:corridorReport');
  const reportSliceNos = Array.isArray(reportsSlice) ? reportsSlice.map((r) => r.reportNo) : null;
  const legacy = get('pipeline-patrol:entries') || {};
  const pigs = legacy.pigging || [];
  const patrolSlice = get('pipeline-patrol:slice:patrol');
  return {
    seedError: window.__seedError || null,
    batchCount: batches.length,
    batch: batches[0] || null,
    todoCount: todos.length,
    todoKeys: todos.map((t) => `${t.period}|${t.routeNo}|${t.corridorNo}`).sort(),
    todoStatuses: [...new Set(todos.map((t) => t.status))],
    coverageCount: coverage.length,
    coverage: coverage,
    reportsInSlice: Array.isArray(reportsSlice) ? reportsSlice.length : null,
    reportSliceNos: reportSliceNos,
    legacyReportCount: (legacy.corridorReport || []).length,
    pigCount: pigs.length,
    pigFirst: pigs[0] ? pigs[0]['登记编号'] : null,
    pigLast: pigs[pigs.length - 1] ? pigs[pigs.length - 1]['登记编号'] : null,
    pigAllCanonical: pigs.length === 8000 && pigs.every((r, i) => r['登记编号'] === `PIG-ARCH-${String(i + 1).padStart(6, '0')}`),
    patrolStatuses: (patrolSlice || legacy.patrol || []).map((r) => `${r['登记编号']}:${r.status}`),
  };
}
"""


class CheckBook:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.checks.append({"name": name, "ok": bool(ok), "detail": str(detail)[:600]})
        flag = "PASS" if ok else "FAIL"
        print(f"[{flag}] {name}" + (f" — {detail[:240]}" if detail and not ok else ""), flush=True)
        return bool(ok)

    @property
    def all_ok(self) -> bool:
        return all(item["ok"] for item in self.checks)


def wait_server(timeout_s: int = 90) -> subprocess.Popen:
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    log = open(RESULT_DIR / "vite-acceptance.log", "wb")
    proc = subprocess.Popen(
        ["npm", "run", "dev", "--", "--port", str(PORT), "--strictPort"],
        cwd=str(FRONTEND_DIR),
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    deadline = time.time() + timeout_s
    last_error = ""
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"vite 提前退出，code={proc.returncode}，见 {RESULT_DIR/'vite-acceptance.log'}")
        try:
            with urllib.request.urlopen(BASE_URL + "/", timeout=3) as resp:
                if resp.status == 200:
                    print(f"dev server ready at {BASE_URL}", flush=True)
                    return proc
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
            time.sleep(0.5)
    raise RuntimeError(f"dev server 未在 {timeout_s}s 内就绪：{last_error}")


def stop_server(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except Exception:  # noqa: BLE001
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            pass
    try:
        proc.wait(timeout=10)
    except Exception:  # noqa: BLE001
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:  # noqa: BLE001
            pass


def open_archive_context(browser, archive_path: Path, throttle: int = CPU_RATE):
    archive_text = archive_path.read_text(encoding="utf-8")
    seed_js = (
        "try { localStorage.setItem('pipeline-patrol:entries', "
        + json.dumps(archive_text)
        + "); } catch (e) { window.__seedError = String(e); }"
    )
    context = browser.new_context(viewport={"width": 1440, "height": 1000})
    context.add_init_script(PROBE_JS + "\n" + seed_js)
    page = context.new_page()
    cdp = context.new_cdp_session(page)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": throttle})
    page.goto(BASE_URL + "/patrol", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_selector('[data-testid="batch-register-btn"]', timeout=60000)
    return context, page


def snapshot(page) -> dict:
    return page.evaluate(STORAGE_SNAPSHOT_JS)


def measured_batch_click(page) -> dict:
    page.evaluate("() => { window.__batchPerf = null; }")
    page.click('[data-testid="batch-register-btn"]', timeout=15000)
    page.wait_for_function("() => window.__batchPerf !== null", timeout=20000)
    return page.evaluate("() => window.__batchPerf")


def reopen_patrol(context, check: CheckBook, tag: str):
    page = context.new_page()
    cdp = context.new_cdp_session(page)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": CPU_RATE})
    page.goto(BASE_URL + "/patrol", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_selector('[data-testid="batch-register-btn"]', timeout=60000)
    page.wait_for_selector('[data-testid="todo-table"] tbody tr', timeout=15000)
    row_count = page.locator('[data-testid^="todo-row-"]').count()
    check.check(f"{tag}: 重开后待办行仍为 4 条", row_count == 4, f"rows={row_count}")
    table_text = page.locator('[data-testid="todo-table"]').inner_text()
    for expected in [
        "TD-T01-RT-B051-S-A",
        "TD-T01-RT-B051-S-X",
        "TD-T01-RT-B052-S-X",
        "TD-T01-RT-B052-S-B",
    ]:
        check.check(f"{tag}: 重开后按原号核对待办 {expected}", expected in table_text, table_text[:300])
    snap = snapshot(page)
    check.check(f"{tag}: 重开后分片待办仍为 4 条且状态待办理",
                snap["todoCount"] == 4 and snap["todoStatuses"] == ["待办理"],
                json.dumps({"n": snap["todoCount"], "st": snap["todoStatuses"]}, ensure_ascii=False))
    return page


def verify_pigging(page, check: CheckBook, tag: str) -> None:
    page.goto(BASE_URL + "/pigging", wait_until="domcontentloaded", timeout=60000)
    # 首次进入会渲染全部 8000 行；等最后一行出现即代表台账数据完整加载。
    page.wait_for_selector('[data-testid="row-8000"]', timeout=120000)
    footer = page.locator("footer.page-foot").inner_text()
    check.check(f"{tag}: 清管台账 UI 总数为 8000", "共 8000" in footer, footer.replace("\n", " | ")[:200])
    for number, row_testid in [("PIG-ARCH-000001", "row-1"), ("PIG-ARCH-008000", "row-8000")]:
        page.fill('[data-testid="filter-清管器编号"]', number)
        page.click('[data-testid="query"]')
        page.wait_for_selector(f'[data-testid="{row_testid}"]', timeout=20000)
        text = page.locator(f'[data-testid="{row_testid}"]').inner_text()
        check.check(f"{tag}: 按原号检索清管归档 {number}", number in text, text[:160])
    # 存储层全量原号连续性核对（在 patrol 页注入的整档仍在）。
    snap = page.evaluate(STORAGE_SNAPSHOT_JS)
    check.check(
        f"{tag}: localStorage 清管归档 8000 条且原号连续",
        snap["pigCount"] == 8000 and snap["pigAllCanonical"],
        f"count={snap['pigCount']} first={snap['pigFirst']} last={snap['pigLast']} canonical={snap['pigAllCanonical']}",
    )


def run_perf_archive(browser, index: int, check: CheckBook, readings: list[float]):
    tag = f"PERF-{index}"
    archive = FIXTURE_DIR / f"archive-perf-{index}.json"
    context, page = open_archive_context(browser, archive)
    try:
        page.wait_for_selector('[data-testid="route-select-RT-B051"]', timeout=15000)
        page.wait_for_selector('[data-testid="route-select-RT-B052"]', timeout=15000)
        period_value = page.input_value('[data-testid="batch-period"]')
        check.check(f"{tag}: 时段输入默认为 T01（来自试验档）", period_value == "T01", period_value)

        page.check('[data-testid="route-select-RT-B051"]')
        page.check('[data-testid="route-select-RT-B052"]')
        page.wait_for_function(
            "() => document.querySelector('[data-testid=batch-selected-count]').textContent.includes('2')",
            timeout=10000,
        )
        check.check(f"{tag}: 勾选两条原路线后计数为 2",
                    "已选 2 条原路线" in page.text_content('[data-testid="batch-selected-count"]'))

        perf = measured_batch_click(page)
        delta = float(perf["deltaMs"])
        readings.append(delta)
        print(f"[{tag}] 点击->首个定时任务开始 = {delta:.3f} ms (probe={perf.get('kind')})", flush=True)
        check.check(f"{tag}: 计时读数为正数且可解析", delta > 0, json.dumps(perf))

        message = page.text_content('[data-testid="batch-message"]') or ""
        check.check(f"{tag}: 批量登记成功回执含 2 路线/4 待办/批次号",
                    "已为 2 条原路线" in message and "4 条廊道待办" in message and "PB-T01-001" in message,
                    message[:300])

        snap = snapshot(page)
        check.check(f"{tag}: 注入无种子错误", not snap["seedError"], str(snap["seedError"]))
        check.check(f"{tag}: 只生成 1 个原批且签名覆盖两路线",
                    snap["batchCount"] == 1 and snap["batch"] and snap["batch"]["batchNo"] == "PB-T01-001"
                    and json.loads(snap["batch"]["routeNosJson"]) == ["RT-B051", "RT-B052"],
                    json.dumps(snap["batch"], ensure_ascii=False)[:400])
        expected_keys = [
            "T01|RT-B051|S-A",
            "T01|RT-B051|S-X",
            "T01|RT-B052|S-B",
            "T01|RT-B052|S-X",
        ]
        check.check(f"{tag}: 一次生成 4 条各自时段待办且原号键齐全",
                    snap["todoCount"] == 4 and snap["todoKeys"] == sorted(expected_keys),
                    json.dumps(snap["todoKeys"], ensure_ascii=False))
        check.check(f"{tag}: 待办状态均为待办理（登记不等于上报）",
                    snap["todoStatuses"] == ["待办理"], str(snap["todoStatuses"]))
        check.check(f"{tag}: 8000 条清管归档未被批量流程改动",
                    snap["pigCount"] == 8000 and snap["pigFirst"] == "PIG-ARCH-000001"
                    and snap["pigLast"] == "PIG-ARCH-008000",
                    f"{snap['pigCount']} {snap['pigFirst']}..{snap['pigLast']}")
        page.screenshot(path=str(SHOT_DIR / f"{tag}-1-batch.png"), full_page=True)

        if index == 1:
            # 重复提交：同样勾选状态再实点一次，只生效一次。
            page.click('[data-testid="batch-register-btn"]', timeout=15000)
            page.wait_for_function(
                "() => { const el=document.querySelector('[data-testid=batch-message]'); return el && el.textContent.includes('重复提交'); }",
                timeout=10000,
            )
            dup_message = page.text_content('[data-testid="batch-message"]') or ""
            check.check("DUP: 重复提交回执说明只生效一次", "重复提交只生效一次" in dup_message, dup_message[:300])
            snap2 = snapshot(page)
            check.check("DUP: 重复提交后仍只有 1 个原批、4 条待办",
                        snap2["batchCount"] == 1 and snap2["todoCount"] == 4,
                        f"batches={snap2['batchCount']} todos={snap2['todoCount']}")
            page.screenshot(path=str(SHOT_DIR / f"{tag}-2-duplicate.png"), full_page=True)

        # 重开（新页面/新文档，同一独立试验档存储）后按原号核对。
        page.close()
        page = reopen_patrol(context, check, tag)
        page.screenshot(path=str(SHOT_DIR / f"{tag}-3-reopen-todos.png"), full_page=True)

        # 清管归档数量与原号核对（UI + 存储）。
        verify_pigging(page, check, tag)
        page.screenshot(path=str(SHOT_DIR / f"{tag}-4-pigging.png"), full_page=True)
        return context, page
    except Exception:
        try:
            page.screenshot(path=str(SHOT_DIR / f"{tag}-error.png"), full_page=True)
        except Exception:  # noqa: BLE001
            pass
        raise


def functional_adopt(browser, context, page, check: CheckBook) -> None:
    tag = "ADOPT"
    page.goto(BASE_URL + "/patrol", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_selector('[data-testid="batch-register-btn"]', timeout=60000)
    page.wait_for_selector('[data-testid="row-2"]', timeout=15000)

    # --- 约束 1：查看原批不会自动确认乙 ---
    page.click('[data-testid="batch-view-PB-T01-001"]')
    page.wait_for_selector('[data-testid="batch-detail-PB-T01-001"]', timeout=10000)
    detail_text = page.locator('[data-testid="batch-detail-PB-T01-001"]').inner_text()
    for todo_no in ["TD-T01-RT-B051-S-A", "TD-T01-RT-B051-S-X", "TD-T01-RT-B052-S-X", "TD-T01-RT-B052-S-B"]:
        check.check(f"{tag}: 原批详情含 {todo_no}", todo_no in detail_text)
    check.check(f"{tag}: 查看原批后乙仍为待确认",
                page.get_attribute('[data-testid="row-2"]', "data-status") == "待确认",
                page.get_attribute('[data-testid="row-2"]', "data-status"))

    # --- 约束 2：实际办理（台账核对确认）甲的 T01 公共段上报，也不自动确认乙 ---
    page.click('[data-testid="report-confirm-CR-T01-RT-B051-S-X"]')
    page.wait_for_function(
        "() => { const row=document.querySelector('[data-testid=report-row-CR-T01-RT-B051-S-X] .badge'); return row && row.textContent.includes('已确认'); }",
        timeout=10000,
    )
    check.check(f"{tag}: 甲的 S-X 上报已在台账核对为已确认", True)
    check.check(f"{tag}: 办理甲上报后乙仍为待确认",
                page.get_attribute('[data-testid="row-2"]', "data-status") == "待确认",
                page.get_attribute('[data-testid="row-2"]', "data-status"))
    check.check(f"{tag}: 办理甲上报后甲也未被自动确认",
                page.get_attribute('[data-testid="row-1"]', "data-status") == "待确认",
                page.get_attribute('[data-testid="row-1"]', "data-status"))

    # --- 乙负责人打开覆盖依据核对：应能看到可采用的甲方 T01 公共结果与自有 S-B ---
    page.click('[data-testid="coverage-RT-B052"]')
    page.wait_for_selector('[data-testid="coverage-modal"]', timeout=10000)
    modal_text = page.locator('[data-testid="coverage-modal"]').inner_text()
    check.check(f"{tag}: 乙覆盖依据弹窗列出 S-X 公共段", "S-X" in modal_text and "公共段" in modal_text)
    check.check(f"{tag}: 乙覆盖依据可见甲方上报号 CR-T01-RT-B051-S-X",
                "CR-T01-RT-B051-S-X" in modal_text and "RT-B051" in modal_text, modal_text[:500])
    check.check(f"{tag}: 乙覆盖依据可见自有独有段 S-B 上报号",
                "S-B" in modal_text and "CR-T01-RT-B052-S-B" in modal_text)
    check.check(f"{tag}: 覆盖弹窗明确不自动确认路线", "不会自动确认路线" in modal_text)
    page.screenshot(path=str(SHOT_DIR / f"{tag}-1-coverage-before.png"), full_page=True)
    page.click('[data-testid="coverage-close"]')
    page.wait_for_selector('[data-testid="coverage-modal"]', state="detached", timeout=10000)

    # --- 乙负责人在原路线 RT-B052 实际点击「确认记录」（采用本批甲公共段结果分支）---
    page.click('[data-testid="action-2-确认记录"]')
    page.wait_for_selector('[data-testid="row-2"][data-status="已确认"]', timeout=15000)
    notice = page.text_content('[data-testid="patrol-confirm-message"]') or ""
    check.check(f"{tag}: 乙原路线确认成功回执含甲方上报号与自有 S-B 号",
                "CR-T01-RT-B051-S-X" in notice and "CR-T01-RT-B052-S-B" in notice, notice[:400])
    snap = snapshot(page)
    yi_cov = [c for c in snap["coverage"] if c.get("routeNo") == "RT-B052" and c.get("period") == "T01"]
    check.check(f"{tag}: 覆盖记录落盘 RT-B052/T01 且留存两个实际上报号",
                len(yi_cov) == 1 and "CR-T01-RT-B051-S-X" in yi_cov[0]["reportNosText"]
                and "CR-T01-RT-B052-S-B" in yi_cov[0]["reportNosText"],
                json.dumps(yi_cov, ensure_ascii=False)[:500])
    check.check(f"{tag}: 原路线行写入采用廊道原号",
                "RT-B052:已确认" in snap["patrolStatuses"], str(snap["patrolStatuses"]))
    page.screenshot(path=str(SHOT_DIR / f"{tag}-2-yi-confirmed.png"), full_page=True)

    # --- 重开后仍能看到实际用到的廊道原号与甲方上报号 ---
    page.close()
    page2 = context.new_page()
    cdp = context.new_cdp_session(page2)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": CPU_RATE})
    page2.goto(BASE_URL + "/patrol", wait_until="domcontentloaded", timeout=60000)
    page2.wait_for_selector('[data-testid="batch-register-btn"]', timeout=60000)
    page2.wait_for_selector('[data-testid="row-2"][data-status="已确认"]', timeout=15000)
    page2.click('[data-testid="coverage-RT-B052"]')
    page2.wait_for_selector('[data-testid="coverage-modal"]', timeout=10000)
    reopened_modal = page2.locator('[data-testid="coverage-modal"]').inner_text()
    check.check(f"{tag}: 重开后乙原单仍能查到甲方上报号与自有段",
                "CR-T01-RT-B051-S-X" in reopened_modal and "CR-T01-RT-B052-S-B" in reopened_modal
                and "S-X" in reopened_modal and "S-B" in reopened_modal,
                reopened_modal[:500])
    page2.screenshot(path=str(SHOT_DIR / f"{tag}-3-reopen-evidence.png"), full_page=True)
    page2.click('[data-testid="coverage-close"]')

    # --- 甲路线用自己的 T01 上报单独确认（独有段 S-A 与公共段 S-X 均为自有）---
    page2.click('[data-testid="action-1-确认记录"]')
    page2.wait_for_selector('[data-testid="row-1"][data-status="已确认"]', timeout=15000)
    jia_notice = page2.text_content('[data-testid="patrol-confirm-message"]') or ""
    check.check(f"{tag}: 甲路线确认成功且使用自有 S-A/S-X 上报号",
                "CR-T01-RT-B051-S-A" in jia_notice and "CR-T01-RT-B051-S-X" in jia_notice,
                jia_notice[:400])
    page2.screenshot(path=str(SHOT_DIR / f"{tag}-4-jia-confirmed.png"), full_page=True)
    return page2


def functional_strict(browser, check: CheckBook) -> None:
    tag = "STRICT"
    archive = FIXTURE_DIR / "archive-strict.json"
    context, page = open_archive_context(browser, archive)
    try:
        page.wait_for_selector('[data-testid="route-select-RT-B051"]', timeout=15000)
        page.check('[data-testid="route-select-RT-B051"]')
        page.check('[data-testid="route-select-RT-B052"]')
        page.wait_for_function(
            "() => document.querySelector('[data-testid=batch-selected-count]').textContent.includes('2')"
        )
        measured_batch_click(page)  # 功能档也真实点一次（不计入性能读数）
        page.wait_for_function(
            "() => { const el=document.querySelector('[data-testid=batch-message]'); return el && el.textContent.includes('4 条廊道待办'); }",
            timeout=15000,
        )

        # 首次确认：自身 S-X（T01）未办理，甲的 T01 公共结果也不存在；T02 不能顶替。
        page.click('[data-testid="action-2-确认记录"]')
        page.wait_for_selector('[data-testid="workbench-error"]', timeout=10000)
        err = page.text_content('[data-testid="workbench-error"]') or ""
        check.check(f"{tag}: 首次确认被拦下并说明 S-X/T01 未办理",
                    "S-X" in err and "T01" in err and ("未办理" in err or "仍待确认" in err), err[:500])
        check.check(f"{tag}: 拦截说明指出 T02 同名结果不能顶替",
                    "CR-T02-RT-B051-S-X" in err and "不能顶替" in err, err[:500])
        check.check(f"{tag}: 乙首次确认后仍为待确认",
                    page.get_attribute('[data-testid="row-2"]', "data-status") == "待确认",
                    page.get_attribute('[data-testid="row-2"]', "data-status"))
        check.check(f"{tag}: 被拦时不写覆盖确认记录", snapshot(page)["coverageCount"] == 0)
        page.screenshot(path=str(SHOT_DIR / f"{tag}-1-blocked.png"), full_page=True)

        # 覆盖弹窗同样标明 S-X 未办理及 T02 干扰项。
        page.click('[data-testid="coverage-RT-B052"]')
        page.wait_for_selector('[data-testid="coverage-modal"]', timeout=10000)
        sx_item = page.locator('[data-testid="coverage-item-S-X"]')
        check.check(f"{tag}: 覆盖弹窗 S-X 标记为未办理",
                    sx_item.get_attribute("data-satisfied") == "false",
                    sx_item.inner_text()[:300])
        check.check(f"{tag}: 覆盖弹窗列出 T02 记录且不计入依据",
                    "CR-T02-RT-B051-S-X" in page.locator('[data-testid="coverage-modal"]').inner_text())
        page.click('[data-testid="coverage-close"]')

        # 乙从自己的 S-X 待办办理上报（对话框预填确定性上报号）。
        sx_todo = page.locator(
            'tr[data-route-no="RT-B052"][data-corridor-no="S-X"] [data-testid^="todo-report-"]'
        )
        sx_todo.click()
        page.wait_for_selector('[data-testid="report-modal"]', timeout=10000)
        prefill_no = page.input_value('[data-testid="report-field-reportNo"]')
        check.check(f"{tag}: 办理上报对话框预填乙 S-X 本时段上报号",
                    prefill_no == "CR-T01-RT-B052-S-X", prefill_no)
        page.click('[data-testid="report-submit"]')
        page.wait_for_selector('[data-testid="report-modal"]', state="detached", timeout=10000)
        panel_msg = page.text_content('[data-testid="panel-message"]') or ""
        check.check(f"{tag}: 乙 S-X 实际上报落入台账",
                    "CR-T01-RT-B052-S-X" in panel_msg and "巡检台账" in panel_msg, panel_msg[:300])
        snap = snapshot(page)
        report_nos = snap["reportSliceNos"] or []
        check.check(f"{tag}: 台账分片含新上报号且保留 T02 干扰记录",
                    "CR-T01-RT-B052-S-X" in report_nos and "CR-T02-RT-B051-S-X" in report_nos,
                    json.dumps(report_nos, ensure_ascii=False))
        page.screenshot(path=str(SHOT_DIR / f"{tag}-2-reported.png"), full_page=True)

        # 从同一原路线继续确认：成功，且采用乙自己的新 S-X 上报 + 自有 S-B。
        page.click('[data-testid="action-2-确认记录"]')
        page.wait_for_selector('[data-testid="row-2"][data-status="已确认"]', timeout=15000)
        notice = page.text_content('[data-testid="patrol-confirm-message"]') or ""
        check.check(f"{tag}: 补办后同一原路线确认成功",
                    "CR-T01-RT-B052-S-X" in notice and "CR-T01-RT-B052-S-B" in notice, notice[:400])
        snap = snapshot(page)
        yi_cov = [c for c in snap["coverage"] if c.get("routeNo") == "RT-B052"][-1]
        items = json.loads(yi_cov["itemsJson"])
        sx = next(i for i in items if i["corridorNo"] == "S-X")
        check.check(f"{tag}: 最终 S-X 采用乙本路线新上报而非 T02/甲结果",
                    sx["reportNo"] == "CR-T01-RT-B052-S-X" and sx["basis"] == "本路线在本时段实际上报",
                    json.dumps(sx, ensure_ascii=False)[:300])
        check.check(f"{tag}: 覆盖证据不含任何 T02 上报号", "CR-T02" not in yi_cov["reportNosText"],
                    yi_cov["reportNosText"])
        page.screenshot(path=str(SHOT_DIR / f"{tag}-3-confirmed.png"), full_page=True)

        # 重开持久化。
        page.close()
        page2 = context.new_page()
        cdp = context.new_cdp_session(page2)
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": CPU_RATE})
        page2.goto(BASE_URL + "/patrol", wait_until="domcontentloaded", timeout=60000)
        page2.wait_for_selector('[data-testid="row-2"][data-status="已确认"]', timeout=15000)
        page2.click('[data-testid="coverage-RT-B052"]')
        page2.wait_for_selector('[data-testid="coverage-modal"]', timeout=10000)
        text = page2.locator('[data-testid="coverage-modal"]').inner_text()
        check.check(f"{tag}: 重开后严格分支证据仍在且无 T02",
                    "CR-T01-RT-B052-S-X" in text and "CR-T01-RT-B052-S-B" in text and "CR-T02" not in text)
        page2.screenshot(path=str(SHOT_DIR / f"{tag}-4-reopen.png"), full_page=True)
    finally:
        context.close()


def write_reports(check: CheckBook, readings: list[float], median_ms: float, perf_pass: bool) -> None:
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "generatedAt": datetime.now().isoformat(timespec="seconds"),
        "baseUrl": BASE_URL,
        "server": "vite dev (npm run dev) on port 5180",
        "chromium": CHROMIUM,
        "cpuThrottlingRate": CPU_RATE,
        "methodology": "三份独立试验档分别由三个独立 Chromium 进程打开；每档真实勾选 RT-B051/RT-B052 并实点一次批量登记；计时为点击捕获时刻到点击后首个定时任务回调开始（页内探针），单位 ms；中位数门槛 50ms",
        "readingsMs": [round(v, 3) for v in readings],
        "readingsByArchive": {f"archive-perf-{i}": (round(readings[i - 1], 3) if i - 1 < len(readings) else None) for i in (1, 2, 3)},
        "medianMs": round(median_ms, 3),
        "medianLimitMs": MEDIAN_LIMIT_MS,
        "performancePass": perf_pass,
        "allChecksPass": check.all_ok and perf_pass and len(readings) == 3,
        "checks": check.checks,
    }
    (RESULT_DIR / "acceptance-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# 巡检路线批量登记廊道待办 —— 验收报告",
        "",
        f"- 生成时间：{report['generatedAt']}",
        f"- 环境：Chromium（{CHROMIUM}），{report['server']}；CDP CPU 限流 rate={CPU_RATE}（原速度 1/{CPU_RATE}）",
        f"- 口径：{report['methodology']}",
        f"- 三次读数（ms，按 archive-perf-1/2/3）：{', '.join(f'{v:.3f}' for v in readings)}",
        f"- **中位数：{median_ms:.3f} ms（门槛 ≤ {MEDIAN_LIMIT_MS:.0f} ms）→ {'通过' if perf_pass else '未通过'}**",
        f"- 业务断言：{sum(1 for c in check.checks if c['ok'])}/{len(check.checks)} 通过",
        "",
        "## 断言明细",
        "",
        "| 结果 | 断言 | 细节 |",
        "| --- | --- | --- |",
    ]
    for item in check.checks:
        detail = (item["detail"] or "").replace("|", "\\|").replace("\n", " ")[:180]
        lines.append(f"| {'✅' if item['ok'] else '❌'} | {item['name']} | {detail} |")
    (RESULT_DIR / "acceptance-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n报告已写入 {RESULT_DIR/'acceptance-report.md'}", flush=True)


def register_batch_via_ui(page, check: CheckBook, tag: str) -> None:
    """在当前 /patrol 页面勾选两条原路线并实点一次批量登记（功能阶段用，不计性能读数）。"""
    page.wait_for_selector('[data-testid="route-select-RT-B051"]', timeout=15000)
    page.wait_for_selector('[data-testid="route-select-RT-B052"]', timeout=15000)
    page.check('[data-testid="route-select-RT-B051"]')
    page.check('[data-testid="route-select-RT-B052"]')
    page.wait_for_function(
        "() => document.querySelector('[data-testid=batch-selected-count]').textContent.includes('2')",
        timeout=10000,
    )
    page.click('[data-testid="batch-register-btn"]', timeout=15000)
    page.wait_for_function(
        "() => { const el=document.querySelector('[data-testid=batch-message]'); return el && el.textContent.includes('4 条廊道待办'); }",
        timeout=15000,
    )
    check.check(f"{tag}: 功能阶段批量登记成功",
                "PB-T01-001" in (page.text_content('[data-testid="batch-message"]') or ""))


def run_adopt_phase(check: CheckBook) -> None:
    """主业务采用分支：独立浏览器 + archive-perf-1，自带批量登记，跑完整乙/甲确认链路。"""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=CHROMIUM, headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        )
        context = None
        try:
            context, page = open_archive_context(browser, FIXTURE_DIR / "archive-perf-1.json")
            register_batch_via_ui(page, check, "ADOPT-SETUP")
            functional_adopt(browser, context, page, check)
        except Exception as exc:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            check.check("ADOPT: 主业务分支运行无异常", False, repr(exc))
        finally:
            if context is not None:
                try:
                    context.close()
                except Exception:  # noqa: BLE001
                    pass
            browser.close()


def run_strict_phase(check: CheckBook) -> None:
    """严格分支：独立浏览器 + archive-strict。"""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=CHROMIUM, headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        )
        try:
            functional_strict(browser, check)
        except Exception as exc:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            check.check("STRICT: 严格分支运行无异常", False, repr(exc))
        finally:
            browser.close()


def main() -> int:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    write_fixtures()
    server_proc = wait_server()
    check = CheckBook()
    readings: list[float] = []
    perf_fatal: list[str] = []
    try:
        # 性能演练：三份独立试验档 => 三个独立 Chromium 进程，各自只实点一次批量登记。
        for index in (1, 2, 3):
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(
                        executable_path=CHROMIUM,
                        headless=True,
                        args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
                    )
                    context = None
                    try:
                        context, _page = run_perf_archive(browser, index, check, readings)
                    finally:
                        if context is not None:
                            try:
                                context.close()
                            except Exception:  # noqa: BLE001
                                pass
                        browser.close()
            except Exception as exc:  # noqa: BLE001
                import traceback

                traceback.print_exc()
                perf_fatal.append(f"PERF-{index}: {exc!r}")
                check.check(f"PERF-{index}: 独立档演练无异常", False, repr(exc))

        # 两条业务分支各自独立浏览器复跑完整链路。
        run_adopt_phase(check)
        run_strict_phase(check)
    finally:
        stop_server(server_proc)

    check.check("性能三档演练无致命异常", not perf_fatal, "; ".join(perf_fatal))
    median_ms = statistics.median(readings) if readings else float("inf")
    perf_pass = len(readings) == 3 and median_ms <= MEDIAN_LIMIT_MS
    write_reports(check, readings, median_ms, perf_pass)

    print("\n================ 总结 ================", flush=True)
    print(f"读数(ms): {[round(v, 3) for v in readings]}", flush=True)
    print(f"中位数: {median_ms:.3f} ms / 门槛 {MEDIAN_LIMIT_MS} -> {'PASS' if perf_pass else 'FAIL'}", flush=True)
    failed = [c for c in check.checks if not c["ok"]]
    print(f"业务断言: {len(check.checks) - len(failed)}/{len(check.checks)} 通过", flush=True)
    for item in failed:
        print(f"  FAIL: {item['name']} — {item['detail'][:200]}", flush=True)
    return 0 if (perf_pass and check.all_ok) else 1


if __name__ == "__main__":
    sys.exit(main())
