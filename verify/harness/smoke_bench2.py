import json
from playwright.sync_api import sync_playwright

CHROMIUM = "/usr/bin/chromium"

def pig_rows(n=8000):
    rows = []
    for i in range(1, n+1):
        no = f"PIG-ARCH-{i:06d}"
        rows.append({
            "id": i, "status": "已确认", "pending": False, "abnormal": False,
            "清管器编号": no, "收发站名称": f"归档站-{i%40:02d}",
            "运行时刻": f"2026-11-{(i%28)+1:02d} 08:{i%60:02d}", "登记编号": no,
            "负责人": f"班长{i%12:02d}", "生效版本": "V1", "附注": "",
        })
    return rows

archive = {k: [] for k in ["segment","patrol","finding","leak","pressure","corrosion","repair","cathodic","valve","marker","crossing","rightofway","coating","pigging","drill","permit","contractor","turnover"]}
archive["pigging"] = pig_rows()
blob = json.dumps(archive, ensure_ascii=False)
print("archive blob KB:", len(blob.encode('utf-8'))//1024)

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=CHROMIUM, args=["--no-sandbox","--disable-dev-shm-usage"])
    ctx = browser.new_context()
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": 6})
    page.goto("http://127.0.0.1:5173/", wait_until="domcontentloaded")
    page.evaluate("(b) => localStorage.setItem('pipeline-patrol:entries', b)", blob)
    # in-page measurements only (no big return values)
    stats = page.evaluate("""() => {
      const out = {parse:[], combinedSave:[], sliceSave:[], probeClick:null};
      const raw = localStorage.getItem('pipeline-patrol:entries');
      for (let i=0;i<5;i++){ const t=performance.now(); JSON.parse(raw); out.parse.push(+(performance.now()-t).toFixed(2)); }
      let data = JSON.parse(raw);
      data.patrolTodo = [{id:1,todoNo:'T1'}];
      for (let i=0;i<5;i++){ const t=performance.now(); const s=JSON.stringify(data); localStorage.setItem('pipeline-patrol:entries', s); out.combinedSave.push(+(performance.now()-t).toFixed(2)); }
      for (let i=0;i<5;i++){ const t=performance.now(); localStorage.setItem('pipeline-patrol:slice:patrolTodo', JSON.stringify([{id:i}])); out.sliceSave.push(+(performance.now()-t).toFixed(2)); }
      // click->first timer probe pattern on a real button that does combined save
      const btn = document.createElement('button'); btn.id='bench-btn'; document.body.appendChild(btn);
      let t0;
      document.addEventListener('click', (e)=>{ if(e.target.id==='bench-btn'){ t0=performance.now(); setTimeout(()=>{ window.__probeDelta = +(performance.now()-t0).toFixed(2); },0); } }, true);
      btn.addEventListener('click', ()=>{ const d=JSON.parse(localStorage.getItem('pipeline-patrol:entries')); d.patrolTodo=[{id:9}]; localStorage.setItem('pipeline-patrol:entries', JSON.stringify(d)); });
      btn.click();
      return new Promise(res=> setTimeout(()=>res(out), 300));
    }""")
    print("parse ms:", stats["parse"])
    print("combined stringify+setItem ms:", stats["combinedSave"])
    print("small slice setItem ms:", stats["sliceSave"])
    print("synthetic click->timer delta ms (same task, combined save):", page.evaluate("() => window.__probeDelta"))
    browser.close()
