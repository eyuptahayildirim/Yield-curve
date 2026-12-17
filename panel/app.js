/* DİBS eğri paneli — tek sayfalık arayüz (Chart.js yerel kopyası ile; internet gerekmez). */
"use strict";

const S = { durum: null, ozet: null, kag: null, olay: null, scn: null, view: "genel", logFrom: 0, log: [],
            charts: [], polling: false, lastRun: null, fon: null, fonSonuc: null };

// ====================================================================== yardımcılar
const $ = (s, r = document) => r.querySelector(s);
function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "style") e.style.cssText = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "value") e.value = v;
    else if (v === true) e.setAttribute(k, "");
    else e.setAttribute(k, v);
  }
  for (const c of kids.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return e;
}
async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json", "X-Panel": "1" },
                                          body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  let j = {};
  try { j = await r.json(); } catch (e) { /* boş */ }
  if (!r.ok || j.hata) throw new Error(j.hata || r.statusText);
  return j;
}
function toast(msg, err = false) {
  const t = h("div", { class: "toast" + (err ? " err" : "") }, msg);
  $("#toasts").append(t);
  setTimeout(() => t.remove(), err ? 9000 : 4500);
}
const nf = (d) => new Intl.NumberFormat("tr-TR", { minimumFractionDigits: d, maximumFractionDigits: d });
const NF = [0, 1, 2, 3, 4].map(nf);
function digits(col) {
  const c = col.toLowerCase();
  if (/(^|_)z($|_)|_z$|z_bulutlu/.test(c)) return 2;
  if (c.includes("bp") || c.includes("tl_1mn")) return 0;
  if (/kullanılan|_seri$|seri_sayısı/.test(c) || c === "n") return 0;
  if (c.includes("%")) return 2;
  if (/fiyat|alış|satış|px_/.test(c)) return 3;
  if (/yil|yıl/.test(c)) return 2;
  if (/gün|gun|sayı|adet|gözlem|işlem/.test(c)) return 0;
  return 2;
}
function fmt(col, v) {
  if (v === null || v === undefined || v === "") return "";
  if (typeof v === "boolean") return v ? "✓" : "";
  if (typeof v === "number") {
    const d = digits(col);
    if (Math.abs(v) < 0.5 * Math.pow(10, -d)) v = 0;  // "-0" görünmesin
    if (Number.isInteger(v) && d === 0 && Math.abs(v) < 1e5) return String(v);
    return NF[d].format(v);
  }
  return String(v);
}
const isNumCol = (rows, j) => rows.some((r) => typeof r[j] === "number");
function rowsAsObjects(t) { return t ? t.rows.map((r) => Object.fromEntries(t.columns.map((c, j) => [c, r[j]]))) : []; }
function kpiVal(name) {
  const k = (S.ozet?.kpi || []).find((x) => x.ad.startsWith(name));
  return k ? k.deger : null;
}
function destroyCharts() { S.charts.forEach((c) => c.destroy()); S.charts = []; }
function chart(canvas, cfg) {
  const c = new Chart(canvas, cfg);
  S.charts.push(c);
  return c;
}
Chart.defaults.font.family = getComputedStyle(document.documentElement).fontFamily;
Chart.defaults.font.size = 12;
Chart.defaults.color = "#475467";
Chart.defaults.plugins.legend.labels.boxWidth = 14;
Chart.defaults.animation = false;
const COL = { navy: "#0f2742", blue: "#2563eb", orange: "#ea7a1a", green: "#16a34a", red: "#dc2626", grey: "#98a2b3",
              band: "rgba(37,99,235,0.14)", teal: "#0d9488", purple: "#7c3aed" };

// ====================================================================== genel tablo
function dataTable(t, opts = {}) {
  if (!t || !t.rows || !t.rows.length) return h("div", { class: "empty" }, "Veri yok");
  const allCols = t.columns;
  let cols = (opts.cols || allCols).filter((c) => allCols.includes(c));
  const labels = opts.labels || {};
  const idx = cols.map((c) => allCols.indexOf(c));
  let rows = t.rows.slice();
  let sortJ = null, sortDir = 1, query = "";
  const numCols = idx.map((j) => isNumCol(rows, j));
  const wrap = h("div");
  const tools = h("div", { class: "tbl-tools" });
  if (opts.filter !== false) {
    tools.append(h("input", { type: "search", placeholder: "Ara…", oninput: (e) => { query = e.target.value.toLowerCase(); draw(); } }));
  }
  (opts.tools || []).forEach((x) => tools.append(x));
  const count = h("span", { class: "muted" });
  tools.append(h("span", { class: "spacer" }), count);
  const box = h("div", { class: "tbl-wrap", style: opts.maxH ? `max-height:${opts.maxH}px` : null });
  wrap.append(tools, box);
  function draw() {
    let rs = rows;
    if (opts.rowFilter) rs = rs.filter((r) => opts.rowFilter(Object.fromEntries(allCols.map((c, j) => [c, r[j]]))));
    if (query) rs = rs.filter((r) => r.some((v) => v !== null && String(v).toLowerCase().includes(query)));
    if (sortJ !== null) {
      const j = idx[sortJ];
      rs = rs.slice().sort((a, b) => {
        const x = a[j], y = b[j];
        if (x === null || x === undefined) return 1;
        if (y === null || y === undefined) return -1;
        return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), "tr")) * sortDir;
      });
    }
    count.textContent = `${rs.length} satır`;
    const thead = h("thead", {}, h("tr", {}, cols.map((c, k) => h("th", {
      class: numCols[k] ? "num" : null, title: "Sırala",
      onclick: () => { if (sortJ === k) sortDir = -sortDir; else { sortJ = k; sortDir = numCols[k] ? -1 : 1; } draw(); },
    }, (labels[c] || c) + (sortJ === k ? (sortDir > 0 ? " ▲" : " ▼") : "")))));
    const tbody = h("tbody");
    for (const r of rs) {
      const obj = Object.fromEntries(allCols.map((c, j) => [c, r[j]]));
      const tr = h("tr");
      cols.forEach((c, k) => {
        const v = r[idx[k]];
        let cls = numCols[k] ? "num" : "";
        const cell = opts.render && opts.render[c] ? opts.render[c](v, obj) : fmt(c, v);
        if (opts.signColor && opts.signColor.includes(c) && typeof v === "number" && v !== 0) cls += v > 0 ? " pos" : " neg";
        tr.append(h("td", { class: cls.trim() || null }, cell));
      });
      tbody.append(tr);
    }
    box.replaceChildren(h("table", {}, thead, tbody));
  }
  draw();
  return wrap;
}
function card(title, hint, ...body) {
  return h("div", { class: "card" }, h("div", { class: "card-head" }, h("div", {}, h("h2", {}, title), hint ? h("div", { class: "hint" }, hint) : null)), ...body);
}
function empty(title, text, btn) {
  return h("div", { class: "card empty" }, h("b", {}, title), h("div", {}, text), btn ? h("div", { style: "margin-top:14px" }, btn) : null);
}
const sigTag = (v) => {
  if (!v) return "";
  const s = String(v);
  return h("span", { class: "tag " + (s.startsWith("AL") ? "al" : s.startsWith("SAT") ? "sat" : "src") }, s);
};
const srcTag = (v) => v ? h("span", { class: "tag " + (v === "BAYAT" ? "bayat" : v === "YOK" ? "kotu" : "src") }, v) : "";

// ====================================================================== grafikler
function curveChart(canvas, oz, opts = {}) {
  const e = oz.egri, ser = rowsAsObjects(oz.seriler);
  const pts = (f) => ser.filter(f).map((r) => ({ x: r.vadeye_yil, y: r["piyasa_getiri_%"], r }));
  const line = (T, Y) => T.map((t, i) => ({ x: t, y: Y[i] }));
  const ds = [];
  if (e.bant) {
    ds.push({ label: "Kalman %90 bant", data: line(e.bant.T, e.bant.alt), borderWidth: 0, pointRadius: 0, fill: false, order: 9 });
    ds.push({ label: "Kalman %90 bant ", data: line(e.bant.T, e.bant.ust), borderWidth: 0, pointRadius: 0,
              backgroundColor: COL.band, fill: "-1", order: 9 });
  }
  ds.push({ label: "Fiyatlama eğrisi (sıfır)", data: line(e.T, e.fiyatlama_sifir), borderColor: COL.navy, borderWidth: 2.2,
            pointRadius: 0, order: 3 });
  ds.push({ label: "Adil değer eğrisi", data: line(e.T, e.adil_sifir), borderColor: COL.orange, borderDash: [6, 4],
            borderWidth: 1.6, pointRadius: 0, order: 4 });
  if (e.fiyatlama_par) ds.push({ label: "Par getiri (kuponlu, 182 gün)", data: line(e.T, e.fiyatlama_par), borderColor: COL.teal,
            borderDash: [2, 3], borderWidth: 1.8, pointRadius: 0, order: 4 });
  const fon = opts.fonlama ? fonLevels() : null;  // getiri grafiğinde varsayılan kapalı (ölçeği sıkıştırır)
  if (fon) ds.push({ label: `Fonlama (${fon.etiket}, bileşik eşd.)`, data: [{ x: 0, y: fon.bilesik }, { x: e.T[e.T.length - 1], y: fon.bilesik }],
            borderColor: COL.red, borderDash: [8, 4], borderWidth: 1.2, pointRadius: 0, order: 5 });
  ds.push({ type: "scatter", label: "Model getirisi (seri)", data: ser.map((r) => ({ x: r.vadeye_yil, y: r["fiyatlama_eğrisi_getiri_%"], r })),
            pointStyle: "line", pointRadius: 8, borderColor: COL.navy, borderWidth: 2, order: 2 });
  ds.push({ type: "scatter", label: "Piyasa (iyi kotasyon)", data: pts((r) => r.iyi_kotasyon && !r.gösterge),
            backgroundColor: COL.green, pointRadius: 4.5, order: 1 });
  ds.push({ type: "scatter", label: "Piyasa (geniş makas / son fiyat)", data: pts((r) => !r.iyi_kotasyon && !r.gösterge && r["piyasa_getiri_%"] != null),
            backgroundColor: "#fff", borderColor: COL.grey, borderWidth: 1.5, pointRadius: 4, order: 1 });
  ds.push({ type: "scatter", label: "Gösterge", data: pts((r) => r.gösterge), pointStyle: "star", pointRadius: 9,
            borderColor: COL.red, backgroundColor: COL.red, borderWidth: 2, order: 0 });
  return chart(canvas, {
    type: "line", data: { datasets: ds },
    options: {
      maintainAspectRatio: false, parsing: false, interaction: { mode: "nearest", intersect: true },
      scales: { x: { type: "linear", title: { display: true, text: "Vadeye kalan (yıl)" } },
                y: { title: { display: true, text: "Getiri (%, yıllık bileşik)" } } },
      plugins: {
        legend: { position: "bottom", labels: { filter: (i) => !i.text.endsWith(" ") } },
        tooltip: { callbacks: { label: (c) => {
          const r = c.raw.r;
          const y = NF[2].format(c.raw.y);
          return r ? `${r.isin} ${r.ad || ""}: %${y}` : `${c.dataset.label}: %${y}`;
        } } },
      },
    },
  });
}
function fwdChart(canvas, oz) {
  const e = oz.egri;
  const line = (T, Y) => T.map((t, i) => ({ x: t, y: Y[i] }));
  const ds = [{ label: "Gecelik forward (fiyatlama eğrisi)", data: line(e.fwd_T, e.fiyatlama_fwd), borderColor: COL.navy,
                borderWidth: 2.2, pointRadius: 0 }];
  if (e.kf_fwd) ds.push({ label: "Gecelik forward (Kalman)", data: line(e.fwd_T, e.kf_fwd), borderColor: COL.blue,
                          borderDash: [5, 4], borderWidth: 1.6, pointRadius: 0 });
  const xe = e.fwd_T[e.fwd_T.length - 1];
  if (e.tlref != null) ds.push({ label: "TLREF", data: [{ x: 0, y: e.tlref }, { x: xe, y: e.tlref }],
                                  borderColor: COL.grey, borderDash: [2, 3], borderWidth: 1.4, pointRadius: 0 });
  if (e.politika != null) ds.push({ label: "Politika faizi", data: [{ x: 0, y: e.politika }, { x: xe, y: e.politika }],
                                  borderColor: COL.purple, borderDash: [6, 3], borderWidth: 1.4, pointRadius: 0 });
  const fon = fonLevels();
  if (fon) ds.push({ label: `Fonlama (${fon.etiket})`, data: [{ x: 0, y: fon.basit }, { x: xe, y: fon.basit }],
                     borderColor: COL.red, borderDash: [8, 4], borderWidth: 1.2, pointRadius: 0 });
  return chart(canvas, { type: "line", data: { datasets: ds }, options: { maintainAspectRatio: false, parsing: false,
    scales: { x: { type: "linear", title: { display: true, text: "Vade (yıl)" } }, y: { title: { display: true, text: "% (basit)" } } },
    plugins: { legend: { position: "bottom" } } } });
}
function histChart(canvas, oz) {
  const g = oz.gecmis;
  const keys = Object.keys(g).filter((k) => k.startsWith("sıfır_"));
  const palette = ["#93c5fd", "#60a5fa", "#2563eb", "#1d4ed8", "#0f2742"];
  const ds = keys.map((k, i) => ({ label: k.replace("sıfır_", "").replace("_%", ""), data: g[k], borderColor: palette[i % palette.length],
                                    borderWidth: 1.6, pointRadius: 0, spanGaps: false }));
  ds.push({ label: "TLREF (basit)", data: g["çıpa_gecelik_%"], borderColor: COL.grey, borderDash: [3, 3], borderWidth: 1.2, pointRadius: 0 });
  return chart(canvas, { type: "line", data: { labels: g.tarih, datasets: ds }, options: { maintainAspectRatio: false,
    interaction: { mode: "index", intersect: false }, scales: { x: { ticks: { maxTicksLimit: 10 } },
      y: { title: { display: true, text: "Sıfır faiz (%, yıllık bileşik)" } } }, plugins: { legend: { position: "bottom" } } } });
}
function basisChart(canvas, oz) {
  const g = oz.gecmis;
  return chart(canvas, { type: "line", data: { labels: g.tarih, datasets: [
    { label: "Kısa uç bazı (ilk segment − TLREF, bp)", data: g["kısa_uç_bazı_bp"], borderColor: COL.purple, borderWidth: 1.4, pointRadius: 0 },
    ...(g["baz_ölçüldü"] ? [{ label: "Bono ile ölçülen gün", data: g["kısa_uç_bazı_bp"].map((v, i) => g["baz_ölçüldü"][i] ? v : null),
      borderColor: COL.purple, backgroundColor: COL.purple, showLine: false, pointRadius: 2.5 }] : []),
    ...(g["kuponsuz_primi_bp"] ? [{ label: "Kuponsuz (bono) primi (bp)", data: g["kuponsuz_primi_bp"], borderColor: COL.teal, borderWidth: 1.2, pointRadius: 0 }] : []),
    { label: "Fiyatlama RMSE (bp)", data: g["RMSE_fiyatlama_bp"], borderColor: COL.orange, borderWidth: 1.2, pointRadius: 0, yAxisID: "y2" },
  ] }, options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
    scales: { x: { ticks: { maxTicksLimit: 10 } }, y: { title: { display: true, text: "baz (bp)" } },
              y2: { position: "right", grid: { drawOnChartArea: false }, title: { display: true, text: "RMSE (bp)" } } },
    plugins: { legend: { position: "bottom" } } } });
}
function uncChart(canvas, oz) {
  const b = oz.egri.bant;
  if (!b) return null;
  return chart(canvas, { type: "line", data: { datasets: [{ label: "Sıfır faiz belirsizliği (1σ, bp)",
    data: b.T.map((t, i) => ({ x: t, y: b.sigma_bp[i] })), borderColor: COL.navy, borderWidth: 2, pointRadius: 0, fill: true,
    backgroundColor: "rgba(15,39,66,0.08)" }] }, options: { maintainAspectRatio: false, parsing: false,
    scales: { x: { type: "linear", title: { display: true, text: "Vade (yıl)" } }, y: { title: { display: true, text: "bp" } } },
    plugins: { legend: { position: "bottom" } } } });
}
function rcChart(canvas, oz, col) {
  const ser = rowsAsObjects(oz.seriler).filter((r) => r.iyi_kotasyon && r[col] != null).sort((a, b) => a.vadeye_yil - b.vadeye_yil);
  return chart(canvas, { type: "bar", data: { labels: ser.map((r) => `${NF[1].format(r.vadeye_yil)}y`), datasets: [{
    label: "Avantaj (bp): bugünkü sapma − kendi ortalaması", data: ser.map((r) => r[col]),
    backgroundColor: ser.map((r) => String(r.sinyal || "").startsWith("AL") ? COL.green : String(r.sinyal || "").startsWith("SAT") ? COL.red : "#94a3b8"),
  }] }, options: { maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: { callbacks: {
    title: (c) => { const r = ser[c[0].dataIndex]; return `${r.isin} — ${r.ad || ""}`; },
    label: (c) => { const r = ser[c.dataIndex]; return `avantaj ${NF[0].format(c.raw)} bp  z=${r.gösterge_spread_z != null ? NF[2].format(r.gösterge_spread_z) : "-"}  ${r.sinyal || ""}`; } } } },
    scales: { y: { title: { display: true, text: "bp (+ ucuz / − pahalı)" } } } } });
}
function srcChart(canvas, counts) {
  const keys = Object.keys(counts || {});
  const colors = { ISL1: "#2563eb", BGN: "#0d9488", BVAL: "#7c3aed", BAYAT: "#d97706", YOK: "#dc2626" };
  return chart(canvas, { type: "doughnut", data: { labels: keys, datasets: [{ data: keys.map((k) => counts[k]),
    backgroundColor: keys.map((k) => colors[k] || "#94a3b8") }] }, options: { maintainAspectRatio: false, cutout: "62%",
    plugins: { legend: { position: "right" } } } });
}
const canvasBox = (cls = "") => { const c = h("canvas"); return [h("div", { class: "chart " + cls }, c), c]; };

// fonlama: panelde seçilen taban ± bp (Fonlama sayfası); yoksa ayarlardaki varsayılan
function fonState() {
  if (S.fon) return S.fon;
  const d = S.ozet?.tasima_girdi?.varsayılan || {};
  S.fon = { taban: d.taban || "tlref", spread: d.spread_bp ?? 0, ufuk: d.ufuk_gun ?? 30, oran: "", model: d.model || "otomatik" };
  return S.fon;
}
function fonLevels() {
  const e = S.ozet?.egri;
  if (!e) return null;
  const f = fonState();
  const base = f.taban === "politika" ? e.politika : f.taban === "sabit" ? parseFloat(String(f.oran).replace(",", ".")) : e.tlref;
  if (base == null || !isFinite(base)) return null;
  const sp = parseFloat(String(f.spread).replace(",", ".")) || 0;
  const basit = base + sp / 100;
  const bilesik = (Math.pow(1 + basit / 100 / 365, 365) - 1) * 100;
  const ad = f.taban === "politika" ? "Politika" : f.taban === "sabit" ? "Sabit" : "TLREF";
  return { basit, bilesik, etiket: f.taban === "sabit" ? `%${NF[2].format(basit)}` : `${ad} ${sp >= 0 ? "+" : "−"}${NF[0].format(Math.abs(sp))} bp` };
}
function dateFlow(t, title) {
  if (!t) return null;
  const step = (k, v, s) => h("div", { class: "fstep" }, h("div", { class: "k" }, k), h("div", { class: "v" }, v), s ? h("div", { class: "s" }, s) : null);
  const arrow = () => h("div", { class: "farrow" }, "→");
  const notes = [...(t.notlar || []), ...(t.valör_bloomberg ? [`Bloomberg SETTLE_DT: ${t.valör_bloomberg}`] : [])];
  return h("div", { class: "card flowcard" },
    h("div", { class: "flow" },
      title ? h("div", { class: "ftitle" }, title) : null,
      step("Çalıştırma", t.çalıştırma_metin, t.çalıştırma_günü), arrow(),
      step("Fiyat günü", t.fiyat_günü_metin, "kaynak 'güncel' sayılır"), arrow(),
      step("Valör", t.valör_metin, t.valör_gecikmesi ? `T+${t.valör_gecikmesi}` : "T+0"),
      h("div", { class: "fsep" }),
      step("Sonraki PPK", t.sonraki_ppk_metin || "-", null)),
    notes.length ? h("div", { class: "fnotes" }, notes.map((n) => h("div", {}, n))) : null,
    (t.uyarılar || []).length ? h("div", { class: "fnotes warnc" }, t.uyarılar.map((n) => h("div", {}, "⚠ " + n))) : null);
}

// ====================================================================== görünümler
const VIEWS = {};
const TITLES = { genel: "Genel bakış", egri: "Eğri ve bulut", rc: "Rich / cheap", likit: "Likit olmayan seriler",
  ppk: "PPK: ima edilen yol ve senaryolar", fonlama: "Fonlama maliyetine göre taşıma", tahmin: "Eğri tahmini (nereye kayar?)",
  portfoy: "Portföy: stoklar ve al / sat önerileri", takvim: "Takvim, fiyat günü ve valör", fiyat: "Fiyat kaynakları (ISL1 → BGN → BVAL)", kalite: "Veri ve uyum kalitesi",
  kagitlar: "Kâğıt listesi (BOND.xlsx)", olaylar: "Olay takvimi (events.csv)", ayarlar: "Ayarlar", calistir: "Çalıştır ve log",
  ciktilar: "Çıktılar", eurusd: "EURUSD algo: geriye dönük test", eurusd_canli: "EURUSD canlı (sanal trade)" };

function needOzet() {
  if (S.ozet && S.ozet.meta) return null;
  return empty("Henüz sonuç yok", "Sağ üstten bir iş seçip Çalıştır'a basın. Bloomberg yoksa önce “Sentetik deneme” ile sistemi deneyebilirsiniz.",
    h("button", { class: "btn primary", onclick: () => go("calistir") }, "Çalıştır sayfasına git"));
}

VIEWS.genel = (v) => {
  const n = needOzet(); if (n) return v.append(n);
  const oz = S.ozet;
  const ser = rowsAsObjects(oz.seriler);
  const sigs = ser.filter((r) => r.sinyal);
  const uyum = String(kpiVal("Bugünkü uyum") || "");
  const baz = oz.baz_bp?.kalman ?? oz.baz_bp?.fiyatlama;
  const k = (key, val, sub, cls) => h("div", { class: "kpi " + (cls || "") }, h("div", { class: "k" }, key), h("div", { class: "v" }, val), sub ? h("div", { class: "s" }, sub) : null);
  const rmse = kpiVal("Fiyatlama eğrisi RMSE");
  const bazPol = oz.baz_bp?.politika;
  v.append(h("div", { class: "kpis" },
    k("Fiyat günü", oz.meta.tarih_metin || oz.meta.tarih, `valör ${oz.meta.valor_metin || oz.meta.valor}`),
    k("Fiyatlama RMSE", rmse != null ? `${NF[1].format(rmse)} bp` : "-", "ağırlıklı", rmse > 30 ? "warn" : "good"),
    k("Kotasyonlu seri", kpiVal("Eğrideki tahvil") ?? "-", `iyi kotasyonlu: ${kpiVal("İyi kotasyonlu") ?? "-"}`),
    k("TLREF", oz.egri.tlref != null ? `%${NF[2].format(oz.egri.tlref)}` : "-", "gecelik, basit"),
    k("Kısa uç bazı", baz != null ? `${NF[0].format(baz)} bp` : "-", bazPol != null ? `TLREF'e göre · politika faizine göre ${NF[0].format(bazPol)} bp` : "ilk segment − TLREF", baz != null && Math.abs(baz) > 300 ? "warn" : ""),
    k("Sinyal", sigs.length, `${sigs.filter((r) => String(r.sinyal).startsWith("AL")).length} AL · ${sigs.filter((r) => String(r.sinyal).startsWith("SAT")).length} SAT`),
    k("Bugünkü uyum", uyum.startsWith("İYİ") ? "İYİ" : "KÖTÜ", uyum.startsWith("İYİ") ? `kötü gün: ${kpiVal("Geçmişte kötü") ?? "-"}` : uyum, uyum.startsWith("İYİ") ? "good" : "bad"),
  ));
  const fl = dateFlow(oz.tarih);
  if (fl) v.append(fl);
  const [cb, cc] = canvasBox("tall");
  const [sb, sc] = canvasBox("short");
  v.append(h("div", { class: "grid g21" },
    card("Nominal DİBS eğrisi", "Yeşil: iyi kotasyon · içi boş: geniş makas/son fiyat · kırmızı yıldız: gösterge · lacivert tire: modelin seri getirisi (kupon etkisi dahil) · koyu çizgi: sıfır faiz · yeşil-mavi noktalı: par getiri (kuponlu seriler bununla kıyaslanır) · mavi alan: Kalman %90 bandı.", cb),
    h("div", { class: "grid" },
      card("Fiyat kaynakları", "ISL1 fiyat gününde güncellendiyse ISL1, değilse BGN, o da değilse BVAL.", oz.fiyat_sayilari ? sb : h("div", { class: "muted" }, "Bu çalıştırmada fiyat çekimi yok (sentetik/CSV).")),
      card("Sinyaller", "z-skor ve maliyet filtresinden geçen seriler.", sigs.length ? dataTable({ columns: oz.seriler.columns, rows: oz.seriler.rows.filter((r) => r[oz.seriler.columns.indexOf("sinyal")]) },
        { cols: ["isin", "vadeye_yil", "gösterge_spread_avantaj_bp", "gösterge_spread_z", "sinyal"], filter: false, maxH: 260,
          labels: { vadeye_yil: "vade (y)", gösterge_spread_avantaj_bp: "avantaj bp", gösterge_spread_z: "z" }, render: { sinyal: sigTag },
          signColor: ["gösterge_spread_avantaj_bp"] }) : h("div", { class: "muted" }, "Bugün sinyal yok.")),
    )));
  curveChart(cc, oz);
  if (oz.fiyat_sayilari) srcChart(sc, oz.fiyat_sayilari);
  const ppk = oz.ppk && (oz.ppk.PPK_ima || Object.values(oz.ppk)[0]);
  const [fb, fc] = canvasBox();
  v.append(h("div", { class: "grid g2" },
    card("Piyasanın ima ettiği gecelik faiz yolu", "Gecelik forward: PPK tarihlerinde basamak yapar. Gri: TLREF · mor: politika faizi · kırmızı: fonlama. Kısa uçtaki fark bonoların pahalılığı/vade primini de içerir, yalnız politika beklentisi değildir.", fb),
    card("PPK başına ima edilen değişim", "Kalman varsa belirsizliğiyle (sd).", ppk ? dataTable(ppk, { filter: false, maxH: 300, signColor: ["ima_değişim_bp"] }) : h("div", { class: "muted" }, "Veri yok"))));
  fwdChart(fc, oz);
};

VIEWS.egri = (v) => {
  const n = needOzet(); if (n) return v.append(n);
  const oz = S.ozet;
  const [cb, cc] = canvasBox("tall");
  v.append(card("Eğri", "Fiyatlama eğrisi göstergelerden geçer (hedge için); adil değer eğrisi daha pürüzsüzdür (sinyal için). En uzun serinin vadesinden sonra forward düz tutulur.", cb));
  curveChart(cc, oz);
  const [fb, fc] = canvasBox();
  const [ub, uc] = canvasBox();
  v.append(h("div", { class: "grid g2" },
    card("Gecelik forward ve PPK basamakları", "İlk segment TLREF'e çok zayıf bağlıdır: bono varsa veriden, yoksa 'sonraki PPK'da değişim yok' önselinden gelir. TLREF ile fark 'kısa uç bazı'.", fb),
    card("Belirsizlik (Kalman bulutu)", "Vadeye göre sıfır faiz belirsizliği (1σ). Göstergelerde dar, veri boşluklarında geniş.", oz.egri.bant ? ub : h("div", { class: "muted" }, "Kalman kapalı"))));
  fwdChart(fc, oz);
  if (oz.egri.bant) uncChart(uc, oz);
  if (oz.gecmis) {
    const [hb, hc] = canvasBox();
    v.append(card("Geçmiş: fiyatlama eğrisi sıfır faizleri", "Kötü uyumlu günler ve en uzun serinin ötesi boş bırakılır.", hb));
    histChart(hc, oz);
  }
  const imgs = (oz.resimler || []).filter((x) => x.includes("bulut"));
  if (imgs.length) v.append(card("Bulut grafiği", "400 olası forward eğrisi (rapordaki PNG).", h("div", { class: "gallery" },
    imgs.map((x) => h("img", { src: `/cikti/${oz.klasor || ""}${x}?t=${Date.now()}` })))));
};

VIEWS.rc = (v) => {
  const n = needOzet(); if (n) return v.append(n);
  const oz = S.ozet;
  const [bb, bc] = canvasBox();
  v.append(card("Rich / cheap", "Çubuk: bugünkü gösterge spread'i − kendi ortalaması (bp). Yeşil AL, kırmızı SAT. Kötü uyumlu günler ve veri hataları ortalamaya girmez.", bb));
  rcChart(bc, oz, "gösterge_spread_avantaj_bp");
  let onlySig = false, onlyGood = true;
  const holder = h("div");
  const keyCols = ["isin", "ad", "vadeye_yil", "gösterge", "piyasa_getiri_%", "makas_bp", "fiyat_türü", "gösterge_spread_bp", "gösterge_spread_z",
    "gösterge_spread_avantaj_bp", "bulut_σ_bp", "z_bulutlu", "kalman_spread_bp", "taşıma_kayma_yıllık_bp", "sinyal", "olay"];
  let all = false;
  const draw = () => holder.replaceChildren(dataTable(oz.seriler, {
    cols: all ? null : keyCols, maxH: 620,
    rowFilter: (r) => (!onlySig || r.sinyal) && (!onlyGood || r.iyi_kotasyon),
    labels: { vadeye_yil: "vade (y)", "piyasa_getiri_%": "getiri %", gösterge_spread_bp: "spread bp", gösterge_spread_z: "z",
              gösterge_spread_avantaj_bp: "avantaj bp", "bulut_σ_bp": "bulut σ", kalman_spread_bp: "KF spread", carry_roll_bp: "carry+roll bp",
              "taşıma_kayma_yıllık_bp": "taşıma+kayma yıllık bp", fiyat_türü: "fiyat türü" },
    render: { sinyal: sigTag, gösterge: (x) => (x ? "★" : "") },
    signColor: ["gösterge_spread_avantaj_bp", "gösterge_spread_bp", "carry_roll_bp", "taşıma_kayma_yıllık_bp"],
    tools: [
      h("label", {}, h("input", { type: "checkbox", checked: onlyGood, onchange: (e) => { onlyGood = e.target.checked; draw(); } }), " yalnızca iyi kotasyon"),
      h("label", {}, h("input", { type: "checkbox", checked: onlySig, onchange: (e) => { onlySig = e.target.checked; draw(); } }), " yalnızca sinyal"),
      h("label", {}, h("input", { type: "checkbox", checked: all, onchange: (e) => { all = e.target.checked; draw(); } }), " tüm sütunlar"),
    ],
  }));
  draw();
  v.append(card("Seriler", null, holder));
};

VIEWS.likit = (v) => {
  const n = needOzet(); if (n) return v.append(n);
  const oz = S.ozet;
  const kim = Object.fromEntries(rowsAsObjects(oz.seriler).map((r) => [r.isin, r.kimlik]));
  const t = oz.likit ? { columns: ["kimlik", ...oz.likit.columns], rows: oz.likit.rows.map((r) => [kim[r[oz.likit.columns.indexOf("isin")]] || "", ...r]) } : null;
  v.append(card("Likit olmayan / bugün kotasyonu olmayan seriler", "Adil fiyat = eğri + serinin kendi spread'i (Kalman). Bant: %90. Bayat (BAYAT) seriler burada fiyatlanır.",
    dataTable(t, { cols: ["isin", "ad", "vadeye_yil", "son_iyi_kotasyon", "kaç_iş_günü_önce", "kf_adil_getiri_%", "kf_adil_temiz_fiyat",
      "kf_bant_±bp_%90", "bugün_piyasa_getiri_%", "kf_piyasa_eksi_adil_bp", "adil_temiz_fiyat", "bant_±bp_%90", "not"], maxH: 680,
      labels: { vadeye_yil: "vade (y)", kaç_iş_günü_önce: "kaç gün önce", "kf_adil_getiri_%": "adil getiri %", kf_adil_temiz_fiyat: "adil temiz fiyat",
                "kf_bant_±bp_%90": "±bp %90", "bugün_piyasa_getiri_%": "piyasa %", kf_piyasa_eksi_adil_bp: "piyasa − adil bp" },
      signColor: ["kf_piyasa_eksi_adil_bp"] })));
};

VIEWS.ppk = async (v) => {
  // PPK tarihleri (ayarlar) ------------------------------------------
  const f = (S.durum?.ayarlar || []).find((x) => x.key === "ppk_dates");
  let dates = (f?.value || []).slice();
  const chips = h("div", { class: "chips" });
  const drawChips = () => chips.replaceChildren(...dates.map((d, i) => h("span", { class: "chip" }, d,
    h("button", { title: "Sil", onclick: () => { dates.splice(i, 1); drawChips(); } }, "×"))));
  drawChips();
  const newDate = h("input", { type: "date" });
  v.append(card("PPK karar tarihleri", "TCMB PPK toplantılarının karar günleri. Eğrinin kısa ucu bu tarihlerde basamak yapar; kaydettikten sonra yeniden çalıştırın.",
    chips, h("div", { class: "row-actions", style: "margin-top:12px" }, newDate,
      h("button", { class: "btn", onclick: () => { if (newDate.value && !dates.includes(newDate.value)) { dates.push(newDate.value); dates.sort(); drawChips(); } } }, "+ Ekle"),
      h("span", { class: "spacer" }),
      h("button", { class: "btn primary", onclick: async () => {
        try { toast((await api("/api/ayarlar", { degerler: { ppk_dates: dates } })).mesaj); await loadDurum(); } catch (e) { toast(e.message, true); }
      } }, "Kaydet"))));
  // ima edilen yol ----------------------------------------------------
  if (S.ozet?.ppk) {
    const ppk = S.ozet.ppk;
    const ima = ppk.PPK_ima || null;
    const [fb, fc] = canvasBox();
    v.append(h("div", { class: "grid g2" },
      card("İma edilen gecelik faiz yolu", null, fb),
      card("PPK başına ima edilen değişim", "Kalman: belirsizliğiyle (sd, bp).", dataTable(ima, { filter: false, signColor: ["ima_değişim_bp"] }))));
    fwdChart(fc, S.ozet);
    for (const [name, t] of Object.entries(ppk)) {
      if (name === "PPK_ima" || !t) continue;
      v.append(card(name.replaceAll("_", " "), name.startsWith("PPK_KZ") ? "Senaryo başına seri K/Z." : null, dataTable(t, { maxH: 360 })));
    }
  }
  // senaryolar ---------------------------------------------------------
  try { S.scn = await api("/api/senaryolar"); } catch (e) { toast(e.message, true); }
  const rows = (S.scn?.satirlar || []).map((r) => ({ ...r }));
  const body = h("tbody");
  const drawRows = () => body.replaceChildren(...rows.map((r, i) => h("tr", {},
    h("td", {}, h("input", { type: "date", value: r.ppk_date, onchange: (e) => (r.ppk_date = e.target.value) })),
    h("td", {}, numInput({ value: r.change_bp, placeholder: "ör. -250", oninput: (e) => (r.change_bp = e.target.value) })),
    h("td", {}, numInput({ value: r.prob, placeholder: "ör. 0,25", oninput: (e) => (r.prob = e.target.value) })),
    h("td", { class: "del" }, h("button", { class: "btn small danger", onclick: () => { rows.splice(i, 1); drawRows(); } }, "×")))));
  drawRows();
  v.append(card("Desk PPK senaryoları (ppk_scenarios.csv)", "Her toplantı için olası kararlar (bp) ve olasılıkları. Olasılık boşsa piyasa-ima olasılıkları hesaplanır. Dosya boşsa sürpriz ızgarası kullanılır.",
    h("div", { class: "tbl-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "PPK tarihi"), h("th", {}, "değişim (bp)"), h("th", {}, "olasılık (0–1)"), h("th", {}))), body)),
    h("div", { class: "row-actions", style: "margin-top:12px" },
      h("button", { class: "btn", onclick: () => { rows.push({ ppk_date: dates.find((d) => d >= new Date().toISOString().slice(0, 10)) || "", change_bp: "0", prob: "" }); drawRows(); } }, "+ Satır"),
      h("span", { class: "spacer" }),
      h("button", { class: "btn primary", onclick: async () => {
        try { toast((await api("/api/senaryolar", { satirlar: rows })).mesaj); } catch (e) { toast(e.message, true); }
      } }, "Kaydet"))));
};

VIEWS.fiyat = (v) => {
  const n = needOzet(); if (n) return v.append(n);
  const oz = S.ozet;
  if (!oz.fiyat) return v.append(empty("Fiyat çekimi yok", "Bu sonuç Bloomberg fiyat çekimiyle üretilmemiş (sentetik ya da CSV). “Bloomberg: yalnızca fiyat kontrolü” ya da tam çalıştırma yapın."));
  const [sb, sc] = canvasBox("short");
  v.append(h("div", { class: "grid g21" },
    card("Kural", null, h("div", { class: "hint", style: "font-size:13.5px" },
      "Her kâğıt için: ISL1'in LAST_UPDATE_DT'si fiyat günüyse ISL1; eskiyse BGN'in LAST_UPDATE_DT'si fiyat günüyse BGN; o da eskiyse BVAL (tarihine bakılmaz). ",
      "Fiyat günü: bugün iş günüyse bugün, hafta sonu/tatilde son iş günü (Takvim sayfası). ",
      "BVAL da boşsa: eski fiyat varsa BAYAT (bugünkü eğriye girmez, adil fiyatı Likit olmayan sayfasında), hiç fiyat yoksa YOK. ",
      "Bonolarda kaynak fiyat yerine basit faiz verirse (ör. 34,00) model fiyata çevirir: 'kotasyon' ve 'modelin_fiyatı' sütunları. ",
      "Aynı kural, output klasöründeki fiyat_kontrol Excel'inde Bloomberg BDP formülleriyle de uygulanır.")),
    card("Dağılım", null, sb)));
  srcChart(sc, oz.fiyat_sayilari || {});
  const c = oz.fiyat.columns;
  const pcs = [...new Set(c.filter((x) => x.endsWith("_güncelleme")).map((x) => x.replace("_güncelleme", "")))];
  const cols = ["isin", "kaynak", "fiyat", "kotasyon", "modelin_fiyatı", "fiyat_tarihi", ...pcs.flatMap((p) => [`${p}_güncelleme`, `${p}_fiyat`]), "son_bilinen_tarih", "neden"];
  v.append(card("Kâğıt bazında", "Python'un her kaynaktan gördüğü son güncelleme tarihi ve fiyat; seçim nedeni.",
    dataTable(oz.fiyat, { cols, maxH: 640, render: { kaynak: srcTag } })));
};

VIEWS.kalite = (v) => {
  const n = needOzet(); if (n) return v.append(n);
  const oz = S.ozet;
  const t = oz.kalite;
  const bad = t ? t.rows.filter((r) => r[t.columns.indexOf("durum")] === "KÖTÜ").length : 0;
  const scr = t ? t.rows.filter((r) => r[t.columns.indexOf("ayıklanan_veri_hatası")]).length : 0;
  const jf = t ? t.columns.indexOf("faizden_fiyata_çevrilen") : -1;
  const conv = jf >= 0 ? t.rows.filter((r) => r[jf]).length : 0;
  v.append(h("div", { class: "kpis" },
    h("div", { class: "kpi " + (bad ? "warn" : "good") }, h("div", { class: "k" }, "Kötü uyumlu gün"), h("div", { class: "v" }, `${bad} / ${t ? t.rows.length : 0}`), h("div", { class: "s" }, "spread istatistiğine, z-skora, backtest'e ve Kalman'a girmedi")),
    h("div", { class: "kpi " + (scr ? "warn" : "good") }, h("div", { class: "k" }, "Veri hatası ayıklanan gün"), h("div", { class: "v" }, scr), h("div", { class: "s" }, "vadeye yakın bayat bono, aralık dışı getiri…")),
    h("div", { class: "kpi" }, h("div", { class: "k" }, "Faizden fiyata çevrilen gün"), h("div", { class: "v" }, conv), h("div", { class: "s" }, "kaynak bonoda fiyat yerine basit faiz vermiş")),
    h("div", { class: "kpi" }, h("div", { class: "k" }, "Kısa uç bazı (bugün)"), h("div", { class: "v" }, oz.baz_bp?.kalman != null ? `${NF[0].format(oz.baz_bp.kalman)} bp` : "-"), h("div", { class: "s" }, "ilk segment − TLREF (Kalman)"))));
  if (oz.gecmis) {
    const [bb, bc] = canvasBox();
    v.append(card("Kısa uç bazı, bono primi ve uyum hatası (geçmiş)", "Baz: eğrinin bugün→ilk PPK segmenti ile TLREF farkı. Noktalı günlerde ilk segmentte vadesi dolan bono var, baz veriden ölçüldü; aradaki günlerde son ölçüm taşınır (çıpa = TLREF + son baz). Bono primi: kuponsuzların eğriye göre ortak spread'i (− = pahalı).", bb));
    basisChart(bc, oz);
  }
  v.append(card("Günlük uyum kalitesi", "Önce kötü günler ve veri hatası olan günler. “En çok sapan 3 seri” kötü günün nedenini gösterir.",
    dataTable(t, { maxH: 600, render: { durum: (x) => h("span", { class: "tag " + (x === "KÖTÜ" ? "kotu" : "iyi") }, x) } })));
};

// ---------------------------------------------------------------------- fonlama / taşıma
function fonChart(canvas, rows) {
  const ser = rows.filter((r) => r["başabaş_kayma_dahil_bp"] != null || r["taşıma_TL_1mn"] != null).sort((a, b) => a.vadeye_yıl - b.vadeye_yıl);
  const val = (r) => (r["başabaş_kayma_dahil_bp"] != null ? r["başabaş_kayma_dahil_bp"] : null);
  return chart(canvas, { type: "bar", data: { labels: ser.map((r) => `${NF[1].format(r.vadeye_yıl)}y`), datasets: [
    { label: "Başabaş (kayma dahil, bp)", data: ser.map(val),
      backgroundColor: ser.map((r) => r.fonlamaya_göre === "UCUZ" ? COL.green : r.fonlamaya_göre === "PAHALI" ? COL.red : "#94a3b8") },
    { label: "Toplam avantaj (başabaş + model, bp)", data: ser.map((r) => r.toplam_avantaj_bp), type: "line", showLine: false,
      pointStyle: "rectRot", pointRadius: 5, borderColor: COL.navy, backgroundColor: COL.navy },
  ] }, options: { maintainAspectRatio: false, plugins: { legend: { position: "bottom" }, tooltip: { callbacks: {
    title: (c) => { const r = ser[c[0].dataIndex]; return `${r.isin} (${NF[2].format(r.vadeye_yıl)} y)`; },
    label: (c) => { const r = ser[c.dataIndex];
      return c.datasetIndex === 0 ? [`başabaş ${r["başabaş_kayma_dahil_bp"] != null ? NF[0].format(r["başabaş_kayma_dahil_bp"]) : "-"} bp (kaymasız ${r["başabaş_bp"] != null ? NF[0].format(r["başabaş_bp"]) : "-"})`,
        `taşıma+kayma ${NF[0].format(r["toplam_TL_1mn"] ?? 0)} TL / 1 mn`, `getiri − fonlama ${r.getiri_eksi_fonlama_bp != null ? NF[0].format(r.getiri_eksi_fonlama_bp) : "-"} bp`]
        : `toplam avantaj ${r.toplam_avantaj_bp != null ? NF[0].format(r.toplam_avantaj_bp) : "-"} bp`; } } } },
    scales: { y: { title: { display: true, text: "bp (+ fonlamaya göre ucuz)" } } } } });
}

const MODEL_KISA = { otomatik: "Otomatik", RY: "Görüş yok", "VADELİ": "Vadeli", ORT: "Ort. dönüş", TIMESFM: "TimesFM" };
const MODEL_AD = { otomatik: "Otomatik (geri teste göre)", RY: "Rastgele yürüyüş (görüş yok)", "VADELİ": "Vadeli (eğrinin ima ettiği)",
  ORT: "Ortalamaya dönüş", TIMESFM: "TimesFM 2.5" };
function modelSelect(f, onchange) {
  const canli = Object.keys(S.ozet?.tahmin?.canli || {});
  const opts = ["otomatik", ...["RY", "VADELİ", "ORT", "TIMESFM"].filter((m) => canli.includes(m))];
  if (!opts.includes(f.model)) f.model = "otomatik";
  return h("select", { title: "Beklenen eğri hareketi hangi modelden gelsin", onchange: (e) => { f.model = e.target.value; onchange(); } },
    opts.map((m) => h("option", { value: m, selected: f.model === m }, MODEL_AD[m] || m)));
}
const tagUP = (x) => x ? h("span", { class: "tag " + (x === "UCUZ" ? "al" : x === "PAHALI" ? "sat" : "src") }, x) : "";

function expChart(canvas, rows) {
  const ser = rows.filter((r) => r.beklenen_toplam_TL_1mn != null).sort((a, b) => a.vadeye_yıl - b.vadeye_yıl);
  return chart(canvas, { type: "bar", data: { labels: ser.map((r) => `${NF[1].format(r.vadeye_yıl)}y`), datasets: [
    { label: "taşıma + kayma", data: ser.map((r) => r.toplam_TL_1mn), backgroundColor: "#94a3b8", stack: "s" },
    { label: "eğri hareketi", data: ser.map((r) => r.beklenen_eğri_TL_1mn), backgroundColor: COL.orange, stack: "s" },
    { label: "spread kapanışı", data: ser.map((r) => r.spread_kapanışı_TL_1mn), backgroundColor: COL.teal, stack: "s" },
    { label: "toplam beklenti", data: ser.map((r) => r.beklenen_toplam_TL_1mn), type: "line", showLine: false, pointRadius: 5,
      pointStyle: "circle", borderColor: COL.navy, backgroundColor: ser.map((r) => r.beklentiye_göre === "UCUZ" ? COL.green : r.beklentiye_göre === "PAHALI" ? COL.red : COL.navy) },
  ] }, options: { maintainAspectRatio: false, plugins: { legend: { position: "bottom" }, tooltip: { mode: "index", intersect: false, callbacks: {
    title: (c) => { const r = ser[c[0].dataIndex]; return `${r.isin} (${NF[2].format(r.vadeye_yıl)} y) · fonlamaya göre ${r.fonlamaya_göre || "-"} · beklentiye göre ${r.beklentiye_göre || "-"}`; },
    label: (c) => `${c.dataset.label}: ${NF[0].format(c.raw ?? 0)} TL`,
    footer: (c) => { const r = ser[c[0].dataIndex]; return r.yorum || ""; } } } },
    scales: { x: { stacked: true }, y: { stacked: true, title: { display: true, text: "TL / 1 mn nominal, ufuk sonu" } } } } });
}

VIEWS.fonlama = (v) => {
  const n = needOzet(); if (n) return v.append(n);
  const oz = S.ozet;
  if (!oz.tasima_girdi) return v.append(empty("Fonlama girdisi yok", "Bu sonuç eski sürümle üretilmiş. Modeli bir kez çalıştırın (sağ üst: Bloomberg: eğri)."));
  const f = fonState();
  const inp = oz.tasima_girdi;
  const valor = inp.valör;
  const ppkNext = (oz.tarih?.sonraki_ppk) || (inp.ppk || []).find((d) => d >= valor);
  const daysTo = (d) => Math.max(1, Math.round((new Date(d) - new Date(valor)) / 864e5) + 1);
  const res = h("div");
  const kp = h("div", { class: "kpis" });
  const [cbx, cc] = canvasBox();
  let timer = null;
  const spreadIn = numInput({ value: f.spread, style: "width:110px", oninput: (e) => { f.spread = e.target.value; later(); } });
  const ufukIn = numInput({ value: f.ufuk, style: "width:90px", oninput: (e) => { f.ufuk = e.target.value; later(); } });
  const oranIn = numInput({ value: f.oran, placeholder: "% basit", style: "width:110px", oninput: (e) => { f.oran = e.target.value; later(); } });
  const oranBox = h("label", { style: f.taban === "sabit" ? "" : "display:none" }, "oran ", oranIn);
  const tabanSel = h("select", { onchange: (e) => { f.taban = e.target.value; oranBox.style.display = f.taban === "sabit" ? "" : "none"; later(); } },
    [["tlref", `TLREF (%${inp.tlref_pct != null ? NF[2].format(inp.tlref_pct) : "-"})`], ["politika", `Politika faizi (%${inp.politika_pct != null ? NF[2].format(inp.politika_pct) : "-"})`], ["sabit", "Sabit oran"]]
      .map(([k, l]) => h("option", { value: k, selected: f.taban === k }, l)));
  const quick = (lab, d) => h("button", { class: "btn small", onclick: () => { f.ufuk = d; ufukIn.value = d; later(0); } }, lab);
  const spQuick = (x) => h("button", { class: "btn small", onclick: () => { f.spread = x; spreadIn.value = x; later(0); } }, `${x > 0 ? "+" : ""}${x}`);
  v.append(card("Fonlama", "Pozisyon gecelik repo ile fonlanır: fonlama = taban ± spread (basit, her gün yenilenir). Ufuk içindeki kupon/itfa fonlamayı azaltır.",
    h("div", { class: "fon-form" },
      h("label", {}, "Taban ", tabanSel), h("label", {}, "± bp ", spreadIn), h("span", { class: "chips" }, [-100, -50, 0, 50, 100].map(spQuick)), oranBox,
      h("span", { class: "fsep2" }),
      h("label", {}, "Ufuk (gün) ", ufukIn),
      h("span", { class: "chips" }, quick("1 gün", 1), quick("1 hafta", 7), quick("1 ay", 30), quick("3 ay", 91),
        ppkNext ? quick(`İlk PPK (${daysTo(ppkNext)} g)`, daysTo(ppkNext)) : null),
      h("span", { class: "fsep2" }),
      h("label", {}, "Eğri beklentisi ", modelSelect(f, () => later(0))),
      h("span", { class: "spacer" }),
      h("button", { class: "btn", title: "Excel raporundaki Fonlama_Taşıma sayfası ve rich/cheap carry sütunları bu değerlerle hesaplanır",
        onclick: async () => {
          if (f.taban !== "tlref") return toast("Rapor varsayılanı TLREF tabanlıdır; tabanı TLREF seçip kaydedin.", true);
          try { toast((await api("/api/ayarlar", { degerler: { funding_spread_bp: f.spread, carry_horizon_days: f.ufuk } })).mesaj + " — bir sonraki çalıştırmada rapora girer"); } catch (e) { toast(e.message, true); }
        } }, "Rapor varsayılanı yap"))));
  v.append(kp);
  v.append(card("Seriler: fonlamaya göre ucuz / pahalı", "Çubuk: kayma dahil başabaş — ufuk sonunda getiri bu kadar yükselirse kâr/zarar sıfır. Yeşil = pozitif taşıma (ucuz), kırmızı = negatif (pahalı). Lacivert: başabaş + modelin rich/cheap avantajı.", cbx));
  const [ebx, ecc] = canvasBox();
  v.append(card("Beklentiye göre: ufuk K/Z bileşenleri (TL / 1 mn nominal)", "Gri: taşıma + kayma (eğri olduğu gibi kalırsa). Turuncu: beklenen eğri hareketi (seçilen tahmin modeli). Yeşil-mavi: spread kapanışı. Lacivert nokta: toplam beklenti. Gri çubuk eksi olsa da toplam artıdaysa 'pahalı ama alınabilir'.", ebx));
  v.append(res);
  v.append(card("Nasıl okunur", null, h("div", { class: "hint", style: "font-size:13px;line-height:1.55" },
    h("div", {}, h("b", {}, "taşıma: "), "getiri değişmezse ufuk sonundaki kâr/zarar (1 mn TL nominal). Fonlama kirli fiyat üzerinden işler."),
    h("div", {}, h("b", {}, "kayma: "), "eğri bugünkü şekliyle kalırsa vade kısaldıkça getirinin değişmesinden gelen kâr/zarar (serinin eğriye spread'i sabit)."),
    h("div", {}, h("b", {}, "başabaş: "), "ufuk sonunda getiri bugünkünden bu kadar bp yükselirse kâr/zarar sıfır. + = fonlamaya göre ucuz; − = pahalı (getiri en az o kadar düşmeli)."),
    h("div", {}, h("b", {}, "getiri − fonlama: "), "serinin bileşik getirisi ile fonlamanın bileşik eşdeğeri arasındaki fark (kaba gösterge)."),
    h("div", {}, h("b", {}, "toplam avantaj: "), "kayma dahil başabaş + modelin rich/cheap avantajı (eğriye göre ucuzluk, Rich/cheap sayfası)."),
    h("div", {}, h("b", {}, "NÖTR: "), "başabaş makasın yarısından (en az 2 bp) küçük."),
    h("div", {}, h("b", {}, "beklenen (fonlamaya göre değil, beklentiye göre): "), "taşıma + kayma + eğri hareketi (seçilen tahmin modeli, Eğri tahmini sayfası) + spread kapanışı (eğriye göre ucuz/pahalı serinin yarı ömürle eğriye dönmesi). ",
      "'Pahalı ama alınabilir' = taşıması eksi ama beklenen getiri düşüşü bunu karşılıyor. Model geri testte rastgele yürüyüşü geçemiyorsa eğri hareketi 0 alınır."))));

  async function calc() {
    const q = new URLSearchParams({ spread: f.spread, ufuk: f.ufuk, taban: f.taban, oran: f.oran || "", model: f.model || "otomatik" });
    try {
      const r = await api(`/api/fonlama?${q}`);
      S.fonSonuc = r;
      const o = r.ozet;
      const kk = (key, val, sub, cls) => h("div", { class: "kpi " + (cls || "") }, h("div", { class: "k" }, key), h("div", { class: "v" }, val), sub ? h("div", { class: "s" }, sub) : null);
      kp.replaceChildren(
        kk("Fonlama", `%${NF[2].format(o.fonlama_basit_pct)}`, `${o.taban} ${o.spread_bp >= 0 ? "+" : "−"}${NF[0].format(Math.abs(o.spread_bp))} bp · basit gecelik`),
        kk("Bileşik eşdeğer", `%${NF[2].format(o.fonlama_bileşik_pct)}`, "seri getirileriyle kıyas için"),
        kk("Ufuk", `${o.ufuk_gun} gün`, `valör ${o.valör} → ${o.ufuk_sonu}`),
        kk("Ucuz (pozitif taşıma)", o.ucuz, `${o.seri} serinin`, o.ucuz ? "good" : ""),
        kk("Pahalı (negatif taşıma)", o.pahalı, `nötr: ${o.nötr}`, o.pahalı ? "warn" : ""),
        kk("Eğri beklentisi", MODEL_KISA[o.tahmin_modeli] || o.tahmin_modeli,
          o.tahmin_modeli === "RY" ? "rastgele yürüyüş: getiri değişmez varsayılır" : `geri test becerisi %${NF[0].format(o["seçilen_beceri_%"] || 0)} · ${o.ufuk_iş_günü} iş günü`),
        kk("Pahalı ama alınabilir", o.pahalı_ama_alınabilir ?? 0, `beklentiye göre ucuz: ${o.beklentiye_göre_ucuz ?? 0}`, o.pahalı_ama_alınabilir ? "good" : ""));
      destroyCharts();
      fonChart(cc, rowsAsObjects(r.tablo));
      expChart(ecc, rowsAsObjects(r.tablo));
      res.replaceChildren(card("Tablo", "Sütun başlığına tıklayarak sıralayın.", dataTable(r.tablo, {
        cols: ["isin", "vadeye_yıl", "getiri_%", "getiri_eksi_fonlama_bp", "taşıma_kayma_yıllık_bp", "taşıma_TL_1mn", "kayma_TL_1mn", "toplam_TL_1mn",
               "başabaş_bp", "başabaş_kayma_dahil_bp", "model_avantaj_bp", "toplam_avantaj_bp", "fonlamaya_göre",
               "beklenen_eğri_bp", "beklenen_eğri_TL_1mn", "spread_kapanışı_TL_1mn", "beklenen_toplam_TL_1mn", "beklenen_yıllık_bp",
               "risk_1σ_TL_1mn", "beklentiye_göre", "yorum", "sinyal", "fiyat", "not"],
        maxH: 640, labels: { vadeye_yıl: "vade (y)", "getiri_%": "getiri %", getiri_eksi_fonlama_bp: "getiri − fonlama bp",
          "taşıma_kayma_yıllık_bp": "taşıma+kayma yıllık bp", "taşıma_TL_1mn": "taşıma TL/1mn", "kayma_TL_1mn": "kayma TL/1mn", "toplam_TL_1mn": "toplam TL/1mn", "başabaş_bp": "başabaş bp",
          "başabaş_kayma_dahil_bp": "başabaş (kayma dahil) bp", model_avantaj_bp: "model avantajı bp", toplam_avantaj_bp: "toplam avantaj bp",
          fonlamaya_göre: "fonlamaya göre", fiyat: "fiyat kaynağı", beklenen_eğri_bp: "beklenen getiri değişimi bp",
          beklenen_eğri_TL_1mn: "eğri hareketi TL/1mn", spread_kapanışı_TL_1mn: "spread kapanışı TL/1mn",
          beklenen_toplam_TL_1mn: "BEKLENEN TL/1mn", beklenen_yıllık_bp: "beklenen yıllık bp", "risk_1σ_TL_1mn": "risk 1σ TL/1mn",
          beklentiye_göre: "beklentiye göre" },
        render: { fonlamaya_göre: tagUP, beklentiye_göre: tagUP, sinyal: sigTag },
        signColor: ["getiri_eksi_fonlama_bp", "taşıma_kayma_yıllık_bp", "taşıma_TL_1mn", "kayma_TL_1mn", "toplam_TL_1mn", "başabaş_bp", "başabaş_kayma_dahil_bp", "model_avantaj_bp", "toplam_avantaj_bp",
          "beklenen_eğri_TL_1mn", "spread_kapanışı_TL_1mn", "beklenen_toplam_TL_1mn", "beklenen_yıllık_bp"] })));
    } catch (e) { res.replaceChildren(empty("Hesaplanamadı", e.message)); }
  }
  function later(ms = 350) { clearTimeout(timer); timer = setTimeout(calc, ms); }
  calc();
};

// ---------------------------------------------------------------------- eğri tahmini
function addBizDays(iso, n) {
  const d = new Date(iso + "T12:00:00");
  const out = [];
  while (out.length < n) { d.setDate(d.getDate() + 1); if (d.getDay() !== 0 && d.getDay() !== 6) out.push(d.toISOString().slice(0, 10)); }
  return out;
}
const MODEL_COL = { RY: COL.grey, "VADELİ": COL.orange, ORT: COL.teal, TIMESFM: COL.purple };

VIEWS.tahmin = (v) => {
  const n = needOzet(); if (n) return v.append(n);
  const T = S.ozet.tahmin;
  if (!T) return v.append(empty("Tahmin yok", "Bu sonuç eski sürümle üretilmiş ya da tahmin hesaplanamadı. Modeli bir kez çalıştırın."));
  const k = (key, val, sub, cls) => h("div", { class: "kpi " + (cls || "") }, h("div", { class: "k" }, key), h("div", { class: "v" }, val), sub ? h("div", { class: "s" }, sub) : null);
  const tfmOk = String(T.timesfm || "").startsWith("çalıştı");
  v.append(h("div", { class: "kpis" },
    k("Tahmin tarihi", T.tarih, `${T.baslangic_sayisi} geri test başlangıcı`),
    ...T.ufuklar.map((u) => { const sc = T.secim[String(u)] || {}; const ry = sc.model === "RY";
      return k(`${u} iş günü`, MODEL_KISA[sc.model] || sc.model, ry ? (sc.not || "hiçbir model RY'yi geçemedi") : `${MODEL_AD[sc.model] || sc.model} · RY'ye göre beceri %${NF[0].format(sc["beceri_%"] || 0)}`, ry ? "" : "good"); }),
    k("TimesFM", tfmOk ? "çalıştı" : "yok", T.timesfm, tfmOk ? "good" : "warn")));
  const f = { tenor: T.vadeler.includes("2Y") ? "2Y" : T.vadeler[0], model: "hepsi", gun: 160 };
  const [cb, cc] = canvasBox("tall");
  const tenorSel = h("select", { onchange: (e) => { f.tenor = e.target.value; draw(); } }, T.vadeler.map((t) => h("option", { value: t, selected: t === f.tenor }, t)));
  const models = Object.keys(T.canli);
  const modelSel = h("select", { onchange: (e) => { f.model = e.target.value; draw(); } },
    [h("option", { value: "hepsi" }, "tüm modeller (bant: seçilen)"), ...models.map((m) => h("option", { value: m }, MODEL_AD[m] || m))]);
  const daySel = h("select", { onchange: (e) => { f.gun = +e.target.value; draw(); } }, [60, 120, 160, 250].map((x) => h("option", { value: x, selected: x === f.gun }, `son ${x} gün`)));
  const info = h("div", { class: "hint" });
  v.append(card("Par getiri: geçmiş ve sonraki 60 iş günü", "Fiyatlama eğrisinin sabit vadeli par getirisi (yıllık bileşik). Çizgiler: modellerin yolu. Bant: %10–%90 (TimesFM'de modelin kendi kantilleri, diğerlerinde geçmiş değişimlerin dağılımı).",
    h("div", { class: "fon-form", style: "margin-bottom:10px" }, h("label", {}, "Vade ", tenorSel), h("label", {}, "Model ", modelSel), h("label", {}, "Geçmiş ", daySel)), cb, info));
  function draw() {
    destroyCharts();
    const g = T.gecmis;
    const nH = Math.min(f.gun, g.tarih.length);
    const hd = g.tarih.slice(-nH), hy = g[f.tenor].slice(-nH);
    const fut = addBizDays(T.tarih, T.max_ufuk);
    const labels = [...hd, ...fut];
    const pad = (arr) => [...Array(nH - 1).fill(null), T.son[f.tenor], ...arr];
    const bandM = f.model !== "hepsi" ? f.model : (T.secim["20"]?.model && T.canli[T.secim["20"].model] ? T.secim["20"].model : models[0]);
    const bp = T.canli[bandM]?.[f.tenor];
    const ds = [{ label: `${f.tenor} par getiri`, data: [...hy, ...Array(fut.length).fill(null)], borderColor: COL.navy, borderWidth: 2, pointRadius: 0 }];
    if (bp) {
      ds.push({ label: `%90 (${MODEL_AD[bandM] || bandM})`, data: pad(bp.q90), borderColor: "transparent", pointRadius: 0, fill: "+1", backgroundColor: COL.band });
      ds.push({ label: "%10", data: pad(bp.q10), borderColor: "transparent", pointRadius: 0 });
    }
    for (const m of models) {
      if (f.model !== "hepsi" && m !== f.model) continue;
      const p = T.canli[m]?.[f.tenor]; if (!p) continue;
      ds.push({ label: MODEL_AD[m] || m, data: pad(p.yol), borderColor: MODEL_COL[m] || COL.blue, borderWidth: 2, pointRadius: 0, borderDash: m === "RY" ? [4, 4] : [] });
    }
    chart(cc, { type: "line", data: { labels, datasets: ds }, options: { maintainAspectRatio: false, spanGaps: true,
      plugins: { legend: { position: "bottom", labels: { filter: (it) => it.text !== "%10" } },
        tooltip: { mode: "index", intersect: false, filter: (it) => it.raw != null && it.dataset.label !== "%10" } },
      scales: { x: { ticks: { maxTicksLimit: 12 } }, y: { title: { display: true, text: "% (yıllık bileşik)" } } } } });
    const rows = T.ufuklar.map((u) => {
      const parts = models.map((m) => { const p = T.canli[m]?.[f.tenor]; return p && T.son[f.tenor] != null ? `${m} ${NF[0].format((p.yol[u - 1] - T.son[f.tenor]) * 100)}` : null; }).filter(Boolean);
      return `${u} gün: ${parts.join(" · ")} bp`;
    });
    info.replaceChildren(h("div", {}, `Bugün ${f.tenor}: %${T.son[f.tenor] != null ? NF[2].format(T.son[f.tenor]) : "-"}. Beklenen değişim — `, rows.join("  |  ")));
  }
  draw();
  const bt = { columns: ["model", "ufuk_gün", "MAE_bp", "beceri_yüzde", "yön_isabeti_yüzde", "n"], rows: (T.geri_test || []).map((r) => [r.model, r.ufuk_gün, r.MAE_bp, r.beceri_yüzde, r.yön_isabeti_yüzde, r.n]) };
  const btv = { columns: ["model", "ufuk_gün", "vade", "MAE_bp", "RY_MAE_bp", "beceri_%", "yön_isabeti_%", "n"], rows: (T.geri_test_vade || []).map((r) => [r.model, r.ufuk_gün, r.vade, r.MAE_bp, r.RY_MAE_bp, r["beceri_%"], r["yön_isabeti_%"], r.n]) };
  v.append(h("div", { class: "grid g2" },
    card("Geri test (tüm vadelerin ortalaması)", "Her başlangıç gününde yalnız o güne kadarki veriyle tahmin, ufuk sonundaki gerçekleşmeyle kıyas. beceri = 1 − MAE / MAE(rastgele yürüyüş). Sıfırın altı: modelsiz tahminden kötü. Yön isabeti %50 civarı = yazı tura.",
      dataTable(bt, { filter: false, maxH: 420, labels: { ufuk_gün: "ufuk (iş g.)", MAE_bp: "ort. mutlak hata bp", beceri_yüzde: "beceri %", yön_isabeti_yüzde: "yön isabeti %" },
        signColor: ["beceri_yüzde"], render: { model: (x) => MODEL_AD[x] || x } })),
    card("Geri test: vade bazında", null, dataTable(btv, { maxH: 420, labels: { ufuk_gün: "ufuk", "beceri_%": "beceri %", "yön_isabeti_%": "yön %" }, signColor: ["beceri_%"] }))));
  v.append(card("Nasıl okunur — dürüst değerlendirme", null, h("div", { class: "hint", style: "font-size:13px;line-height:1.6" },
    h("div", {}, h("b", {}, "Soru: "), "bugün fonlamaya göre pahalı bir kâğıt, getiri ufuk içinde yeterince düşecekse yine de alınır. Bunun için 'getiri ne kadar değişir' beklentisi gerekir; Fonlama ve Portföy sayfaları bu beklentiyi taşıma + kaymaya ekler."),
    h("div", {}, h("b", {}, "Rastgele yürüyüş: "), "getiri değişmez. Faiz getirileri kısa vadede çoğunlukla buna çok yakındır; bir model bunu geçemiyorsa ona güvenmek gizli bir faiz görüşü almaktır. Seçim bu yüzden geri teste bağlı: hiçbir model en az %3 beceri göstermezse beklenen eğri hareketi 0."),
    h("div", {}, h("b", {}, "Vadeli: "), "piyasanın bugün fiyatladığı yol (forward). Doğruysa fonlama üstü beklenen getiri yalnız eğrinin kendi kısa faizi − fonlamadır. PPK beklentileri yerindeyse iyi çalışır, sürprizde bozulur."),
    h("div", {}, h("b", {}, "Ortalamaya dönüş: "), "son 120 günün AR(1)'i. Dönemsel yüksek/düşük seviyelerin geri gelmesini bekler; trendli dönemlerde kötüdür."),
    h("div", {}, h("b", {}, "TimesFM 2.5: "), "Google'ın genel amaçlı zaman serisi modeli (200M parametre, Apache-2.0). Yalnız seri geçmişine bakar; PPK takvimini, enflasyonu, TCMB/Hazine akışını bilmez. 6_TimesFM_Kur.bat ile ayrı bir Python 3.11 ortamına kurulur. TimesFM 3.0 ağırlıkları ticari kullanıma kapalı olduğu için 2.5 kullanılır."),
    h("div", {}, h("b", {}, "Daha iyi tahmin için gereken: "), "en az 1–2 yıl temiz günlük eğri geçmişi (şu an ", String(T.gecmis?.tarih?.length || 0), " gün), PPK sürpriz geçmişi, TCMB/Hazine olayları ve swap/OIS eğrisi gibi dış değişkenler. Bunlar olmadan tek seri tahmininin RY'yi anlamlı geçmesi beklenmemeli."))));
};

// ---------------------------------------------------------------------- portföy
function parsePaste(txt) {
  const out = [];
  for (const line of String(txt).split(/\r?\n/)) {
    const t = line.trim(); if (!t) continue;
    let parts = t.split(/\t|;/).map((x) => x.trim()).filter(Boolean);
    if (parts.length < 2) { const m = t.match(/^(\S+)\s+(.+)$/); parts = m ? [m[1], m[2]] : [t]; }
    if (parts.length < 2) continue;
    if (/^(isin|kağıt|kagit|seri|kod)$/i.test(parts[0])) continue;
    out.push({ isin: parts[0].toUpperCase(), nominal: parts[1] });
  }
  return out;
}
const tlFmt = (x) => (x == null || !isFinite(x)) ? "-" : NF[0].format(Math.abs(x) < 0.5 ? 0 : x);
const kTL = (x) => (x == null || !isFinite(x)) ? "-" : (Math.abs(x) >= 1e6 ? `${NF[2].format(x / 1e6)} mn TL` : `${NF[0].format(x)} TL`);
const actTag = (x) => x ? h("span", { class: "tag " + (/ARTIR|^AL/.test(x) ? "al" : /SAT|AZALT/.test(x) ? "sat" : "src") }, x) : "";

VIEWS.portfoy = async (v) => {
  let P;
  try { P = await api("/api/portfoy"); } catch (e) { return v.append(empty("Okunamadı", e.message)); }
  const rows = (P.satirlar || []).map((r) => ({ isin: r.isin, nominal: NF[0].format(r.nominal) }));
  const known = Object.fromEntries((P.isinler || []).map((x) => [x.isin, x]));
  const byId = Object.fromEntries((P.isinler || []).filter((x) => x.kimlik).map((x) => [String(x.kimlik).toUpperCase(), x]));
  const dl = h("datalist", { id: "isinList" }, (P.isinler || []).map((x) => h("option", { value: x.isin }, `${x.ad || ""} ${x.vade || ""}`)));
  const body = h("tbody");
  const tot = h("span", { class: "muted" });
  const numOf = (s) => { const t = String(s).replace(/\s/g, ""); if (/^-?[\d.]+$/.test(t) && (t.split(".").length > 2 || /\.\d{3}$/.test(t))) return +t.replace(/\./g, "");
    if (/^-?[\d.]+,\d+$/.test(t)) return +t.replace(/\./g, "").replace(",", "."); const x = +t.replace(",", "."); return isFinite(x) ? x : NaN; };
  const draw = () => {
    body.replaceChildren(...rows.map((r, i) => {
      const inf = known[r.isin] || byId[r.isin];
      return h("tr", {},
        h("td", {}, h("input", { type: "text", value: r.isin, list: "isinList", placeholder: "TRT...", style: "width:170px;font-weight:600",
          onchange: (e) => { r.isin = e.target.value.trim().toUpperCase(); draw(); } })),
        h("td", {}, h("input", { type: "text", value: r.nominal, placeholder: "ör. 25.000.000 ya da 25mn", style: "width:170px;text-align:right",
          onchange: (e) => { r.nominal = e.target.value.trim(); draw(); } })),
        h("td", { class: "muted" }, inf ? `${inf.isin !== r.isin ? inf.isin + " · " : ""}${inf.ad || ""} · ${inf.vade || ""}` : (r.isin ? (P.isinler ? "modelde yok" : "") : "")),
        h("td", { class: "del" }, h("button", { class: "btn small danger", title: "Sil", onclick: () => { rows.splice(i, 1); draw(); } }, "×")));
    }));
    const s = rows.reduce((a, r) => a + (isFinite(numOf(r.nominal)) ? numOf(r.nominal) : 0), 0);
    tot.textContent = `${rows.length} satır · toplam ≈ ${NF[0].format(s)} TL nominal`;
  };
  draw();
  const paste = h("textarea", { rows: 4, style: "width:100%", placeholder: "Excel'den iki sütunu (ISIN | nominal) kopyalayıp buraya yapıştırın. Her satır: TRT130928T38<TAB>25.000.000" });
  const save = async () => {
    try { toast((await api("/api/portfoy", { satirlar: rows.filter((r) => r.isin || r.nominal) })).mesaj); render(); } catch (e) { toast(e.message, true); }
  };
  v.append(h("div", { class: "grid g21" },
    card("Stoklar (portfoy.csv)", "Sol sütun kâğıt ISIN'i (BOND.xlsx kimliği de olur), sağ sütun nominal TL. 25.000.000, 25mn, 2,5 milyon biçimleri okunur. Aynı ISIN iki kez girilirse toplanır. Dosya kurulum klasöründe kalır, güncellemede silinmez.",
      dl, h("div", { class: "tbl-wrap", style: "max-height:460px" }, h("table", {}, h("thead", {}, h("tr", {},
        h("th", {}, "Kâğıt (ISIN)"), h("th", { class: "num" }, "Nominal (TL)"), h("th", {}, "Bilgi"), h("th", {}))), body)),
      h("div", { class: "row-actions", style: "margin-top:10px" },
        h("button", { class: "btn", onclick: () => { rows.push({ isin: "", nominal: "" }); draw(); body.lastChild?.querySelector("input")?.focus(); } }, "+ Satır"),
        h("button", { class: "btn danger", onclick: () => { if (!rows.length || window.confirm("Listedeki tüm satırlar silinsin mi? (Kaydet'e basmadan dosya değişmez)")) { rows.length = 0; draw(); } } }, "Tümünü temizle"),
        h("span", { class: "spacer" }), tot,
        h("button", { class: "btn primary", onclick: save }, "Kaydet ve analiz et"))),
    card("Excel'den yapıştır", "Yapıştırılanlar listeye eklenir; mevcut ISIN varsa nominali güncellenir.", paste,
      h("div", { class: "row-actions", style: "margin-top:10px" },
        h("button", { class: "btn", onclick: () => {
          const add = parsePaste(paste.value); let nNew = 0, nUpd = 0;
          for (const a of add) { const ex = rows.find((r) => r.isin === a.isin); if (ex) { ex.nominal = a.nominal; nUpd++; } else { rows.push(a); nNew++; } }
          paste.value = ""; draw(); toast(`${nNew} yeni, ${nUpd} güncellenen satır (kaydetmeyi unutmayın)`);
        } }, "Listeye ekle"),
        h("button", { class: "btn", onclick: async () => {
          try { await navigator.clipboard.writeText(rows.map((r) => `${r.isin}\t${r.nominal}`).join("\n")); toast("Liste panoya kopyalandı (Excel'e yapıştırılabilir)"); } catch (e) { toast("Panoya kopyalanamadı", true); }
        } }, "Panoya kopyala")))));

  if (P.uyari) return v.append(empty("Analiz yok", P.uyari));
  if (!rows.length) return v.append(empty("Stok girilmedi", "Yukarıya ISIN ve nominal girip Kaydet'e basın; analiz son eğri çalıştırmasının verisiyle yapılır."));
  const f = fonState();
  const res = h("div", { class: "grid" });
  let timer = null;
  const later = (ms = 350) => { clearTimeout(timer); timer = setTimeout(calc, ms); };
  const spreadIn = numInput({ value: f.spread, style: "width:100px", oninput: (e) => { f.spread = e.target.value; later(); } });
  const ufukIn = numInput({ value: f.ufuk, style: "width:80px", oninput: (e) => { f.ufuk = e.target.value; later(); } });
  const tabanSel = h("select", { onchange: (e) => { f.taban = e.target.value; later(0); } },
    [["tlref", "TLREF"], ["politika", "Politika faizi"], ["sabit", "Sabit oran"]].map(([k2, l]) => h("option", { value: k2, selected: f.taban === k2 }, l)));
  const oranIn = numInput({ value: f.oran, placeholder: "sabit % basit", style: "width:110px", oninput: (e) => { f.oran = e.target.value; later(); } });
  v.append(card("Analiz ayarları", "Fonlama ve ufuk Fonlama sayfasıyla ortaktır. Eğri beklentisi: Eğri tahmini sayfasındaki geri teste göre seçilir; isterseniz elle seçin.",
    h("div", { class: "fon-form" }, h("label", {}, "Fonlama ", tabanSel), h("label", {}, "± bp ", spreadIn), h("label", {}, "oran ", oranIn),
      h("label", {}, "Ufuk (gün) ", ufukIn), h("label", {}, "Eğri beklentisi ", modelSelect(f, () => later(0))),
      h("span", { class: "spacer" }), P.tarih ? h("span", { class: "muted" }, `veri: ${P.tarih}`) : null)));
  v.append(res);

  async function calc() {
    const q = new URLSearchParams({ spread: f.spread, ufuk: f.ufuk, taban: f.taban, oran: f.oran || "", model: f.model || "otomatik" });
    let R;
    try { R = await api(`/api/portfoy?${q}`); } catch (e) { return res.replaceChildren(empty("Hesaplanamadı", e.message)); }
    const A = R.analiz; if (!A) return res.replaceChildren(empty("Analiz yok", R.uyari || "Önce kaydedin."));
    const o = A.ozet, fo = o.fonlama || {};
    const k = (key, val, sub, cls) => h("div", { class: "kpi " + (cls || "") }, h("div", { class: "k" }, key), h("div", { class: "v" }, val), sub ? h("div", { class: "s" }, sub) : null);
    destroyCharts();
    const kp = h("div", { class: "kpis" },
      k("Piyasa değeri", kTL(o.piyasa_değeri_TL), `${o.seri || 0} seri · nominal ${kTL(o.nominal_TL)}`),
      k("DV01", `${tlFmt(o.DV01_TL)} TL/bp`, `süre ${o.süre != null ? NF[2].format(o.süre) : "-"} · ağırlıklı getiri %${o["ağırlıklı_getiri_%"] != null ? NF[2].format(o["ağırlıklı_getiri_%"]) : "-"}`),
      k(`Taşıma + kayma (${o.ufuk_gun} g)`, kTL(o.taşıma_kayma_TL), `fonlama %${fo.fonlama_basit_pct != null ? NF[2].format(fo.fonlama_basit_pct) : "-"} basit`, o.taşıma_kayma_TL >= 0 ? "good" : "bad"),
      k("Beklenen K/Z", kTL(o.beklenen_TL), `eğri ${kTL(o.beklenen_eğri_TL)} · spread ${kTL(o.spread_kapanışı_TL)} · yıllık ${o.beklenen_yıllık_bp != null ? NF[0].format(o.beklenen_yıllık_bp) : "-"} bp`, o.beklenen_TL >= 0 ? "good" : "bad"),
      k("VaR %95 (1 gün)", kTL(o.VaR95_1gün_TL), `ufuk (${fo.ufuk_iş_günü || "-"} iş g.): ${kTL(o.VaR95_ufuk_TL)} · ${o.VaR_gün_sayısı || 0} günlük geçmiş`, "warn"));
    const pos = A.pozisyonlar || [];
    const posT = { columns: ["isin", "nominal_TL", "ağırlık_%", "vadeye_yıl", "getiri_%", "DV01_TL", "taşıma_kayma_TL", "beklenen_eğri_TL", "spread_kapanışı_TL", "beklenen_TL", "beklenen_yıllık_bp", "risk_1σ_TL", "işlem_maliyeti_TL", "evren_yüzdelik", "fonlamaya_göre", "beklentiye_göre", "sinyal", "öneri", "neden"],
      rows: pos.map((r) => ["isin", "nominal_TL", "ağırlık_%", "vadeye_yıl", "getiri_%", "DV01_TL", "taşıma_kayma_TL", "beklenen_eğri_TL", "spread_kapanışı_TL", "beklenen_TL", "beklenen_yıllık_bp", "risk_1σ_TL", "işlem_maliyeti_TL", "evren_yüzdelik", "fonlamaya_göre", "beklentiye_göre", "sinyal", "öneri", "neden"].map((c) => r[c])) };
    const recs = [...(A.oneriler || [])];
    const recT = { columns: ["tür", "isin", "nominal_TL", "beklenen_yıllık_bp", "beklenen_TL", "maliyet_TL", "açıklama"], rows: recs.map((r) => [r.tür, r.isin, r.nominal_TL, r.beklenen_yıllık_bp, r.beklenen_TL, r.maliyet_TL, r.açıklama]) };
    const buyT = { columns: ["isin", "beklenen_yıllık_bp", "beklenen_TL_1mn", "açıklama"], rows: (A.al_fikirleri || []).map((r) => [r.isin, r.beklenen_yıllık_bp, r.beklenen_TL, r.açıklama]) };
    const swT = { columns: ["sat_isin", "sat_nominal_TL", "al_isin", "al_nominal_TL", "vade_farkı_yıl", "net_kazanç_TL", "net_kazanç_yıllık_bp", "açıklama"],
      rows: (A.takaslar || []).map((r) => [r.sat_isin, r.sat_nominal_TL, r.al_isin, r.al_nominal_TL, r.vade_farkı_yıl, r.net_kazanç_TL, r.net_kazanç_yıllık_bp, r.açıklama]) };
    const [db, dc] = canvasBox("short");
    const L = { nominal_TL: "nominal TL", "ağırlık_%": "ağırlık %", vadeye_yıl: "vade (y)", "getiri_%": "getiri %", DV01_TL: "DV01 TL/bp", taşıma_kayma_TL: "taşıma+kayma TL",
      beklenen_eğri_TL: "eğri hareketi TL", spread_kapanışı_TL: "spread kapanışı TL", beklenen_TL: "BEKLENEN TL", beklenen_yıllık_bp: "beklenen yıllık bp", "risk_1σ_TL": "risk 1σ TL",
      işlem_maliyeti_TL: "işlem maliyeti TL", evren_yüzdelik: "evren yüzdeliği", fonlamaya_göre: "fonlamaya göre", beklentiye_göre: "beklentiye göre", öneri: "öneri",
      maliyet_TL: "maliyet TL", sat_isin: "SAT", sat_nominal_TL: "sat nominal", al_isin: "AL", al_nominal_TL: "al nominal (DV01 eşit)", vade_farkı_yıl: "vade farkı (y)",
      net_kazanç_TL: "net kazanç TL", net_kazanç_yıllık_bp: "net yıllık bp", beklenen_TL_1mn: "beklenen TL/1mn" };
    const tlCols = ["nominal_TL", "DV01_TL", "taşıma_kayma_TL", "beklenen_eğri_TL", "spread_kapanışı_TL", "beklenen_TL", "risk_1σ_TL", "işlem_maliyeti_TL", "maliyet_TL", "sat_nominal_TL", "al_nominal_TL", "net_kazanç_TL", "beklenen_TL_1mn"];
    const rnd = Object.fromEntries(tlCols.map((c) => [c, (x) => tlFmt(x)]));
    const notes = [...(A.uyarilar || [])];
    res.replaceChildren(kp,
      h("div", { class: "card flowcard" }, h("div", { class: "fnotes" }, h("div", {}, h("b", {}, "Eğri görüşü: "), o.eğri_görüşü || "-"),
        notes.map((x) => h("div", { class: "warnc" }, "⚠ " + x)))),
      h("div", { class: "grid g21" },
        card("Öneriler", "ARTIR: beklenen K/Z (taşıma + kayma + eğri + spread) işlem maliyetinin (yarım makas × süre) üstünde. AZALT/SAT: altında (SAT: model sinyali de SAT). TUT: maliyet bandı içinde.",
          recs.length ? dataTable(recT, { filter: false, maxH: 360, labels: L, render: { ...rnd, tür: actTag }, signColor: ["beklenen_yıllık_bp", "beklenen_TL"] }) : h("div", { class: "muted" }, "Bütün pozisyonlar TUT bandında.")),
        card("DV01 dağılımı (vade kovası)", "TL/bp. Eğri riskinin nerede toplandığı.", db)),
      card("Takas fikirleri (DV01 eşit — faiz riski değişmez)", "Elde tutulanı benzer vadede, beklentisi daha iyi bir seriyle değiştirmek. İki bacağın yarım makası düşüldükten sonra yıllık en az eşik kadar kazanç (Ayarlar: portfoy_islem_min_bp, varsayılan 10 bp).",
        swT.rows.length ? dataTable(swT, { filter: false, maxH: 360, labels: L, render: rnd, signColor: ["net_kazanç_TL", "net_kazanç_yıllık_bp"] }) : h("div", { class: "muted" }, "Eşiği geçen takas yok.")),
      card("Pozisyonlar", "Tutarlar TL; beklenen = ufuk sonu fonlama sonrası. Evren yüzdeliği: beklenen yıllık getirinin evrendeki sırası (100 = en iyi).",
        dataTable(posT, { maxH: 560, labels: L, render: { ...rnd, fonlamaya_göre: tagUP, beklentiye_göre: tagUP, sinyal: sigTag, öneri: actTag },
          signColor: ["taşıma_kayma_TL", "beklenen_eğri_TL", "spread_kapanışı_TL", "beklenen_TL", "beklenen_yıllık_bp"] })),
      h("div", { class: "grid g2" },
        card("Al fikirleri (portföyde olmayan)", "Beklentiye göre en ucuz 5 seri (1 mn nominal için).", buyT.rows.length ? dataTable(buyT, { filter: false, labels: L, render: rnd, signColor: ["beklenen_yıllık_bp", "beklenen_TL_1mn"] }) : h("div", { class: "muted" }, "Yok.")),
        card("Modelde olmayan satırlar", "Analize girmedi.", (A.modelde_yok || []).length ? dataTable({ columns: ["isin", "nominal_TL", "neden"], rows: A.modelde_yok.map((r) => [r.isin, r.nominal_TL, r.neden]) }, { filter: false, labels: L, render: rnd }) : h("div", { class: "muted" }, "Hepsi modelde."))),
      card("Not", null, h("div", { class: "hint", style: "font-size:13px;line-height:1.55" },
        "Karar destek aracıdır: limitler, likidite derinliği, muhasebe sınıfı (AFS/HTM), stopaj ve pozisyonun nedeni model dışındadır. Spread kapanışı, serinin eğriye göre sapmasının geçmiş yarı ömrüyle kapanacağını varsayar; Ayarlar'dan kapatılabilir (portfoy_spread_donus).")));
    const kv = A.kova || [];
    chart(dc, { type: "bar", data: { labels: kv.map((x) => x.kova), datasets: [{ label: "DV01 TL/bp", data: kv.map((x) => x.DV01_TL), backgroundColor: COL.blue }] },
      options: { maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => `${tlFmt(c.raw)} TL/bp · PD ${kTL(kv[c.dataIndex].piyasa_değeri_TL)}` } } } } });
  }
  calc();
};

// ---------------------------------------------------------------------- takvim
VIEWS.takvim = async (v) => {
  let T;
  try { T = await api("/api/takvim"); } catch (e) { return v.append(empty("Okunamadı", e.message)); }
  const fl = dateFlow(T.simdi, "Şimdi çalıştırırsanız");
  if (fl) v.append(fl);
  if (T.son_calisma) v.append(dateFlow(T.son_calisma, "Son çalıştırma"));
  v.append(card("Kural", null, h("div", { class: "hint", style: "font-size:13.5px;line-height:1.55" },
    h("div", {}, h("b", {}, "Fiyat günü: "), "çalıştırma günü iş günüyse o gün; cumartesi, pazar ya da tam gün tatilde son iş günü. Kaynak şelalesi (ISL1 → BGN → BVAL) LAST_UPDATE_DT'yi bu güne göre değerlendirir; hafta sonu çalışırken fiyatlar cumadan kalır."),
    h("div", {}, h("b", {}, "Valör: "), "fiyat günü + Ayarlar'daki valör gecikmesi (T+1: pazartesi → salı), en erken çalıştırmadan sonraki ilk iş günü. Cumartesi/pazar (cuma fiyatı) → pazartesi; pazartesi tatilse salı. Kısa vadeli bonoların getirisi valöre çok duyarlıdır; Bloomberg'in SETTLE_DT'si farklıysa çalıştırma uyarır."),
    h("div", {}, h("b", {}, "Geçmiş: "), "her fiyat günü için valör = o gün + valör gecikmesi. Tatil günlerine düşen Bloomberg satırları geçmişten çıkarılır."),
    h("div", {}, h("b", {}, "Yarım gün "), "(arife, 28 Ekim) iş günü sayılır; piyasa kapalıysa türünü 'tam' yapın. Dini bayramları Diyanet takvimi yayımlandıkça ekleyin."))));
  const rows = T.satirlar.map((r) => ({ ...r }));
  const DAYS = ["Paz", "Pzt", "Sal", "Çar", "Per", "Cum", "Cmt"];
  const wd = (d) => { const x = new Date(d + "T12:00:00"); return isNaN(x) ? "" : DAYS[x.getDay()]; };
  const thisYear = String(new Date().getFullYear());
  let year = "güncel";
  const years = [...new Set(rows.map((r) => r.tarih.slice(0, 4)))].sort();
  const inYear = (r) => !year || (year === "güncel" ? r.tarih.slice(0, 4) >= thisYear : r.tarih.startsWith(year));
  const body = h("tbody");
  const draw = () => body.replaceChildren(...rows.map((r, i) => [r, i]).filter(([r]) => inYear(r)).map(([r, i]) => h("tr", {},
    h("td", {}, h("input", { type: "date", value: r.tarih, onchange: (e) => { r.tarih = e.target.value; draw(); } })),
    h("td", { class: "muted" }, wd(r.tarih)),
    h("td", {}, h("input", { type: "text", value: r.açıklama, style: "width:100%", onchange: (e) => (r.açıklama = e.target.value) })),
    h("td", {}, h("select", { onchange: (e) => (r.tür = e.target.value) }, ["tam", "yarım"].map((t) => h("option", { value: t, selected: r.tür === t }, t)))),
    h("td", { class: "del" }, h("button", { class: "btn small danger", onclick: () => { rows.splice(i, 1); draw(); } }, "×")))));
  draw();
  v.append(card(`Tatil günleri (tatiller.csv${T.dosya ? "" : " — henüz yok, yerleşik liste gösteriliyor"})`,
    "Hafta sonlarını yazmaya gerek yok. Kaydedince bir sonraki çalıştırmada ve fiyat kontrol Excel'inde (Tatiller sayfası) geçerli olur.",
    h("div", { class: "tbl-tools" }, h("select", { onchange: (e) => { year = e.target.value; draw(); } },
      h("option", { value: "güncel", selected: true }, `${thisYear} ve sonrası`), h("option", { value: "" }, "tüm yıllar"),
      years.map((y) => h("option", { value: y }, y)))),
    h("div", { class: "tbl-wrap", style: "max-height:560px" }, h("table", {}, h("thead", {}, h("tr", {},
      ["tarih", "gün", "açıklama", "tür", ""].map((x) => h("th", {}, x)))), body)),
    h("div", { class: "row-actions", style: "margin-top:12px" },
      h("button", { class: "btn", onclick: () => { rows.unshift({ tarih: new Date().toISOString().slice(0, 10), açıklama: "", tür: "tam" }); draw(); } }, "+ Tatil"),
      h("span", { class: "spacer" }),
      h("button", { class: "btn primary", onclick: async () => {
        try { toast((await api("/api/takvim", { satirlar: rows })).mesaj); render(); } catch (e) { toast(e.message, true); }
      } }, "Kaydet"))));
};

VIEWS.kagitlar = async (v) => {
  try { S.kag = await api("/api/kagitlar"); } catch (e) { return v.append(empty("Okunamadı", e.message)); }
  const K = S.kag;
  const head = K.basliklar.length ? K.basliklar.slice() : ["ID"];
  const rows = K.satirlar.map((r) => head.map((_, j) => (r[j] ?? "")));
  const info = K.bilgi || {};
  let query = "";
  const body = h("tbody");
  const count = h("span", { class: "muted" });
  const draw = () => {
    const vis = rows.map((r, i) => [r, i]).filter(([r]) => !query || r.join(" ").toLowerCase().includes(query) ||
      JSON.stringify(info[String(r[0])] || {}).toLowerCase().includes(query));
    count.textContent = `${rows.length} kâğıt`;
    body.replaceChildren(...vis.map(([r, i]) => {
      const inf = info[String(r[0]).trim()] || {};
      return h("tr", {},
        ...head.map((_, j) => h("td", {}, h("input", { type: "text", value: r[j], style: j === 0 ? "font-weight:600" : null,
          onchange: (e) => { r[j] = e.target.value.trim(); if (j === 0) draw(); } }))),
        h("td", { class: "muted" }, inf.isin || ""), h("td", {}, inf.ad || ""), h("td", {}, inf.vade || ""),
        h("td", {}, srcTag(inf.kaynak)), h("td", { class: "num" }, inf.fiyat != null ? NF[3].format(inf.fiyat) : ""),
        h("td", { class: "del" }, h("button", { class: "btn small danger", title: "Sil", onclick: () => { rows.splice(i, 1); draw(); } }, "×")));
    }));
  };
  draw();
  const bulk = h("textarea", { rows: 4, placeholder: "Toplu ekle: her satıra bir kimlik (ör. YN434207). Excel'den sütun kopyalayıp yapıştırabilirsiniz.", style: "width:100%" });
  v.append(card(`${K.kaynak}${K.yeni ? " (yeni oluşturulacak)" : ""}`,
    "A sütunu Bloomberg kimliği (ör. YN434207); fiyatlar YN434207@ISL1 Corp gibi çekilir. Diğer sütunlarınız korunur. Kaydederken önceki dosya BOND.yedek.xlsx olarak saklanır. Sağdaki gri sütunlar son çalıştırmadan bilgidir. Kaydederken BOND.xlsx Excel'de açık olmasın.",
    h("div", { class: "tbl-tools" }, h("input", { type: "search", placeholder: "Ara…", oninput: (e) => { query = e.target.value.toLowerCase(); draw(); } }),
      h("span", { class: "spacer" }), count),
    h("div", { class: "tbl-wrap", style: "max-height:560px" }, h("table", {},
      h("thead", {}, h("tr", {}, ...head.map((x, j) => h("th", {}, x || (j === 0 ? "ID" : `Sütun ${j + 1}`))),
        h("th", {}, "ISIN"), h("th", {}, "Ad"), h("th", {}, "Vade"), h("th", {}, "Kaynak"), h("th", { class: "num" }, "Fiyat"), h("th", {}))), body)),
    h("div", { style: "margin-top:12px" }, bulk),
    h("div", { class: "row-actions", style: "margin-top:10px" },
      h("button", { class: "btn", onclick: () => { rows.push(head.map(() => "")); draw(); body.lastChild?.querySelector("input")?.focus(); } }, "+ Satır"),
      h("button", { class: "btn", onclick: () => {
        const ids = bulk.value.split(/[\s,;]+/).map((x) => x.trim()).filter(Boolean);
        const have = new Set(rows.map((r) => String(r[0]).trim()));
        let n = 0;
        for (const id of ids) { const c = id.split("@")[0]; if (!have.has(c)) { rows.push([c, ...head.slice(1).map(() => "")]); have.add(c); n++; } }
        bulk.value = ""; draw(); toast(`${n} kimlik eklendi (kaydetmeyi unutmayın)`);
      } }, "Toplu ekle"),
      h("span", { class: "spacer" }),
      h("button", { class: "btn primary", onclick: async () => {
        try { toast((await api("/api/kagitlar", { basliklar: head, satirlar: rows })).mesaj); S.kag = null; } catch (e) { toast(e.message, true); }
      } }, "Kaydet"))));
};

VIEWS.olaylar = async (v) => {
  try { S.olay = await api("/api/olaylar"); } catch (e) { return v.append(empty("Okunamadı", e.message)); }
  const types = S.olay.turler;
  const rows = S.olay.satirlar.map((r) => ({ ...r }));
  const body = h("tbody");
  const draw = () => body.replaceChildren(...rows.map((r, i) => h("tr", {},
    h("td", {}, h("input", { type: "date", value: r.date, onchange: (e) => (r.date = e.target.value) })),
    h("td", {}, h("input", { type: "text", value: r.isin, placeholder: "boş = tüm seriler", onchange: (e) => (r.isin = e.target.value.trim()) })),
    h("td", {}, h("select", { onchange: (e) => (r.type = e.target.value) }, types.map((t) => h("option", { value: t, selected: r.type === t }, t)))),
    h("td", {}, numInput({ value: r.amount_mn, oninput: (e) => (r.amount_mn = e.target.value) })),
    h("td", {}, numInput({ value: r.yield_pct, placeholder: "ör. 39,5", oninput: (e) => (r.yield_pct = e.target.value) })),
    h("td", {}, h("input", { type: "text", value: r.note, onchange: (e) => (r.note = e.target.value) })),
    h("td", { class: "del" }, h("button", { class: "btn small danger", onclick: () => { rows.splice(i, 1); draw(); } }, "×")))));
  draw();
  v.append(card("Olaylar", "TCMB_ALIM: TCMB doğrudan alımı (ISIN, kabul edilen net tutar milyon TL, ihalenin ortalama bileşik getirisi). Alım günü seri eğriden çıkarılır, sonraki günlerde SAT sinyali engellenir. HAZINE_GERI_ALIM, HAZINE_IHRAC benzer. REJIM: stopaj vb. değişiklik (ISIN boş = tüm seriler); spread geçmişi sıfırlanır.",
    h("div", { class: "tbl-wrap", style: "max-height:600px" }, h("table", {}, h("thead", {}, h("tr", {},
      ["tarih", "ISIN", "tür", "tutar (mn TL)", "getiri %", "not", ""].map((x) => h("th", {}, x)))), body)),
    h("div", { class: "row-actions", style: "margin-top:12px" },
      h("button", { class: "btn", onclick: () => { rows.push({ date: new Date().toISOString().slice(0, 10), isin: "", type: "TCMB_ALIM", amount_mn: "", yield_pct: "", note: "" }); draw(); } }, "+ Olay"),
      h("span", { class: "spacer" }),
      h("button", { class: "btn primary", onclick: async () => {
        try { toast((await api("/api/olaylar", { satirlar: rows })).mesaj); } catch (e) { toast(e.message, true); }
      } }, "Kaydet"))));
};

// sayı kutuları: tarayıcının number alanı Türkçe virgülü düşürüyor ("37,5" -> 375); metin kutusu + sunucuda okuma
const NUM_OK = /^\s*[-+\u2212]?\s*%?\s*[\d.,]+(e-?\d+)?\s*(%|bp)?\s*$/i;
function numInput(attrs) { return h("input", { type: "text", inputmode: "decimal", autocomplete: "off", ...attrs }); }

VIEWS.ayarlar = (v) => {
  const F = (S.durum?.ayarlar || []).filter((f) => f.key !== "ppk_dates");
  const groups = [...new Set(F.map((f) => f.group))];
  const vals = {}, reset = new Set(), bad = new Set();
  const toText = (f, x) => (Array.isArray(x) ? x.join(", ") : x ?? "");
  const status = h("span", { class: "muted" }, "Değişiklik yok");
  const saveBtn = h("button", { class: "btn primary", disabled: true, onclick: () => save() }, "Ayarları kaydet");
  const undoBtn = h("button", { class: "btn", disabled: true, onclick: () => render() }, "Vazgeç");
  const refresh = () => {
    const n = Object.keys(vals).length + reset.size;
    if (bad.size) { status.className = "neg"; status.textContent = `Geçersiz değer: ${[...bad].map((k) => F.find((f) => f.key === k)?.label || k).join(", ")}`; }
    else { status.className = n ? "warnc" : "muted"; status.textContent = n ? `${n} değişiklik kaydedilmedi` : "Değişiklik yok"; }
    saveBtn.disabled = !n || bad.size > 0;
    undoBtn.disabled = !n;
  };
  const mark = (f, inp, raw) => {
    const orig = toText(f, f.value);
    if (String(raw) === String(orig)) delete vals[f.key]; else vals[f.key] = raw;
    const isNum = f.type === "int" || f.type === "float";
    const invalid = isNum && String(raw).trim() !== "" && !NUM_OK.test(String(raw));
    inp.classList.toggle("invalid", invalid);
    inp.classList.toggle("dirty", f.key in vals);
    if (invalid) bad.add(f.key); else bad.delete(f.key);
    refresh();
  };
  async function save() {
    if (bad.size) return toast(status.textContent, true);
    try {
      const r = await api("/api/ayarlar", { degerler: vals, sifirla: [...reset] });
      toast(r.mesaj);
      await loadDurum(); render();
    } catch (e) { toast(e.message, true); }
  }
  for (const g of groups) {
    const grid = h("div", { class: "form-grid" });
    for (const f of F.filter((x) => x.group === g)) {
      let inp;
      const isNum = f.type === "int" || f.type === "float";
      if (f.type === "bool") inp = h("input", { type: "checkbox", checked: !!f.value, onchange: (e) => {
        if (e.target.checked === !!f.value) delete vals[f.key]; else vals[f.key] = e.target.checked; refresh(); } });
      else {
        inp = (isNum ? numInput : (a) => h("input", { type: "text", ...a }))({
          value: toText(f, f.value), placeholder: isNum ? "ör. 37,5" : null,
          oninput: (e) => mark(f, e.target, e.target.value),
          onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); mark(f, e.target, e.target.value); save(); } } });
      }
      const def = toText(f, f.default);
      grid.append(h("label", {}, f.label, f.overridden ? h("span", { class: "badge" }, "panelden") : null),
        h("div", {}, inp, h("div", { class: "help" }, f.help, def !== "" ? ` Varsayılan (settings.py): ${def}.` : "",
          f.overridden ? h("a", { href: "#", style: "margin-left:8px", onclick: (e) => { e.preventDefault(); reset.add(f.key); delete vals[f.key]; bad.delete(f.key);
            if (f.type === "bool") inp.checked = !!f.default; else { inp.value = def; inp.classList.remove("invalid"); }
            refresh(); toast("Kaydedince varsayılana döner"); } }, "varsayılana dön") : null)));
    }
    v.append(card(g, null, grid));
  }
  v.prepend(h("div", { class: "muted", style: "font-size:12.5px" }, "Bir alanı değiştirin, alttaki çubuktan (ya da Enter ile) kaydedin. Sayılarda virgül ya da nokta kullanılabilir (37,5 = 37.5). Ayarlar kurulum klasöründeki ayarlar.json'a yazılır, settings.py'nin üstüne uygulanır ve bir sonraki çalıştırmada geçerli olur."));
  v.append(h("div", { class: "savebar" }, status, h("span", { class: "spacer" }), undoBtn, saveBtn));
};

VIEWS.calistir = (v) => {
  const jobs = S.durum?.isler || [];
  v.append(card("İşler", S.durum?.blpapi ? "Bloomberg API (blpapi) kurulu. Bloomberg işleri için Terminal açık ve oturum açık olmalı." :
    "Bloomberg API (blpapi) bu Python'da kurulu değil — Bloomberg işleri çalışmaz. 1_Paketleri_Kur.bat ile kurun; o zamana kadar sentetik deneme yapılabilir.",
    h("div", { class: "jobs" }, jobs.map((j) => h("div", { class: "job" }, h("b", {}, j.baslik), h("p", {}, j.aciklama),
      h("button", { class: "btn primary", disabled: S.durum?.is?.calisiyor, onclick: () => runJob(j.key) }, "▶ Çalıştır"))))));
  const log = h("div", { class: "log", id: "log" });
  v.append(card("Log", "Çalışan işin çıktısı canlı akar. Son çalıştırmanın tamamı output/son_calisma.log dosyasında.",
    h("div", { class: "row-actions", style: "margin-bottom:10px" }, h("span", { id: "logStatus", class: "muted" }),
      h("span", { class: "spacer" }), h("button", { class: "btn danger", onclick: async () => { try { await api("/api/durdur", {}); } catch (e) { toast(e.message, true); } } }, "Durdur")),
    log));
  drawLog();
};
function drawLog() {
  const box = $("#log");
  if (!box) return;
  const atEnd = box.scrollTop + box.clientHeight >= box.scrollHeight - 30;
  box.replaceChildren(...S.log.map((l) => h("div", { class: /HATA|Traceback|Error|hata kodu/.test(l) ? "e" : /UYARI|NOT:/.test(l) ? "w" : /başarılı|Çıktılar|OK/.test(l) ? "ok" : null }, l)));
  if (atEnd) box.scrollTop = box.scrollHeight;
  const st = S.durum?.is;
  const ls = $("#logStatus");
  if (ls && st) ls.textContent = st.calisiyor ? `${st.baslik} — çalışıyor (başladı ${st.basladi})` : st.baslik ? `${st.baslik} — bitti ${st.bitti || ""}` : "Henüz iş çalıştırılmadı";
}

VIEWS.ciktilar = (v) => {
  const files = S.durum?.ciktilar || [];
  const t = { columns: ["ad", "boyut_kb", "zaman"], rows: files.map((f) => [f.ad, f.boyut_kb, f.zaman]) };
  v.append(card("Dosyalar", "output klasörü (sentetik/ = output_synthetic). Excel raporunu indirip açabilirsiniz.",
    dataTable(t, { maxH: 420, labels: { boyut_kb: "KB" }, render: { ad: (x) => h("a", { href: `/cikti/${x}?indir=1` }, x) } })));
  const imgs = files.filter((f) => f.ad.endsWith(".png")).slice(0, 6);
  if (imgs.length) v.append(card("Son grafikler", null, h("div", { class: "gallery" }, imgs.map((f) => h("a", { href: `/cikti/${f.ad}`, target: "_blank" },
    h("img", { src: `/cikti/${f.ad}?t=${Date.now()}`, title: f.ad }))))));
};

// ====================================================================== EURUSD algo (sanal trade)
const px5 = (x) => (x == null || x === "") ? "" : (typeof x === "number" ? x.toFixed(5) : String(x));
const usd = (x, d = 0) => (x == null || !isFinite(x)) ? "-" : `${x > 0 ? "+" : ""}${NF[d].format(x)} USD`;
const tsKisa = (x) => x ? String(x).slice(0, 16).replace("T", " ") : "";
const yonTag = (x) => x ? h("span", { class: "tag " + (/AL|LONG/.test(x) && !/SAT/.test(x) ? "al" : /SAT|SHORT/.test(x) ? "sat" : "src") }, x) : "";

VIEWS.eurusd = async (v) => {
  let d;
  try { d = await api("/api/eurusd"); } catch (e) { return v.append(empty("EURUSD sonuçları okunamadı", e.message)); }
  const run = (key, label, primary) => h("button", { class: "btn" + (primary ? " primary" : ""), disabled: S.durum?.is?.calisiyor, onclick: () => runJob(key) }, label);
  const actions = h("div", { class: "row-actions", style: "margin-bottom:14px" },
    run("eurusd_bbg", "▶ Bloomberg'den güncelle + sanal trade", true), run("eurusd_deneme", "▶ Sentetik deneme"),
    h("span", { class: "spacer" }),
    d.var ? h("a", { class: "btn", href: "/eurusd/pnl.html", target: "_blank" }, "Tam P&L sayfası ↗") : null);
  const ban = $("#banner");
  ban.className = d.calisma?.sentetik ? "warn" : "info";
  ban.textContent = d.calisma?.sentetik
    ? "EURUSD sonuçları SENTETİK (gerçek olmayan) veriden. Bloomberg'den güncelleyince gerçek veriyle yeniden hesaplanır. Bütün işlemler sanaldır."
    : "EURUSD algo yalnızca SANAL hesapla işlem yapar; gerçek emir göndermez.";
  $("#sub").textContent = d.calisma ? `Son çalışma: ${d.calisma.calisma} · veri ${tsKisa(d.calisma.baslangic)} → ${tsKisa(d.calisma.bitis)} UTC` : "Henüz sonuç yok";
  if (!d.var) {
    v.append(actions);
    return v.append(empty("Henüz EURUSD sonucu yok",
      "Bloomberg açıksa “Bloomberg'den güncelle”ye basın: 1 dk bid/ask verisinin eksik kısmı çekilir, model eğitilir, sanal trade yapılır. Bloomberg yoksa önce “Sentetik deneme” ile deneyin."));
  }
  const o = d.ozet || {};
  const k = (key, val, sub, cls) => h("div", { class: "kpi " + (cls || "") }, h("div", { class: "k" }, key), h("div", { class: "v" }, val), sub ? h("div", { class: "s" }, sub) : null);
  const pc = (x) => x > 0 ? "good" : x < 0 ? "bad" : "";
  const op = o.open_position;
  v.append(actions, h("div", { class: "kpis" },
    k("Toplam P&L", usd(o.total_pnl_usd), `${NF[1].format(o.total_pips ?? 0)} pip · komisyon ${NF[0].format(o.fees_usd ?? 0)} USD`, pc(o.total_pnl_usd)),
    k("Bugün", `${NF[1].format(o.today_pips ?? 0)} pip`, `gerçekleşen ${usd(o.today_realized_usd)}`, pc(o.today_pips)),
    k("Açık pozisyon", op ? `${op.side} ${NF[0].format(op.qty_eur / 1e6)} mn EUR` : "Yok",
      op ? `giriş ${px5(op.entry_px)} · ${NF[1].format(o.open_pips ?? 0)} pip` : `limit ${NF[0].format((o.max_position_eur ?? 0) / 1e6)} mn EUR`),
    k("İşlem", o.trades ?? 0, `kazanma %${NF[0].format((o.win_rate ?? 0) * 100)} · ort. ${NF[1].format(o.avg_pips ?? 0)} pip`),
    k("Ort. tutma", `${NF[0].format(o.avg_hold_min ?? 0)} dk`, `${o.days ?? 0} gün`),
    k("Maks. düşüş", usd(o.max_drawdown_usd), `Sharpe ${o.sharpe_daily_ann != null ? NF[2].format(o.sharpe_daily_ann) : "-"}`, (o.max_drawdown_usd ?? 0) < 0 ? "warn" : ""),
    k("Günlük hacim", `${NF[1].format((o.today_volume_usd ?? 0) / 1e6)} mn USD`, `limit ${NF[0].format((o.daily_volume_limit_usd ?? 0) / 1e6)} mn USD`),
  ));

  // kümülatif P&L (kapanan işlemlerden) ve günlük P&L
  const tr = d.islemler ? rowsAsObjects(d.islemler) : [];
  let cum = 0;
  const pts = tr.filter((r) => r.exit_ts).map((r) => { cum += r.pnl_usd || 0; return { x: tsKisa(r.exit_ts), y: cum }; });
  const gun = d.gunluk ? rowsAsObjects(d.gunluk) : [];
  const gunCol = gun.length && "pnl_usd" in gun[0] ? "pnl_usd" : "realized_usd";
  const [cb, cc] = canvasBox();
  const [gb, gc] = canvasBox();
  v.append(h("div", { class: "grid g2" },
    card("Kümülatif P&L (USD)", "Kapanan işlemlerin toplamı, kapanış zamanına göre.", pts.length ? cb : h("div", { class: "muted" }, "Kapanan işlem yok")),
    card("Günlük P&L (USD)", "Her gün kapanan işlemlerin sonucu.", gun.length ? gb : h("div", { class: "muted" }, "Veri yok"))));
  if (pts.length) chart(cc, { type: "line", data: { labels: pts.map((p) => p.x), datasets: [{ label: "Kümülatif P&L", data: pts.map((p) => p.y),
    borderColor: COL.blue, backgroundColor: COL.band, fill: true, pointRadius: 0, tension: 0.1 }] },
    options: { maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { x: { ticks: { maxTicksLimit: 8 } } } } });
  if (gun.length) chart(gc, { type: "bar", data: { labels: gun.map((r) => r.date), datasets: [{ label: "Günlük P&L", data: gun.map((r) => r[gunCol]),
    backgroundColor: gun.map((r) => (r[gunCol] || 0) >= 0 ? COL.green : COL.red) }] },
    options: { maintainAspectRatio: false, plugins: { legend: { display: false } } } });

  // son öneriler (al/sat, stop, kâr al)
  if (d.sinyaller) {
    v.append(card("Son öneriler", "Modelin al/sat önerileri: giriş, zarar kes (SL) ve kâr al (TP) seviyeleri. 'executed' = sanal hesapta işleme döndü.",
      dataTable({ columns: d.sinyaller.columns, rows: d.sinyaller.rows.slice().reverse() }, { maxH: 300,
        cols: ["ts", "action", "p_up", "entry", "stop_loss", "take_profit", "sl_pips", "tp_pips", "valid_until", "executed", "rejected"],
        labels: { ts: "zaman (UTC)", action: "öneri", p_up: "P(yukarı)", entry: "giriş", stop_loss: "SL", take_profit: "TP", sl_pips: "SL pip", tp_pips: "TP pip", valid_until: "geçerli", executed: "işlendi", rejected: "red" },
        render: { ts: tsKisa, valid_until: tsKisa, action: yonTag, entry: px5, stop_loss: px5, take_profit: px5, p_up: (x) => x == null ? "" : NF[3].format(x),
          executed: (x) => x === "True" || x === true ? "✓" : "" } })));
  }

  // model karşılaştırması + QQ testi
  const m = d.model;
  if (m && m.test) {
    const AD = { qcog: "kuantum", logistic: "lojistik (klasik)", logistic_order: "sıralı lojistik (klasik + sıra)" };
    const rows = [];
    for (const set of ["train", "test"]) for (const key of Object.keys(AD)) {
      const x = m[set]?.[key]; if (!x) continue;
      rows.push([set === "train" ? "eğitim" : "test", AD[key], x.auc, x.accuracy, x.log_loss, x.signal_share, x.hit_rate_on_signal]);
    }
    const qq = m.qq_test?.pairs || [];
    v.append(h("div", { class: "grid g2" },
      card("Model karşılaştırması", "Kuantum model, sıra bilgisi olan ve olmayan iki klasik modelle aynı veride. Test = eğitimde görülmemiş dönem." +
        (m.fit_info?.baslangic ? ` Kuantum eğitimi: ${m.fit_info.baslangic} rastgele başlangıç, eğitimin son ${NF[0].format(m.fit_info.dogrulama_bar)} barıyla doğrulama; seçilen epoch ${m.fit_info.en_iyi_epoch}` +
          (m.fit_info.dogrulama_auc != null ? `, doğrulama AUC ${m.fit_info.dogrulama_auc.toFixed(3)}.` : ".") : ""),
        dataTable({ columns: ["set", "model", "AUC", "isabet", "log_loss", "sinyal payı", "sinyalde isabet"], rows }, { filter: false })),
      card("QQ eşitliği testi", "|q_z| ≥ 2: sıra etkisi kuantum (projeksiyon) modeliyle açıklanamaz. Piyasada olay sırası rastgele atanmadığı için 'uyumlu' sonucu tek başına kanıt değildir.",
        qq.length ? dataTable({ columns: ["pair", "n_A_first", "n_B_first", "order_z", "q_z", "verdict"], rows: qq.map((r) => [r.pair, r.n_A_first, r.n_B_first, r.order_z, r.q_z, r.verdict]) },
          { filter: false, labels: { pair: "çift", n_A_first: "n (A önce)", n_B_first: "n (B önce)", order_z: "sıra z", q_z: "q z", verdict: "sonuç" },
            render: { n_A_first: (x) => NF[0].format(x), n_B_first: (x) => NF[0].format(x) }, signColor: [] })
          : h("div", { class: "muted" }, "Yeterli olay çifti yok"))));
  }

  if (tr.length) {
    v.append(card("İşlemler", "Sanal hesaptaki kapanmış işlemler (en yeni üstte).",
      dataTable({ columns: d.islemler.columns, rows: d.islemler.rows.slice().reverse() }, { maxH: 420,
        cols: ["side", "entry_ts", "entry_px", "exit_ts", "exit_px", "minutes", "pips", "pnl_usd", "exit_reason"],
        labels: { side: "yön", entry_ts: "giriş", entry_px: "giriş fiyatı", exit_ts: "çıkış", exit_px: "çıkış fiyatı", minutes: "dk", pips: "pip", pnl_usd: "P&L USD", exit_reason: "neden" },
        render: { side: yonTag, entry_ts: tsKisa, exit_ts: tsKisa, entry_px: px5, exit_px: px5, minutes: (x) => x == null ? "" : NF[0].format(x),
          pnl_usd: (x) => x == null ? "" : NF[0].format(x) }, signColor: ["pips", "pnl_usd"] })));
  }
};

// ====================================================================== EURUSD canlı sanal trade
const saat = (iso, sn) => iso ? new Date(iso).toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit", ...(sn ? { second: "2-digit" } : {}) }) : "";
const tarihSaat = (iso) => iso ? new Date(iso).toLocaleString("tr-TR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "";
const pipFmt = (x) => (x == null || !isFinite(x)) ? "-" : `${x > 0 ? "+" : ""}${NF[1].format(x)} pip`;

VIEWS.eurusd_canli = (v) => {
  const L = { kaynak: localStorage.getItem("eurusdKaynak") || "blpapi" };
  const ban = $("#banner");
  ban.className = "info";
  ban.textContent = "Canlı ekran SANAL hesapla işlem yapar; gerçek emir gönderilmez. 'Trade başlat' ile P&L sıfırdan sayılır.";
  $("#sub").textContent = "";
  const srcSel = h("select", { onchange: (e) => { L.kaynak = e.target.value; try { localStorage.setItem("eurusdKaynak", L.kaynak); } catch (_) { /* yok */ } } });
  const startBtn = h("button", { class: "btn primary", onclick: async () => {
    if (S.live?.durum?.ozet?.islem && !confirm("Yeni oturum başlasın mı? Önceki oturumun işlemleri arşive alınır, P&L sıfırdan sayılır.")) return;
    try { const r = await api("/api/eurusd/canli/basla", { kaynak: L.kaynak }); toast(r.mesaj); refresh(); } catch (e) { toast(e.message, true); } } }, "▶ Trade başlat");
  const stopBtn = h("button", { class: "btn danger", onclick: async () => {
    try { const r = await api("/api/eurusd/canli/durdur", {}); toast(r.mesaj); refresh(); } catch (e) { toast(e.message, true); } } }, "■ Durdur");
  const stat = h("span", { class: "muted" });
  const WIN = { "1": 60, "4": 240, "24": 1440 };
  let win = "24";
  try { win = localStorage.getItem("eurusdPencere") || "24"; } catch (_) { /* yok */ }
  if (!WIN[win]) win = "24";
  const winBtns = Object.keys(WIN).map((w) => h("button", { class: "btn" + (w === win ? " primary" : ""), style: "padding:3px 10px;font-size:12px", onclick: () => {
    win = w; try { localStorage.setItem("eurusdPencere", w); } catch (_) { /* yok */ }
    winBtns.forEach((b) => b.classList.toggle("primary", b.dataset.w === w));
    if (S.live) draw(S.live); } }, w === "24" ? "Gün (24 saat)" : `${w} saat`));
  winBtns.forEach((b, i) => { b.dataset.w = Object.keys(WIN)[i]; });
  const winBar = h("div", { class: "row-actions", style: "margin-bottom:8px;gap:6px" }, h("span", { class: "muted" }, "Pencere:"), ...winBtns);
  const kpis = h("div", { class: "kpis" });
  const [pb, pc] = canvasBox("tall");
  const posBox = h("div");
  const [eb, ec] = canvasBox("short");
  const trBox = h("div");
  const logBox = h("pre", { class: "log", style: "max-height:220px;white-space:pre-wrap" });
  v.append(
    h("div", { class: "card", style: "margin-bottom:14px" }, h("div", { class: "row-actions" },
      h("b", {}, "Veri kaynağı:"), srcSel, startBtn, stopBtn, h("span", { class: "spacer" }), stat)),
    kpis,
    h("div", { class: "grid g21" },
      card("EURUSD (1 dk)", "Mavi: orta fiyat, açık mavi alan: dakika içi en yüksek/en düşük. Açık pozisyonda kesikli çizgiler: giriş (lacivert), kâr al (yeşil), stop (kırmızı), değerleri sağda. ▲ alış, ▼ satış girişi, ● çıkış. Saatler bilgisayar saatiyle.", h("div", {}, winBar, pb)),
      h("div", { class: "grid" }, card("Pozisyon ve öneri", null, posBox), card("Oturum P&L (USD)", "Başlattığınız andan itibaren, açık pozisyon dahil.", eb))),
    card("Bu oturumdaki işlemler", "En yeni üstte.", trBox),
    card("Program çıktısı", "Canlı trade programının son satırları.", logBox));
  let priceChart = null, eqChart = null, lastKey = "";

  function draw(st) {
    S.live = st;
    const d = st.durum;
    if (srcSel.options.length === 0) Object.entries(st.kaynaklar || {}).forEach(([k, ad]) => srcSel.append(h("option", { value: k, selected: k === L.kaynak }, ad)));
    if (st.calisiyor && st.kaynak && srcSel.value !== st.kaynak) srcSel.value = st.kaynak;
    startBtn.disabled = st.calisiyor;
    stopBtn.disabled = !st.calisiyor;
    srcSel.disabled = st.calisiyor;
    const yas = d?.guncelleme ? Math.round((Date.now() - new Date(d.guncelleme)) / 1000) : null;
    stat.textContent = st.calisiyor
      ? `● Çalışıyor · ${st.kaynak_ad || ""} · ${st.basladi} başladı` + (yas != null ? ` · son güncelleme ${yas} sn önce` : " · ilk kotasyon bekleniyor")
      : (st.rc != null && st.rc !== 0 && st.rc !== 1 && st.rc !== -15 ? `Durdu (hata kodu ${st.rc}, program çıktısına bakın)` : "Durdu");
    stat.style.color = st.calisiyor ? "var(--green)" : "";
    const bayat = d?.son_kotasyon && !/Prova/.test(st.kaynak_ad || "") ? Math.round((Date.now() - new Date(d.son_kotasyon)) / 1000) : null;
    if (st.calisiyor && bayat != null && bayat > 120) {
      stat.textContent += ` · ⚠ ${Math.round(bayat / 60)} dk'dır yeni fiyat gelmedi (Bloomberg bağlantısını / Excel'i kontrol edin)`;
      stat.style.color = "var(--orange, #d97706)";
    }
    logBox.textContent = (st.log || []).join("\n");
    logBox.scrollTop = logBox.scrollHeight;
    if (!d) {
      kpis.replaceChildren(h("div", { class: "kpi" }, h("div", { class: "k" }, "Oturum"), h("div", { class: "v" }, "Başlamadı"),
        h("div", { class: "s" }, "Kaynağı seçip 'Trade başlat'a basın. Bloomberg yoksa 'Prova' ile deneyin.")));
      return;
    }
    const o = d.ozet || {};
    const k = (key, val, sub, cls) => h("div", { class: "kpi " + (cls || "") }, h("div", { class: "k" }, key), h("div", { class: "v" }, val), sub ? h("div", { class: "s" }, sub) : null);
    const pc_ = (x) => x > 0 ? "good" : x < 0 ? "bad" : "";
    kpis.replaceChildren(
      k("Oturum P&L", usd(o.toplam_usd), `${pipFmt(o.toplam_pip)} · ${tarihSaat(d.oturum_baslangic)}'dan beri`, pc_(o.toplam_usd)),
      k("Gerçekleşen", usd(o.gerceklesen_usd), `komisyon ${NF[0].format(o.komisyon_usd || 0)} USD`, pc_(o.gerceklesen_usd)),
      k("Açık pozisyon K/Z", usd(o.acik_usd), d.pozisyon ? pipFmt(d.pozisyon.pip) : "pozisyon yok", pc_(o.acik_usd)),
      k("İşlem", o.islem ?? 0, `${o.kazanan ?? 0} kazanan · ${o.kaybeden ?? 0} kaybeden`),
      k("İşlem başına", o.islem_basi_usd != null ? usd(o.islem_basi_usd) : "-", o.islem_basi_pip != null ? pipFmt(o.islem_basi_pip) : "", pc_(o.islem_basi_usd)),
      k("Kazanma oranı", o.kazanma_orani != null ? `%${NF[0].format(o.kazanma_orani * 100)}` : "-",
        `kâr faktörü ${o.kar_faktoru != null ? NF[2].format(o.kar_faktoru) : "-"}`),
      k("Ort. kazanç / kayıp", `${o.ort_kazanc_usd != null ? NF[0].format(o.ort_kazanc_usd) : "-"} / ${o.ort_kayip_usd != null ? NF[0].format(o.ort_kayip_usd) : "-"}`,
        `en iyi ${o.en_iyi_usd != null ? NF[0].format(o.en_iyi_usd) : "-"} · en kötü ${o.en_kotu_usd != null ? NF[0].format(o.en_kotu_usd) : "-"} USD`),
      k("Maks. düşüş", usd(o.maks_dusus_usd), o.ort_sure_dk != null ? `ort. süre ${NF[0].format(o.ort_sure_dk)} dk` : "", (o.maks_dusus_usd || 0) < 0 ? "warn" : ""),
    );

    // pozisyon kartı
    const p = d.pozisyon, r = d.oneri;
    const row = (a, b, cls) => h("div", { style: "display:flex;justify-content:space-between;padding:4px 0;border-bottom:1px solid var(--line)" }, h("span", { class: "muted" }, a), h("b", { class: cls || "" }, b));
    const kids = [row("Fiyat (alış / satış)", `${px5(d.bid)} / ${px5(d.ask)}`), row("Spread", `${NF[1].format(d.spread_pip)} pip`),
      row("Son kotasyon", tarihSaat(d.son_kotasyon) + (d.son_kotasyon ? " " + saat(d.son_kotasyon, true).slice(-2) + " sn" : "")),
      row("P(yukarı)", d.p_yukari != null ? NF[3].format(d.p_yukari) : "hesaplanıyor")];
    if (p) {
      const sgn = p.yon === "LONG" ? 1 : -1;
      kids.unshift(h("div", { style: "font-size:20px;font-weight:650;margin-bottom:6px" }, yonTag(p.yon), ` ${NF[0].format(p.miktar_eur / 1e6)} mn EUR @ ${px5(p.giris)}`),
        row("Kâr al (TP)", p.kar_al != null ? `${px5(p.kar_al)}  (${pipFmt(sgn * (p.kar_al - p.giris) / 1e-4)})` : "-", "pos"),
        row("Stop (SL)", p.stop != null ? `${px5(p.stop)}  (${pipFmt(sgn * (p.stop - p.giris) / 1e-4)})` : "-", "neg"),
        row("Anlık K/Z", `${pipFmt(p.pip)} · ${usd(p.usd)}`, p.usd >= 0 ? "pos" : "neg"),
        row("Süre", `${NF[0].format(p.sure_dk)} dk (giriş ${saat(p.giris_zaman)})`));
    } else {
      kids.unshift(h("div", { style: "font-size:18px;font-weight:650;margin-bottom:6px" }, "Pozisyon yok"),
        row("Model önerisi", r ? r.action : "-"), r?.reason ? row("Neden", r.reason) : null);
    }
    posBox.replaceChildren(...kids.filter(Boolean));

    // fiyat grafiği
    const g = (d.grafik || []).slice(-WIN[win]);
    const labels = g.map((b) => saat(b[0]));
    const idx = new Map(g.map((b, i) => [b[0].slice(0, 16), i]));
    const at = (iso) => iso ? idx.get(new Date(new Date(iso).getTime() - new Date(iso).getSeconds() * 1000 - new Date(iso).getMilliseconds()).toISOString().slice(0, 16)) : undefined;
    const pts = (arr) => { const a = new Array(g.length).fill(null); arr.forEach(([i, y]) => { if (i !== undefined) a[i] = y; }); return a; };
    const buys = [], sells = [], exits = [];
    (d.islemler || []).forEach((t) => { (t.yon === "LONG" ? buys : sells).push([at(t.giris_zaman), t.giris]); exits.push([at(t.cikis_zaman), t.cikis]); });
    if (p) (p.yon === "LONG" ? buys : sells).push([at(p.giris_zaman), p.giris]);
    const hline = (y) => g.map(() => (p && y != null) ? y : null);
    const ds = [
      { label: "en yüksek", data: g.map((b) => b[2]), borderWidth: 0, pointRadius: 0, fill: "+1", backgroundColor: "rgba(37,99,235,0.10)" },
      { label: "en düşük", data: g.map((b) => b[3]), borderWidth: 0, pointRadius: 0, fill: false },
      { label: "EURUSD", data: g.map((b) => b[4]), borderColor: COL.blue, borderWidth: 1.6, pointRadius: 0, tension: 0 },
      { label: "giriş", data: hline(p?.giris), borderColor: COL.navy, borderDash: [5, 4], borderWidth: 1.5, pointRadius: 0 },
      { label: "kâr al", data: hline(p?.kar_al), borderColor: COL.green, borderDash: [5, 4], borderWidth: 1.5, pointRadius: 0 },
      { label: "stop", data: hline(p?.stop), borderColor: COL.red, borderDash: [5, 4], borderWidth: 1.5, pointRadius: 0 },
      { label: "alış", data: pts(buys), showLine: false, pointStyle: "triangle", pointRadius: 8, backgroundColor: COL.green, borderColor: COL.green },
      { label: "satış", data: pts(sells), showLine: false, pointStyle: "triangle", rotation: 180, pointRadius: 8, backgroundColor: COL.red, borderColor: COL.red },
      { label: "çıkış", data: pts(exits), showLine: false, pointStyle: "circle", pointRadius: 5, backgroundColor: COL.orange, borderColor: COL.orange },
    ];
    if (!priceChart) {
      const seviyeEtiket = { id: "seviyeEtiket", afterDatasetsDraw(c) {
        const cx = c.ctx, a = c.chartArea;
        cx.save(); cx.font = "600 11px system-ui, sans-serif"; cx.textBaseline = "middle";
        c.data.datasets.forEach((dd, i) => {
          if (!["giriş", "kâr al", "stop"].includes(dd.label) || !c.isDatasetVisible(i)) return;
          const yv = dd.data.find((x) => x != null);
          if (yv == null) return;
          const yp = c.scales.y.getPixelForValue(yv);
          if (yp < a.top || yp > a.bottom) return;
          const t = `${dd.label === "kâr al" ? "TP" : dd.label === "stop" ? "SL" : "giriş"} ${px5(yv)}`;
          const w = cx.measureText(t).width + 10;
          cx.fillStyle = dd.borderColor; cx.fillRect(a.right - w, yp - 8, w, 16);
          cx.fillStyle = "#fff"; cx.fillText(t, a.right - w + 5, yp);
        });
        cx.restore(); } };
      priceChart = chart(pc, { type: "line", data: { labels, datasets: ds }, plugins: [seviyeEtiket], options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        plugins: { legend: { labels: { filter: (it) => !["en yüksek", "en düşük"].includes(it.text) } },
          tooltip: { filter: (it) => it.raw != null && !["en yüksek", "en düşük"].includes(it.dataset.label),
            callbacks: { label: (c) => `${c.dataset.label}: ${px5(c.raw)}` } } },
        scales: { x: { ticks: { maxTicksLimit: 12, autoSkip: true } }, y: { ticks: { callback: (x) => Number(x).toFixed(4) } } } } });
    } else {
      priceChart.data.labels = labels;
      ds.forEach((x, i) => { priceChart.data.datasets[i].data = x.data; });
      priceChart.update("none");
    }
    // oturum P&L eğrisi
    const e = o.egri || [];
    if (!eqChart) {
      eqChart = chart(ec, { type: "line", data: { labels: e.map((x) => saat(x[0])), datasets: [{ label: "P&L", data: e.map((x) => x[1]),
        borderColor: COL.teal, backgroundColor: "rgba(13,148,136,0.12)", fill: true, pointRadius: 0 }] },
        options: { maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { x: { ticks: { maxTicksLimit: 6 } } } } });
    } else {
      eqChart.data.labels = e.map((x) => saat(x[0]));
      eqChart.data.datasets[0].data = e.map((x) => x[1]);
      eqChart.update("none");
    }
    // işlemler (yalnızca değişince yeniden çiz: kaydırma konumu bozulmasın)
    const key = JSON.stringify((d.islemler || []).length);
    if (key !== lastKey) {
      lastKey = key;
      const cols = ["yon", "giris_zaman", "giris", "kar_al", "stop", "cikis_zaman", "cikis", "sure_dk", "pip", "usd", "neden"];
      const rows = (d.islemler || []).slice().reverse().map((t) => cols.map((c) => t[c]));
      trBox.replaceChildren(rows.length ? dataTable({ columns: cols, rows }, { maxH: 360, filter: false,
        labels: { yon: "yön", giris_zaman: "giriş", giris: "giriş fiyatı", kar_al: "TP", stop: "SL", cikis_zaman: "çıkış", cikis: "çıkış fiyatı", sure_dk: "dk", pip: "pip", usd: "USD", neden: "neden" },
        render: { yon: yonTag, giris_zaman: tarihSaat, cikis_zaman: tarihSaat, giris: px5, kar_al: px5, stop: px5, cikis: px5,
          sure_dk: (x) => NF[0].format(x), usd: (x) => NF[0].format(x), pip: (x) => NF[1].format(x) }, signColor: ["pip", "usd"] })
        : h("div", { class: "muted" }, "Bu oturumda henüz kapanmış işlem yok."));
    }
  }
  async function refresh() {
    try { draw(await api("/api/eurusd/canli")); } catch (e) { stat.textContent = `Panel sunucusuna ulaşılamadı: ${e.message}`; }
  }
  refresh();
  S.liveTimer = setInterval(refresh, 2000);
};

// ====================================================================== yönlendirme, durum, iş takibi
async function render() {
  if (S.liveTimer) { clearInterval(S.liveTimer); S.liveTimer = null; }
  destroyCharts();
  const v = $("#view");
  v.replaceChildren();
  $("#title").textContent = TITLES[S.view] || "";
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.v === S.view));
  const oz = S.ozet;
  $("#sub").textContent = oz?.meta ? `Son sonuç: ${oz.meta.tarih} · üretildi ${oz.meta.olusturma}${oz.meta.sentetik ? " · SENTETİK" : ""}` : "Henüz sonuç yok";
  const ban = $("#banner");
  ban.className = "";
  ban.textContent = "";
  if (oz?.meta?.sentetik) { ban.className = "warn"; ban.textContent = "Gösterilen sonuç SENTETİK (gerçek olmayan) piyasadan. Bloomberg ile çalıştırınca gerçek sonuçlar gelir."; }
  try { await VIEWS[S.view](v); } catch (e) { console.error(e); v.append(empty("Bu sayfa çizilemedi", e.message)); }
}
function go(view) { S.view = view; location.hash = view; render(); }
async function loadDurum() {
  S.durum = await api("/api/durum");
  $("#ver").textContent = `sürüm ${S.durum.surum} · Python ${S.durum.python}`;
  const sel = $("#jobSel");
  if (!sel.options.length) S.durum.isler.forEach((j) => sel.append(h("option", { value: j.key }, j.baslik)));
  $("#sideFoot").replaceChildren(
    h("div", {}, h("span", { class: "dot", style: `background:${S.durum.blpapi ? "#22c55e" : "#f59e0b"}` }), S.durum.blpapi ? "Bloomberg API hazır" : "Bloomberg API yok"),
    h("div", {}, `Kâğıt listesi: ${S.durum.evren}`), h("div", { style: "word-break:break-all;opacity:.75" }, S.durum.kok));
  setPill(S.durum.is);
}
async function loadOzet() { try { S.ozet = await api("/api/ozet"); } catch (e) { S.ozet = null; } }
function setPill(st) {
  const p = $("#jobPill");
  const btn = $("#runBtn");
  if (st?.calisiyor) { p.className = "pill run"; p.textContent = `${st.baslik} çalışıyor`; btn.disabled = true; }
  else if (st?.rc === 0) { p.className = "pill ok"; p.textContent = `Bitti ${st.bitti || ""}`; btn.disabled = false; }
  else if (st?.rc != null) { p.className = "pill err"; p.textContent = `Hata (${st.rc})`; btn.disabled = false; }
  else { p.className = "pill"; p.textContent = "Hazır"; btn.disabled = false; }
}
async function runJob(key) {
  try {
    await api("/api/calistir", { is: key });
    S.log = []; S.logFrom = 0;
    S.returnTo = key.startsWith("eurusd") ? "eurusd" : null;   // EURUSD işi bitince EURUSD sayfasına dön
    toast("Başladı — log Çalıştır sayfasında");
    if (S.view !== "calistir") go("calistir");
    poll();
  } catch (e) { toast(e.message, true); }
}
async function poll() {
  if (S.polling) return;
  S.polling = true;
  try {
    for (;;) {
      const st = await api(`/api/is?from=${S.logFrom}`);
      S.log.push(...st.satirlar);
      S.logFrom = st.satir_sayisi;
      S.durum.is = st;
      setPill(st);
      drawLog();
      if (!st.calisiyor) {
        if (st.rc === 0) toast(`${st.baslik} bitti`); else if (st.rc != null) toast(`${st.baslik} hatayla bitti (kod ${st.rc}) — log'a bakın`, true);
        await loadOzet();
        await loadDurum();
        if (S.returnTo && st.rc === 0) { const r = S.returnTo; S.returnTo = null; go(r); }
        else if (S.view !== "calistir") render(); else { $("#sub").textContent = S.ozet?.meta ? `Son sonuç: ${S.ozet.meta.tarih} · üretildi ${S.ozet.meta.olusturma}` : ""; }
        break;
      }
      await new Promise((r) => setTimeout(r, 1200));
    }
  } catch (e) { toast(`Panel sunucusuna ulaşılamadı: ${e.message}`, true); }
  S.polling = false;
}

async function init() {
  document.querySelectorAll("#nav a").forEach((a) => a.addEventListener("click", () => go(a.dataset.v)));
  $("#runBtn").addEventListener("click", () => runJob($("#jobSel").value));
  const hv = location.hash.slice(1);
  if (hv && VIEWS[hv]) S.view = hv;
  try { await loadDurum(); } catch (e) { toast(`Sunucuya ulaşılamadı: ${e.message}`, true); return; }
  await loadOzet();
  try { const st = await api("/api/is?from=0"); S.log = st.satirlar; S.logFrom = st.satir_sayisi; } catch (e) { /* yok */ }
  render();
  if (S.durum.is?.calisiyor) poll();
}
window.addEventListener("hashchange", () => { const hv = location.hash.slice(1); if (hv && VIEWS[hv] && hv !== S.view) { S.view = hv; render(); } });
init();
