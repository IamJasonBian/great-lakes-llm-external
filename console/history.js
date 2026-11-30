/* A30 Console history charts. Plain script, no dependencies.
 * window.A30History.mount(container, { api }) -> { destroy() }
 * Reads GET {api}/api/metrics/history and draws temp, clock, power and util for 15m / 1h / 6h / 24h. */
(function () {
  "use strict";
  var SVGNS = "http://www.w3.org/2000/svg";
  var FIELDS = "temp,clock,clock_max,power,util,reasons_mask";
  var THROTTLE = 0x4 | 0x8 | 0x20 | 0x40 | 0x80;
  var RANGES = [
    { key: "15m", minutes: 15, step: 5, refresh: 5000, tick: 300 },
    { key: "1h", minutes: 60, step: 15, refresh: 10000, tick: 900 },
    { key: "6h", minutes: 360, step: 60, refresh: 30000, tick: 3600 },
    { key: "24h", minutes: 1440, step: 300, refresh: 60000, tick: 6 * 3600 }
  ];
  var CHARTS = [
    { key: "temp", title: "Core temp", unit: "°C", dp: 0 },
    { key: "clock", title: "Clock", unit: "MHz", dp: 0 },
    { key: "power", title: "Power", unit: "W", dp: 0 },
    { key: "util", title: "Util", unit: "%", dp: 0 }
  ];
  var H = 96, PAD_L = 34, PAD_R = 6, PAD_T = 6, AXIS = 16;

  var CSS = [
    ".a30-history{--h-line:var(--accent,#4c8dff);--h-grid:var(--line,rgba(128,128,128,.18));--h-muted:var(--muted,#8b949e);",
    "--h-warn:var(--warn,#d9a441);--h-crit:var(--crit,#e5484d);--h-band:var(--crit-bg,rgba(229,72,77,.16));",
    "font-family:var(--f-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',system-ui,sans-serif);font-variant-numeric:tabular-nums;",
    "color:inherit;min-width:0;max-width:100%;box-sizing:border-box}",
    ".a30-history *{box-sizing:border-box}",
    ".a30-history .a30h-top{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px 10px;margin-bottom:8px}",
    ".a30-history .a30h-seg{display:inline-flex;padding:2px;border-radius:9px;background:var(--track,rgba(120,120,128,.16))}",
    ".a30-history .a30h-seg button{font:inherit;font-size:12px;font-weight:600;color:inherit;background:transparent;border:0;",
    "border-radius:7px;padding:4px 11px;cursor:pointer;min-width:40px;transition:background .15s}",
    ".a30-history .a30h-seg button[aria-pressed=true]{background:var(--seg-on,rgba(128,128,128,.35));box-shadow:0 1px 2px rgba(0,0,0,.12)}",
    ".a30-history .a30h-seg button:focus-visible{outline:2px solid var(--h-line);outline-offset:1px}",
    ".a30-history .a30h-legend{display:inline-flex;align-items:center;gap:5px;font-size:11px;color:var(--h-muted)}",
    ".a30-history .a30h-legend i{display:inline-block;width:12px;height:10px;border-radius:2px;background:var(--h-band);",
    "box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--h-crit) 45%,transparent)}",
    ".a30-history .a30h-status{font-size:11px;color:var(--h-muted);min-height:15px;margin-bottom:4px}",
    ".a30-history .a30h-status.err{color:var(--h-crit)}",
    ".a30-history .a30h-chart{margin:0 0 10px}",
    ".a30-history .a30h-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 8px;margin-bottom:2px}",
    ".a30-history .a30h-title{font-size:12px;font-weight:600;color:var(--h-muted)}",
    ".a30-history .a30h-now{font-size:18px;font-weight:650;letter-spacing:-.01em}",
    ".a30-history .a30h-now small{font-size:11px;font-weight:500;color:var(--h-muted);margin-left:2px}",
    ".a30-history .a30h-mm{font-size:11px;color:var(--h-muted);margin-left:auto}",
    ".a30-history .a30h-read{font-size:11px;font-weight:600}",
    ".a30-history .a30h-read:empty{display:none}",
    ".a30-history svg{display:block;width:100%;overflow:visible;touch-action:pan-y;background:transparent}",
    ".a30-history svg text{font-size:10px;fill:var(--h-muted)}",
    ".a30-history .a30h-path{fill:none;stroke:var(--h-line);stroke-width:1.6;stroke-linejoin:round;stroke-linecap:round}",
    ".a30-history .a30h-grid{stroke:var(--h-grid);stroke-width:1}",
    ".a30-history .a30h-band{fill:var(--h-band)}",
    ".a30-history .a30h-ref90{stroke:var(--h-warn);stroke-width:1;stroke-dasharray:4 3}",
    ".a30-history .a30h-ref97{stroke:var(--h-crit);stroke-width:1;stroke-dasharray:4 3}",
    ".a30-history .a30h-reft90{fill:var(--h-warn)!important}.a30-history .a30h-reft97{fill:var(--h-crit)!important}",
    ".a30-history .a30h-x{stroke:currentColor;stroke-opacity:.45;stroke-width:1}",
    ".a30-history .a30h-dot{fill:var(--h-line);stroke:currentColor;stroke-opacity:.0}",
    ".a30-history .a30h-empty{font-size:12px;color:var(--h-muted);padding:18px 0;text-align:center}",
    "@media (prefers-reduced-motion:reduce){.a30-history *{transition:none!important;animation:none!important}}"
  ].join("");
  var styleRefs = 0, styleEl = null;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function svg(tag, attrs, parent) {
    var e = document.createElementNS(SVGNS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function hhmm(ts, secs) {
    var d = new Date(ts * 1000), p = function (n) { return (n < 10 ? "0" : "") + n; };
    return p(d.getHours()) + ":" + p(d.getMinutes()) + (secs ? ":" + p(d.getSeconds()) : "");
  }
  function fmt(v, dp) { return v == null || !isFinite(v) ? "—" : v.toFixed(dp); }
  function niceCeil(v, unit) { return Math.max(unit, Math.ceil(v / unit) * unit); }

  function mount(container, opts) {
    var api = ((opts && opts.api) || "").replace(/\/+$/, "");
    var range = RANGES[1], data = null, ctrl = null, timer = null, gen = 0, dead = false, hoverTs = null, width = 0, lastErr = null;

    if (!styleRefs++) {
      styleEl = document.createElement("style");
      styleEl.setAttribute("data-a30-history", "");
      styleEl.textContent = CSS;
      document.head.appendChild(styleEl);
    }
    container.classList.add("a30-history");
    container.textContent = "";

    var top = el("div", "a30h-top");
    var seg = el("div", "a30h-seg");
    seg.setAttribute("role", "group");
    seg.setAttribute("aria-label", "History range");
    var buttons = RANGES.map(function (r) {
      var b = el("button", null, r.key);
      b.type = "button";
      b.setAttribute("aria-pressed", String(r === range));
      b.addEventListener("click", function () { select(r); });
      seg.appendChild(b);
      return b;
    });
    var legend = el("span", "a30h-legend");
    legend.appendChild(el("i"));
    legend.appendChild(document.createTextNode("Throttled"));
    top.appendChild(seg);
    top.appendChild(legend);
    var status = el("div", "a30h-status", "Loading…");
    status.setAttribute("aria-live", "polite");
    var body = el("div", "a30h-body");
    container.appendChild(top);
    container.appendChild(status);
    container.appendChild(body);

    var charts = CHARTS.map(function (c) {
      var wrap = el("div", "a30h-chart");
      wrap.setAttribute("data-chart", c.key);
      var head = el("div", "a30h-head");
      var now = el("span", "a30h-now");
      var read = el("span", "a30h-read");
      var mm = el("span", "a30h-mm");
      head.appendChild(el("span", "a30h-title", c.title));
      head.appendChild(now);
      head.appendChild(read);
      head.appendChild(mm);
      var s = svg("svg", { role: "img", "aria-label": c.title + " history" });
      wrap.appendChild(head);
      wrap.appendChild(s);
      s.addEventListener("pointermove", onPointer);
      s.addEventListener("pointerdown", onPointer);
      s.addEventListener("pointerleave", function () { hoverTs = null; drawCursors(); });
      return { def: c, wrap: wrap, now: now, read: read, mm: mm, svg: s, geom: null };
    });

    function select(r) {
      if (dead) return;
      range = r;
      buttons.forEach(function (b, i) { b.setAttribute("aria-pressed", String(RANGES[i] === r)); });
      data = null;
      hoverTs = null;
      status.className = "a30h-status";
      status.textContent = "Loading…";
      body.textContent = "";
      tick();
    }

    // One loop: every tick bumps gen, aborts the previous request and clears the pending timer,
    // so a stale response or timer can never schedule a second loop.
    function tick() {
      clearTimeout(timer);
      timer = null;
      if (ctrl) ctrl.abort();
      var my = ++gen, r = range, c = new AbortController();
      ctrl = c;
      var killer = setTimeout(function () { c.abort(); }, 15000);
      var url = api + "/api/metrics/history?minutes=" + r.minutes + "&step=" + r.step + "&fields=" + FIELDS;
      fetch(url, { signal: c.signal, cache: "no-store" })
        .then(function (res) {
          if (!res.ok) throw new Error("HTTP " + res.status);
          return res.json();
        })
        .then(function (j) {
          if (my !== gen || dead) return;
          if (!j || !Array.isArray(j.rows) || !Array.isArray(j.fields)) throw new Error("bad reply");
          data = parse(j, r);
          lastErr = null;
          render();
        })
        .catch(function (e) {
          if (my !== gen || dead) return;
          lastErr = e && e.name === "AbortError" ? "timed out" : (e && e.message) || "fetch failed";
          render();
        })
        .then(function () {
          clearTimeout(killer);
          if (my !== gen || dead) return;
          ctrl = null;
          timer = setTimeout(tick, r.refresh);
        });
    }

    function parse(j, r) {
      var idx = {};
      j.fields.forEach(function (f, i) { idx[f] = i; });
      var step = Number(j.interval_s) || r.step;
      var rows = j.rows.filter(function (row) { return Array.isArray(row) && isFinite(row[0]); })
        .map(function (row) {
          var o = { ts: Number(row[0]) };
          ["temp", "clock", "clock_max", "power", "util", "reasons_mask"].forEach(function (f) {
            var v = idx[f] == null ? null : row[idx[f]];
            o[f] = v == null || v === "" || !isFinite(v) ? null : Number(v);
          });
          return o;
        })
        .sort(function (a, b) { return a.ts - b.ts; });
      return { step: step, rows: rows, range: r };
    }

    function render() {
      if (dead) return;
      if (lastErr) {
        status.className = "a30h-status err";
        status.textContent = "Couldn’t load history (" + lastErr + ")" + (data ? "; showing last data" : "") + ". Retrying…";
        if (!data) { body.textContent = ""; return; }
      } else {
        status.className = "a30h-status";
      }
      var rows = data.rows;
      if (!rows.length) {
        if (!lastErr) status.textContent = "";
        body.textContent = "";
        body.appendChild(el("div", "a30h-empty", "No samples yet"));
        return;
      }
      if (body.firstChild && body.firstChild.className === "a30h-empty") body.textContent = "";
      if (!body.firstChild) charts.forEach(function (c) { body.appendChild(c.wrap); });
      var now = Math.max(Date.now() / 1000, rows[rows.length - 1].ts + data.step);
      var t0 = now - data.range.minutes * 60;
      if (!lastErr) {
        var first = rows[0].ts;
        status.textContent = first > t0 + 2 * data.step ? "History starts " + hhmm(first) : "";
      }
      width = Math.max(120, Math.round(body.clientWidth || container.clientWidth || 300));
      var bands = throttleBands(rows, data.step);
      charts.forEach(function (c) { drawChart(c, rows, t0, now, bands); });
      drawCursors();
    }

    function throttleBands(rows, step) {
      var out = [], cur = null;
      rows.forEach(function (r) {
        var on = r.reasons_mask != null && (r.reasons_mask & THROTTLE) !== 0;
        if (on && cur && r.ts - cur[1] <= 2.5 * step) cur[1] = r.ts + step;
        else if (on) out.push(cur = [r.ts, r.ts + step]);
        else cur = null;
      });
      return out;
    }

    function yDomain(key, vals, rows) {
      var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals), cm = null;
      if (key === "clock") {
        for (var i = rows.length - 1; i >= 0 && cm == null; i--) cm = rows[i].clock_max;
        return [0, cm || niceCeil(hi, 100), cm];
      }
      if (key === "util") return [0, 100];
      if (key === "power") return [0, niceCeil(hi * 1.08, 50)];
      lo = Math.floor(lo - 3);
      hi = Math.ceil(hi + 3);
      if (hi >= 84) hi = Math.max(hi, 92);
      if (hi >= 91) hi = Math.max(hi, 99);
      if (hi - lo < 10) lo = hi - 10;
      return [lo, hi];
    }

    function drawChart(c, rows, t0, t1, bands) {
      var key = c.def.key, s = c.svg, w = width, pw = w - PAD_L - PAD_R;
      var pts = rows.filter(function (r) { return r[key] != null; });
      s.setAttribute("viewBox", "0 0 " + w + " " + (H + AXIS));
      s.setAttribute("height", H + AXIS);
      s.textContent = "";
      var vals = pts.map(function (r) { return r[key]; });
      var inWin = pts.filter(function (r) { return r.ts >= t0; }).map(function (r) { return r[key]; });
      if (!vals.length) {
        c.now.textContent = "—";
        c.mm.textContent = "";
        c.geom = null;
        return;
      }
      var dom = yDomain(key, vals, rows), y0 = dom[0], y1 = dom[1];
      var X = function (ts) { return PAD_L + (ts - t0) / (t1 - t0) * pw; };
      var Y = function (v) { return PAD_T + (1 - (Math.min(Math.max(v, y0), y1) - y0) / (y1 - y0 || 1)) * (H - PAD_T); };
      var clipId = "a30h-clip-" + key + "-" + uid;
      var cp = svg("clipPath", { id: clipId }, svg("defs", {}, s));
      svg("rect", { x: PAD_L, y: 0, width: pw, height: H }, cp);
      var plot = svg("g", { "clip-path": "url(#" + clipId + ")" }, s);
      bands.forEach(function (b) {
        var x = X(b[0]), x2 = X(b[1]);
        svg("rect", { "class": "a30h-band", x: x, y: 0, width: Math.max(1.5, x2 - x), height: H }, plot);
      });
      svg("line", { "class": "a30h-grid", x1: PAD_L, x2: w - PAD_R, y1: PAD_T, y2: PAD_T }, s);
      svg("line", { "class": "a30h-grid", x1: PAD_L, x2: w - PAD_R, y1: H, y2: H }, s);
      var refs = key === "temp" ? [90, 97].filter(function (ref) { return ref >= y0 && ref <= y1; }) : [];
      var clear = function (y) { return refs.every(function (ref) { return Math.abs(Y(ref) - y) > 11; }); };
      if (clear(PAD_T)) label(s, PAD_L - 4, PAD_T + 3, fmt(y1, 0), "end");
      if (clear(H)) label(s, PAD_L - 4, H, fmt(y0, 0), "end");
      refs.forEach(function (ref) {
        svg("line", { "class": "a30h-ref" + ref, x1: PAD_L, x2: w - PAD_R, y1: Y(ref), y2: Y(ref) }, s);
        label(s, PAD_L - 4, Y(ref) + 3, String(ref), "end").setAttribute("class", "a30h-reft" + ref);
      });
      // x ticks on local wall-clock boundaries
      var tick = data.range.tick, off = new Date(t1 * 1000).getTimezoneOffset() * 60;
      if (w < 360 && data.range.key === "6h") tick = 7200;
      for (var t = Math.ceil((t0 - off) / tick) * tick + off; t < t1; t += tick) {
        var x = X(t);
        if (x < PAD_L + 14 || x > w - PAD_R - 14) continue;
        svg("line", { "class": "a30h-grid", x1: x, x2: x, y1: H, y2: H + 3 }, s);
        label(s, x, H + AXIS - 2, hhmm(t), "middle");
      }
      // line, broken across gaps longer than 2.5 steps
      var d = "", segs = 0, n = 0, prev = null, gapMax = 2.5 * data.step;
      pts.forEach(function (r) {
        var px = X(r.ts).toFixed(1), py = Y(r[key]).toFixed(1);
        if (prev == null || r.ts - prev > gapMax) { d += (segs ? "h0" : "") + "M" + px + "," + py; segs++; }
        else d += "L" + px + "," + py;
        prev = r.ts;
        n++;
      });
      d += "h0";
      var path = svg("path", { "class": "a30h-path", d: d }, plot);
      path.setAttribute("data-points", n);
      path.setAttribute("data-segments", segs);
      var cur = svg("g", { "class": "a30h-cur", visibility: "hidden" }, s);
      svg("line", { "class": "a30h-x", x1: 0, x2: 0, y1: 0, y2: H }, cur);
      svg("circle", { "class": "a30h-dot", r: 3, cx: 0, cy: 0 }, cur);
      c.geom = { X: X, Y: Y, t0: t0, t1: t1, pw: pw, pts: pts, cur: cur };

      var last = pts[pts.length - 1][key], mmv = inWin.length ? inWin : vals;
      c.now.textContent = fmt(last, c.def.dp);
      var unit = el("small", null, c.def.unit);
      if (key === "clock" && dom[2]) unit.textContent = "MHz · " + Math.round(last / dom[2] * 100) + "% of " + fmt(dom[2], 0);
      c.now.appendChild(unit);
      c.mm.textContent = "min " + fmt(Math.min.apply(null, mmv), c.def.dp) + " · max " + fmt(Math.max.apply(null, mmv), c.def.dp);
    }

    function label(s, x, y, text, anchor) {
      var t = svg("text", { x: x, y: y, "text-anchor": anchor }, s);
      t.textContent = text;
      return t;
    }

    function onPointer(ev) {
      var c = charts.filter(function (k) { return k.svg === ev.currentTarget; })[0];
      if (!c || !c.geom) return;
      var rect = c.svg.getBoundingClientRect(), g = c.geom;
      var x = (ev.clientX - rect.left) * (width / (rect.width || width));
      hoverTs = g.t0 + (x - PAD_L) / g.pw * (g.t1 - g.t0);
      drawCursors();
    }

    function nearest(pts, ts) {
      var lo = 0, hi = pts.length - 1;
      while (lo < hi) {
        var mid = (lo + hi) >> 1;
        if (pts[mid].ts < ts) lo = mid + 1; else hi = mid;
      }
      if (lo > 0 && ts - pts[lo - 1].ts < pts[lo].ts - ts) lo--;
      return pts[lo];
    }

    function drawCursors() {
      charts.forEach(function (c) {
        var g = c.geom;
        if (!g) { c.read.textContent = ""; return; }
        var r = hoverTs == null ? null : nearest(g.pts, hoverTs);
        if (!r || Math.abs(r.ts - hoverTs) > 2.5 * data.step || hoverTs < g.t0 || hoverTs > g.t1) {
          g.cur.setAttribute("visibility", "hidden");
          c.read.textContent = "";
          return;
        }
        var x = g.X(r.ts), y = g.Y(r[c.def.key]);
        g.cur.setAttribute("visibility", "visible");
        g.cur.firstChild.setAttribute("x1", x);
        g.cur.firstChild.setAttribute("x2", x);
        g.cur.lastChild.setAttribute("cx", x);
        g.cur.lastChild.setAttribute("cy", y);
        c.read.textContent = hhmm(r.ts, data.step < 60) + "  " + fmt(r[c.def.key], c.def.dp) + " " + c.def.unit;
      });
    }

    var uid = Math.random().toString(36).slice(2, 8);
    var ro = null, onResize = function () {
      var w = Math.round(body.clientWidth || container.clientWidth);
      if (data && w && w !== width) render();
    };
    if (window.ResizeObserver) { ro = new ResizeObserver(onResize); ro.observe(container); }
    else window.addEventListener("resize", onResize);

    tick();

    return {
      destroy: function () {
        if (dead) return;
        dead = true;
        gen++;
        clearTimeout(timer);
        if (ctrl) ctrl.abort();
        if (ro) ro.disconnect(); else window.removeEventListener("resize", onResize);
        container.textContent = "";
        container.classList.remove("a30-history");
        if (!--styleRefs && styleEl) { styleEl.remove(); styleEl = null; }
      }
    };
  }

  window.A30History = { mount: mount };
})();
