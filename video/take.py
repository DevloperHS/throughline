"""Record one live take of the real Throughline UI with Playwright (Edge), driven by real clicks and typing.

Writes OUT/take.webm, OUT/events.json (wall-clock marks relative to the video start, wait spans,
element boxes for the motion graphics) and OUT/brief.md (the real downloaded brief).

    python video/take.py --base http://127.0.0.1:8791 --ws final_take --out build/take1 --paste .cache/demo/paste.txt

Only the page viewport is recorded (no browser chrome, no URL bar, no tabs). The page is shown at
135 percent through CSS zoom so the 1920x918 capture stays sharp and readable.
"""

from __future__ import annotations

import argparse
import json
import math
import pathlib
import random
import time

from playwright.sync_api import sync_playwright

Z = 1.35
VW, VH = 1920, 918

URLS = [
    "https://techcrunch.com/2023/11/17/sam-altman-is-out-as-openais-ceo/",
    "https://fortune.com/2023/11/18/how-did-openai-fire-sam-altman-greg-brockman-rogue-board/",
    "https://techcrunch.com/2023/11/21/how-the-openai-fiasco-could-bolster-meta-and-the-open-ai-movement/",
]
NYT = "https://www.nytimes.com/2023/11/20/technology/openai-sam-altman-microsoft.html"
FLIP_URL = "https://techcrunch.com/2023/11/18/a-timeline-of-sam-altmans-firing-from-openai-and-the-fallout/"
FLIP_TITLE = "A timeline of Sam Altman's firing from OpenAI, and the fallout"
QUESTION = "Is Sam Altman the CEO of OpenAI?"
OFFTOPIC = "Who won the 2023 Cricket World Cup?"
ASOF = "2023-11-17"

INIT = """
(() => {
  const Z = %(Z)s;
  const css = `
  #fc{position:fixed;z-index:2147483647;pointer-events:none;width:30px;height:30px;border-radius:50%%;
      background:rgba(255,170,30,.28);border:3px solid #fff;box-shadow:0 0 0 2px rgba(10,20,40,.55),0 3px 10px rgba(0,0,0,.45);
      left:-80px;top:-80px;transform:translate(-50%%,-50%%)}
  .fcp{position:fixed;z-index:2147483646;pointer-events:none;width:30px;height:30px;border-radius:50%%;
      border:4px solid rgba(255,170,30,.95);transform:translate(-50%%,-50%%) scale(.6);opacity:1;
      animation:fcp .55s ease-out forwards}
  @keyframes fcp{to{transform:translate(-50%%,-50%%) scale(3.2);opacity:0}}
  html{scroll-behavior:smooth}`;
  const st = document.createElement('style'); st.textContent = css;
  const boot = () => {
    document.documentElement.style.zoom = String(Z);
    document.documentElement.appendChild(st);
    const c = document.createElement('div'); c.id = 'fc'; document.documentElement.appendChild(c);
    const place = (e, el) => { el.style.left = (e.clientX / Z) + 'px'; el.style.top = (e.clientY / Z) + 'px'; };
    addEventListener('mousemove', e => place(e, c), true);
    addEventListener('mousedown', e => {
      const p = document.createElement('div'); p.className = 'fcp'; place(e, p);
      document.documentElement.appendChild(p); setTimeout(() => p.remove(), 700);
    }, true);
  };
  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', boot); else boot();
})();
""" % {"Z": Z}


class Take:
    def __init__(self, page):
        self.pg = page
        self.t0 = time.time()
        self.ev: list[dict] = []
        self.pos = (960.0, 500.0)

    def now(self) -> float:
        return time.time() - self.t0

    def mark(self, name: str, **kw):
        self.ev.append({"name": name, "t": round(self.now(), 3), **kw})
        print(f"[{self.now():7.2f}] {name} {kw if kw else ''}", flush=True)

    def sleep(self, s: float):
        time.sleep(s)

    # --- cursor ---
    def move_xy(self, x: float, y: float, dur: float = 0.7):
        x0, y0 = self.pos
        n = max(8, int(dur * 40))
        # slight arc so the path looks hand-made
        dx, dy = x - x0, y - y0
        nx, ny = -dy, dx
        ln = math.hypot(nx, ny) or 1
        bow = min(60, ln * 0.08) * (1 if random.random() > 0.5 else -1)
        t_start = time.time()
        for i in range(1, n + 1):
            u = i / n
            e = u * u * (3 - 2 * u)
            px = x0 + dx * e + nx / ln * bow * math.sin(math.pi * e)
            py = y0 + dy * e + ny / ln * bow * math.sin(math.pi * e)
            self.pg.mouse.move(px, py)
            wait = t_start + dur * u - time.time()
            if wait > 0:
                time.sleep(wait)
        self.pos = (x, y)

    def box(self, sel: str, nth: int = 0):
        loc = self.pg.locator(sel).nth(nth)
        loc.scroll_into_view_if_needed()
        return loc.bounding_box()

    def move_to(
        self,
        sel: str,
        nth: int = 0,
        dur: float = 0.7,
        dx: float = 0,
        dy: float = 0,
        frac=(0.5, 0.5),
    ):
        b = self.box(sel, nth)
        self.move_xy(b["x"] + b["width"] * frac[0] + dx, b["y"] + b["height"] * frac[1] + dy, dur)
        return b

    def click(self, sel: str, nth: int = 0, dur: float = 0.7, frac=(0.5, 0.5), after: float = 0.45):
        self.move_to(sel, nth, dur, frac=frac)
        self.sleep(0.18)
        self.pg.mouse.down()
        self.sleep(0.07)
        self.pg.mouse.up()
        self.sleep(after)

    def type(self, sel: str, text: str, delay_ms: int = 62, clear: bool = True):
        self.click(sel, after=0.2)
        if clear:
            self.pg.keyboard.press("Control+A")
            self.pg.keyboard.press("Delete")
        self.pg.keyboard.type(text, delay=delay_ms)

    def paste(self, sel: str, text: str):
        """A paste: the text lands at once (what Ctrl+V does)."""
        self.click(sel, after=0.2)
        self.pg.locator(sel).fill(text)
        self.sleep(0.3)

    # --- zoom (in-page transform, sharp) ---
    def zoom_to(self, box, s: float, ms: int = 650):
        pg = self.pg
        if box is None:
            pg.evaluate(
                "([ms]) => {const b=document.body; b.style.transition='transform '+ms+'ms cubic-bezier(.45,0,.2,1)'; b.style.transformOrigin='0 0'; b.style.transform='none'}",
                [ms],
            )
        else:
            cx = box["x"] + box["width"] / 2
            cy = box["y"] + box["height"] / 2
            pg.evaluate(
                """([cx,cy,s,ms,Z,VW,VH]) => {
                  const b=document.body; const sc=window.scrollY, sx=window.scrollX;
                  let tx = VW/2 - s*(cx+sx) + sx, ty = VH/2 - s*(cy+sc) + sc;
                  if (sc===0) { tx = Math.min(0, Math.max(VW - s*VW, tx)); ty = Math.min(0, Math.max(VH - s*VH, ty)); }
                  b.style.transition='transform '+ms+'ms cubic-bezier(.45,0,.2,1)';
                  b.style.transformOrigin='0 0';
                  b.style.transform='translate('+(tx/Z)+'px,'+(ty/Z)+'px) scale('+s+')';
                }""",
                [cx, cy, s, ms, Z, VW, VH],
            )
        self.sleep(ms / 1000 + 0.1)

    def unzoom(self, ms: int = 650):
        self.zoom_to(None, 1, ms)

    def smooth_scroll(self, y: float, wait: float = 0.9):
        self.pg.evaluate("(y)=>window.scrollTo({top:y,behavior:'smooth'})", y)
        self.sleep(wait)

    def scroll_to_el(self, sel: str, nth: int = 0, top_margin: float = 120, wait: float = 0.9):
        y = self.pg.evaluate(
            "([sel,n,m])=>{const e=document.querySelectorAll(sel)[n]; const r=e.getBoundingClientRect(); return Math.max(0, window.scrollY + r.top - m)}",
            [sel, nth, top_margin],
        )
        self.smooth_scroll(y, wait)

    # --- waiting with logged spans ---
    def wait_until(self, name: str, js: str, timeout: float = 240, poll: float = 0.25):
        self.mark(f"wait_start:{name}")
        t = time.time()
        while time.time() - t < timeout:
            try:
                if self.pg.evaluate(js):
                    self.mark(f"wait_end:{name}")
                    return True
            except Exception as e:  # page navigating
                print("poll error", e)
            time.sleep(poll)
        self.mark(f"wait_timeout:{name}")
        return False

    def boxes(self, name: str, sel: str, nth: int = 0):
        try:
            b = self.pg.locator(sel).nth(nth).bounding_box()
        except Exception:
            b = None
        self.mark(f"box:{name}", box=b)
        return b


ROWS_JS = """() => [...document.querySelectorAll('#source-list li')].map(li => ({
  t: (li.querySelector('.t')||{}).textContent||'', chip: (li.querySelector('.chip')||{}).textContent||'', all: li.textContent}))"""


def run(args):
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    paste_text = pathlib.Path(args.paste).read_text(encoding="utf-8").replace("\r\n", "\n").strip()
    random.seed(7)
    with sync_playwright() as p:
        br = p.chromium.launch(channel="msedge", headless=True)
        ctx = br.new_context(
            viewport={"width": VW, "height": VH},
            record_video_dir=str(out / "vid"),
            record_video_size={"width": VW, "height": VH},
            accept_downloads=True,
        )
        ctx.add_init_script(INIT)
        t0 = time.time()
        pg = ctx.new_page()
        T = Take(pg)
        T.t0 = t0
        pg.goto(args.base)
        pg.wait_for_selector(
            "#workspace option[value='%s']" % args.ws, state="attached", timeout=30000
        )
        T.sleep(1.0)
        T.mark("load_done")

        # ---------- B2: add sources ----------
        T.move_to("#workspace", dur=0.9)
        T.sleep(0.3)
        pg.select_option("#workspace", args.ws)
        T.mark("B2_ws_selected")
        T.sleep(4.0)
        T.mark("B2_empty_hold_end")
        T.paste("#add-urls", "\n".join(URLS))
        T.mark("B2_urls_pasted")
        T.sleep(1.2)
        T.boxes("addbtn", "#add-btn")
        T.click("#add-btn", dur=0.6)
        T.mark("B2_add_clicked")
        seen = {}
        t_wait = time.time()
        T.mark("wait_start:add3")
        while time.time() - t_wait < 300:
            rows = pg.evaluate(ROWS_JS)
            for r in rows:
                key = (r["t"][:20], r["chip"])
                if key not in seen:
                    seen[key] = T.now()
                    T.mark("row_chip", title=r["t"][:40], chip=r["chip"])
            if len(rows) >= 3 and all(r["chip"] in ("Ready", "Failed") for r in rows):
                break
            time.sleep(0.2)
        T.mark("wait_end:add3")
        T.sleep(0.8)
        # zoom on the first row's cost line
        T.scroll_to_el("#source-list li", 0, top_margin=300)
        T.boxes("row1", "#source-list li", 0)
        costbox = pg.evaluate(
            """() => { const li=document.querySelector('#source-list li'); const m=[...li.querySelectorAll('.muted')].find(e=>/call/.test(e.textContent)); if(!m) return null; const r=m.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }"""
        )
        T.mark("box:costline", box=costbox)
        if costbox:
            T.zoom_to(costbox, 1.75, 700)
        T.mark("B2_cost_zoom_start")
        T.sleep(0.3)
        T.boxes("costline_z", "#source-list li:first-child .muted:has-text('call')", 0)
        T.sleep(2.7)
        T.mark("B2_cost_zoom_end")
        T.unzoom()
        # a paywalled link
        T.paste("#add-urls", NYT)
        T.click("#add-btn", dur=0.6)
        T.mark("B2_nyt_clicked")
        T.wait_until(
            "nyt",
            "() => [...document.querySelectorAll('#source-list li')].some(li => /nytimes/.test(li.textContent) && /Failed/.test(li.textContent))",
            timeout=60,
        )
        T.sleep(0.5)
        fb = pg.evaluate(
            """() => { const li=[...document.querySelectorAll('#source-list li')].find(li => /nytimes/.test(li.textContent)); if(!li) return null; li.scrollIntoView({block:'center'}); const r=li.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }"""
        )
        T.sleep(0.5)
        fb = pg.evaluate(
            """() => { const li=[...document.querySelectorAll('#source-list li')].find(li => /nytimes/.test(li.textContent)); const r=li.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }"""
        )
        T.mark("box:nytrow", box=fb)
        if fb:
            T.zoom_to(fb, 1.6, 650)
        T.mark("B2_nyt_hold_start")
        T.sleep(0.3)
        T.boxes("nytrow_z", "#source-list li:last-child")
        T.sleep(2.7)
        T.mark("B2_nyt_hold_end")
        T.unzoom()
        T.smooth_scroll(0, 0.8)
        T.mark("B2_end")

        # ---------- B3: ask ----------
        T.type("#question", QUESTION)
        T.mark("B3_typed")
        T.sleep(0.6)
        T.click("#ask-btn", dur=0.6)
        T.mark("B3_ask_clicked")
        T.wait_until("ask1", "() => !!document.querySelector('#card-area .card h2')", timeout=240)
        T.mark("B3_card_shown")
        T.sleep(1.0)
        T.scroll_to_el("#card-area .card", 0, top_margin=110, wait=1.0)
        T.boxes("card1", "#card-area .card")
        T.sleep(1.2)
        T.mark("B3_card_read_start")
        T.boxes("verdict", "#card-area .card .pill.verdict")
        T.boxes("citepill", "#card-area .card .pill.ok")
        T.sleep(2.0)
        T.boxes("sources1", "#card-area .card .sources")
        T.boxes("cost1", "#card-area .card .cost")
        T.mark("B3_card_read_end")
        T.boxes("watchbtn", "#card-area .card button:has-text('Watch this question')")
        T.click("#card-area .card button:has-text('Watch this question')", dur=0.8)
        T.mark("B3_watch_clicked")
        T.wait_until(
            "watch",
            "() => /Watching/.test(document.querySelector('#card-area').textContent)",
            timeout=120,
        )
        T.sleep(1.0)
        T.mark("B3_end")
        T.smooth_scroll(0, 0.6)

        # ---------- B4: the flip ----------
        T.paste("#add-urls", FLIP_URL)
        T.sleep(0.5)
        T.click("#add-btn", dur=0.7)
        T.mark("B4_flipurl_clicked")
        T.wait_until(
            "flipurl",
            "() => [...document.querySelectorAll('#source-list li')].some(li => /timeline/.test(li.textContent) && /Failed/.test(li.textContent))",
            timeout=120,
        )
        T.sleep(0.5)
        T.mark("B4_flipurl_failed")
        fb = pg.evaluate(
            """() => { const li=[...document.querySelectorAll('#source-list li')].find(li => /timeline/.test(li.textContent)); li.scrollIntoView({block:'center'}); const r=li.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }"""
        )
        T.sleep(0.8)
        fb = pg.evaluate(
            """() => { const li=[...document.querySelectorAll('#source-list li')].find(li => /timeline/.test(li.textContent)); const r=li.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }"""
        )
        T.mark("box:fliprow", box=fb)
        T.sleep(1.2)
        # click the row's Paste text instead
        idx = pg.evaluate(
            "() => [...document.querySelectorAll('#source-list li')].findIndex(li => /timeline/.test(li.textContent))"
        )
        T.click(
            f"#source-list li:nth-child({idx + 1}) button:has-text('Paste text instead')", dur=0.8
        )
        T.mark("B4_paste_open")
        T.sleep(0.6)
        T.scroll_to_el("#paste-form", 0, top_margin=130, wait=0.9)
        T.type("#paste-title", FLIP_TITLE, delay_ms=22)
        T.type("#paste-outlet", "TechCrunch", delay_ms=45)
        T.click("#paste-date", after=0.2)
        pg.locator("#paste-date").fill("2023-11-18")
        T.sleep(0.5)
        T.paste("#paste-text", paste_text)
        T.mark("B4_text_pasted")
        T.boxes("pasteform", "#paste-form")
        T.sleep(2.2)
        T.click("#paste-btn", dur=0.8)
        T.mark("B4_text_added_clicked")
        T.wait_until(
            "flipadd",
            "() => { const li=[...document.querySelectorAll('#source-list li')].find(li => /timeline/i.test(li.textContent) && !/Failed/.test(li.textContent)); return !!li && /Ready/.test(li.textContent) }",
            timeout=240,
        )
        T.sleep(1.0)
        T.mark("B4_flip_ready")
        T.smooth_scroll(0, 0.6)
        T.click("#paste-cancel", dur=0.6, after=0.3)
        T.click("#tab-watch", dur=0.8)
        T.sleep(1.0)
        T.mark("B4_watch_tab")
        T.click("#refresh-btn", dur=0.7)
        T.wait_until(
            "estimate",
            "() => { const c=document.querySelector('#refresh-confirm'); return c && !c.hidden && /Refresh now/.test(c.textContent) }",
            timeout=60,
        )
        T.sleep(1.4)
        T.mark("B4_estimate_shown")
        T.click("#refresh-confirm button:has-text('Refresh now')", dur=0.8)
        T.mark("B4_refresh_clicked")
        T.wait_until(
            "refresh",
            "() => { const r=document.querySelector('#refresh-result'); return r && r.querySelector('.watch-item') }",
            timeout=300,
        )
        T.sleep(1.0)
        T.mark("B4_changed_found")
        T.scroll_to_el("#refresh-result .watch-item", 0, top_margin=100, wait=1.1)
        T.mark("B4_hold_start")
        # slow push-in toward the compare block
        T.move_xy(1850, 860, 0.6)
        cb = pg.locator("#refresh-result .watch-item").bounding_box()
        if cb:
            T.zoom_to(cb, 1.08, 3000)
        T.boxes("changed_z", "#refresh-result .watch-item")
        T.boxes("compare_z", "#refresh-result .compare")
        T.boxes("oldpill_z", "#refresh-result .compare .pill.verdict", 0)
        T.boxes("newpill_z", "#refresh-result .compare .pill.verdict", 1)
        T.boxes("causedby_z", "#refresh-result h3")
        T.mark("B4_push_end")
        T.sleep(15.5)
        T.mark("B4_hold_end")
        T.unzoom(500)

        # ---------- B5: brief ----------
        T.scroll_to_el("#watch-list .watch-item", 0, top_margin=100, wait=0.9)
        T.mark("B5_start")
        with pg.expect_download(timeout=60000) as dl:
            T.click("#watch-list .watch-item button:has-text('Export brief')", dur=0.9)
        d = dl.value
        d.save_as(str(out / "brief.md"))
        T.mark("B5_downloaded", fname=d.suggested_filename)
        T.sleep(0.8)
        md = (out / "brief.md").read_text(encoding="utf-8")
        pg.evaluate(
            """([name, md]) => {
              const v=document.createElement('div'); v.id='fileview';
              v.style.cssText='position:fixed;z-index:2147483000;left:6%;right:6%;top:4%;bottom:4%;background:#0f1722;color:#e8eef6;border-radius:10px;box-shadow:0 20px 60px rgba(0,0,0,.55);display:flex;flex-direction:column;font-family:Segoe UI,sans-serif;overflow:hidden';
              v.innerHTML='<div style="padding:10px 16px;background:#1b2636;color:#9db2c9;font-size:13px">'+name+'</div><pre id="fvp" style="margin:0;padding:18px 24px;font:14px/1.5 Consolas,monospace;white-space:pre-wrap;overflow:hidden;flex:1"></pre>';
              document.documentElement.appendChild(v); document.getElementById('fvp').textContent = md;
            }""",
            [d.suggested_filename, md],
        )
        T.mark("B5_view_shown")
        T.sleep(3.5)
        pg.evaluate(
            "() => { const p=document.getElementById('fvp'); p.style.overflow='auto'; p.style.scrollBehavior='smooth'; p.scrollTo(0, p.scrollHeight*0.45) }"
        )
        T.sleep(3.5)
        T.mark("B5_view_end")
        pg.evaluate("() => document.getElementById('fileview').remove()")
        T.sleep(0.6)
        T.mark("B5_end")

        # ---------- B6: montage ----------
        T.click("#tab-ask", dur=0.8)
        T.sleep(0.8)
        T.mark("B6_start")
        T.scroll_to_el("#history-list", 0, top_margin=140, wait=0.7)
        T.boxes("hist_item", "#history-list li:first-child")
        T.click("#history-list li:first-child button, #history-list li:first-child", dur=0.8)
        T.mark("B6_history_clicked")
        T.sleep(0.9)
        T.scroll_to_el("#card-area .card", 0, top_margin=110, wait=0.9)
        T.boxes("card_hist", "#card-area .card")
        T.mark("B6_citeclick_start")
        T.click("#card-area .card .cite", dur=0.8)
        T.boxes("hl_source", "#card-area .card .sources li.hl")
        T.mark("B6_cite_clicked")
        T.sleep(1.6)
        T.boxes("cost_hist", "#card-area .card .cost")
        cb = pg.locator("#card-area .card .cost").bounding_box()
        if cb:
            T.zoom_to(cb, 1.6, 650)
        T.mark("B6_cost_zoom_start")
        T.boxes("cost_hist_z", "#card-area .card .cost")
        T.sleep(1.5)
        T.mark("B6_cost_zoom_end")
        T.unzoom()
        # abstain
        T.smooth_scroll(0, 0.7)
        T.type("#question", OFFTOPIC)
        T.sleep(0.4)
        T.click("#ask-btn", dur=0.6)
        T.mark("B6_abstain_clicked")
        T.wait_until(
            "abstain",
            "() => /sources don.t say/i.test(document.querySelector('#card-area').textContent) || !!document.querySelector('#card-area .card--error')",
            timeout=240,
        )
        T.mark("B6_abstain_shown")
        T.sleep(0.9)
        T.scroll_to_el("#card-area .card", 0, top_margin=110, wait=0.9)
        T.boxes("abstain_card", "#card-area .card")
        T.boxes("abstain_h", "#card-area .card h2")
        T.sleep(2.3)
        T.mark("B6_abstain_end")
        # time travel: slide as-of back before the pasted article
        T.smooth_scroll(0, 0.7)
        T.type("#question", QUESTION)
        rb = T.box("#as-of-range")
        T.mark("B6_slider_start")
        # thumb is at the right end; drag it to the far left
        T.move_xy(rb["x"] + rb["width"] - 10, rb["y"] + rb["height"] / 2, 0.8)
        pg.mouse.down()
        T.sleep(0.1)
        T.move_xy(rb["x"] + 4, rb["y"] + rb["height"] / 2, 1.2)
        pg.mouse.up()
        T.sleep(0.5)
        val = pg.locator("#as-of").input_value()
        T.mark("B6_slider_done", value=val)
        if val != ASOF:
            pg.locator("#as-of").fill(ASOF)
            pg.locator("#as-of").dispatch_event("change")
            T.mark("B6_asof_filled", was=val)
        T.sleep(0.8)
        T.boxes("asof", "#as-of")
        T.click("#ask-btn", dur=0.6)
        T.mark("B6_asof_clicked")
        T.wait_until(
            "asof",
            "() => { const c=document.querySelector('#card-area .card'); return c && /as of/i.test(c.textContent) }",
            timeout=240,
        )
        T.sleep(0.9)
        T.scroll_to_el("#card-area .card", 0, top_margin=110, wait=0.9)
        T.boxes("asof_card", "#card-area .card")
        T.sleep(2.2)
        T.mark("B6_end")
        T.smooth_scroll(0, 0.5)

        # ---------- B7: benchmark ----------
        T.click("#tab-bench", dur=0.8)
        T.wait_until(
            "bench",
            "() => document.querySelector('#bench-body').textContent.length > 200",
            timeout=30,
        )
        T.sleep(0.9)
        T.mark("B7_start")
        T.boxes("bench_all", "#bench-body")
        note = pg.evaluate(
            """() => { const b=document.querySelector('#bench-body'); const n=[...b.querySelectorAll('p,div')].find(e=>/Partial run/i.test(e.textContent) && e.textContent.length<900); if(!n) return null; const r=n.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }"""
        )
        T.mark("box:bench_note", box=note)
        pg.screenshot(path=str(out / "bench_view.png"))
        if note:
            T.zoom_to(note, 1.18, 800)
            T.boxes(
                "bench_note_z",
                "#bench-body p:has-text('Partial run'), #bench-body div:has-text('Partial run')",
            )
        T.sleep(8.5)
        T.mark("B7_note_hold_end")
        T.unzoom(600)
        rowbox = pg.evaluate(
            """() => { const tr=[...document.querySelectorAll('#bench-body tr')].find(e=>/Temporal/i.test(e.textContent)); if(!tr) return null; tr.scrollIntoView({block:'center'}); const r=tr.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }"""
        )
        T.sleep(1.0)
        rowbox = pg.evaluate(
            """() => { const tr=[...document.querySelectorAll('#bench-body tr')].find(e=>/Temporal/i.test(e.textContent)); const r=tr.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }"""
        )
        T.mark("box:temporal_row", box=rowbox)
        tbl = pg.evaluate(
            """() => { const t=document.querySelector('#bench-body table'); const r=t.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height}; }"""
        )
        T.mark("box:bench_table", box=tbl)
        pg.screenshot(path=str(out / "bench_table.png"))
        T.sleep(9.0)
        T.mark("B7_end")
        T.unzoom()
        T.smooth_scroll(0, 0.5)
        T.sleep(0.5)
        T.mark("take_end")
        pg.screenshot(path=str(out / "last.png"))
        vpath = pg.video.path()
        ctx.close()
        br.close()
    json.dump(T.ev, open(out / "events.json", "w"), indent=1)
    import shutil

    shutil.move(vpath, out / "take.webm")
    print("done", out / "take.webm")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--ws", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--paste", required=True)
    run(ap.parse_args())
