import json, time
from playwright.sync_api import sync_playwright

CHROMIUM = "/usr/bin/chromium"

def pig_rows(n=8000):
    rows = []
    for i in range(1, n+1):
        rows.append({
            "id": i, "status": ["草稿","待确认","已确认"][i%3], "pending": i%3!=2, "abnormal": False,
            "清管器编号": f"PIG-ARCH-{i:06d}", "收发站名称": f"清管归档站-{i%40}",
            "运行时刻": f"2026-11-{(i%28)+1:02d} 08:{i%60:02d}", "登记编号": f"PIG-ARCH-{i:06d}",
            "负责人": f"清管班长-{i%12}", "生效版本": "V1", "附注": f"与本批巡检无关的清管归档记录 {i}",
        })
    return rows

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=CHROMIUM, args=["--no-sandbox","--disable-dev-shm-usage"])
    ctx = browser.new_context()
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": 6})
    page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
    blob = json.dumps({"pigging": pig_rows()})
    print("blob KB:", len(blob.encode())//1024)
    page.evaluate("(b) => localStorage.setItem('bench', b)", blob)
    # measure parse
    t = time.perf_counter()
    page.evaluate("() => JSON.parse(localStorage.getItem('bench'))")
    print("parse ms(throttled):", round((time.perf_counter()-t)*1000,2))
    # measure stringify+setItem of full map including big slice (simulate combined save)
    res = page.evaluate("""() => {
      const data = JSON.parse(localStorage.getItem('bench'));
      const out = [];
      for (let k=0;k<5;k++){
        const t0 = performance.now();
        const s = JSON.stringify(data);
        localStorage.setItem('bench2', s);
        out.push(+(performance.now()-t0).toFixed(2));
      }
      return out;
    }""")
    print("combined stringify+setItem ms x5 (throttled):", res)
    # measure small slice write
    res2 = page.evaluate("""() => {
      const out=[];
      for (let k=0;k<5;k++){
        const t0=performance.now();
        localStorage.setItem('small', JSON.stringify({todo:[{a:k}]}));
        out.push(+(performance.now()-t0).toFixed(2));
      }
      return out;
    }""")
    print("small slice setItem ms x5:", res2)
    browser.close()
