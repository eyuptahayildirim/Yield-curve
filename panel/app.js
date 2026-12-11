/* DİBS eğri paneli — tek sayfalık arayüz (Chart.js yerel kopyası ile; internet gerekmez). */
"use strict";

const S = { durum: null, ozet: null, kag: null, olay: null, scn: null, view: "genel", logFrom: 0, log: [],
            charts: [], polling: false, lastRun: null };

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
  if (c.includes("bp")) return 0;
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
          return r ? `${r.kimlik || r.isin} ${r.ad || ""}: %${y}` : `${c.dataset.label}: %${y}`;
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
  if (e.tlref != null) ds.push({ label: "TLREF", data: [{ x: 0, y: e.tlref }, { x: e.fwd_T[e.fwd_T.length - 1], y: e.tlref }],
                                  borderColor: COL.grey, borderDash: [2, 3], borderWidth: 1.4, pointRadius: 0 });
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
    { label: "Kısa uç bazı (ilk segment − TLREF, bp)", data: g["kısa_uç_bazı_bp"], borderColor: COL.purple, borderWidth: 1.6, pointRadius: 0 },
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
    title: (c) => { const r = ser[c[0].dataIndex]; return `${r.kimlik || r.isin} — ${r.ad || ""}`; },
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

// ====================================================================== görünümler
const VIEWS = {};
const TITLES = { genel: "Genel bakış", egri: "Eğri ve bulut", rc: "Rich / cheap", likit: "Likit olmayan seriler",
  ppk: "PPK: ima edilen yol ve senaryolar", fiyat: "Fiyat kaynakları (ISL1 → BGN → BVAL)", kalite: "Veri ve uyum kalitesi",
  kagitlar: "Kâğıt listesi (BOND.xlsx)", olaylar: "Olay takvimi (events.csv)", ayarlar: "Ayarlar", calistir: "Çalıştır ve log",
  ciktilar: "Çıktılar" };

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
  v.append(h("div", { class: "kpis" },
    k("Tarih", oz.meta.tarih, `valör ${oz.meta.valor}`),
    k("Fiyatlama RMSE", rmse != null ? `${NF[1].format(rmse)} bp` : "-", "ağırlıklı", rmse > 30 ? "warn" : "good"),
    k("Kotasyonlu seri", kpiVal("Eğrideki tahvil") ?? "-", `iyi kotasyonlu: ${kpiVal("İyi kotasyonlu") ?? "-"}`),
    k("TLREF", oz.egri.tlref != null ? `%${NF[2].format(oz.egri.tlref)}` : "-", "gecelik, basit"),
    k("Kısa uç bazı", baz != null ? `${NF[0].format(baz)} bp` : "-", "ilk segment − TLREF", baz != null && Math.abs(baz) > 300 ? "warn" : ""),
    k("Sinyal", sigs.length, `${sigs.filter((r) => String(r.sinyal).startsWith("AL")).length} AL · ${sigs.filter((r) => String(r.sinyal).startsWith("SAT")).length} SAT`),
    k("Bugünkü uyum", uyum.startsWith("İYİ") ? "İYİ" : "KÖTÜ", uyum.startsWith("İYİ") ? `kötü gün: ${kpiVal("Geçmişte kötü") ?? "-"}` : uyum, uyum.startsWith("İYİ") ? "good" : "bad"),
  ));
  const [cb, cc] = canvasBox("tall");
  const [sb, sc] = canvasBox("short");
  v.append(h("div", { class: "grid g21" },
    card("Nominal DİBS eğrisi", "Yeşil: iyi kotasyon · içi boş: geniş makas/son fiyat · kırmızı yıldız: gösterge · lacivert tire: modelin seri getirisi (kupon etkisi dahil; nokta ile tire arası = seriye özgü spread) · mavi alan: Kalman %90 bandı.", cb),
    h("div", { class: "grid" },
      card("Fiyat kaynakları (bugün)", "ISL1 bugün güncellendiyse ISL1, değilse BGN, o da değilse BVAL.", oz.fiyat_sayilari ? sb : h("div", { class: "muted" }, "Bu çalıştırmada fiyat çekimi yok (sentetik/CSV).")),
      card("Sinyaller", "z-skor ve maliyet filtresinden geçen seriler.", sigs.length ? dataTable({ columns: oz.seriler.columns, rows: oz.seriler.rows.filter((r) => r[oz.seriler.columns.indexOf("sinyal")]) },
        { cols: ["kimlik", "vadeye_yil", "gösterge_spread_avantaj_bp", "gösterge_spread_z", "sinyal"], filter: false, maxH: 260,
          labels: { vadeye_yil: "vade (y)", gösterge_spread_avantaj_bp: "avantaj bp", gösterge_spread_z: "z" }, render: { sinyal: sigTag },
          signColor: ["gösterge_spread_avantaj_bp"] }) : h("div", { class: "muted" }, "Bugün sinyal yok.")),
    )));
  curveChart(cc, oz);
  if (oz.fiyat_sayilari) srcChart(sc, oz.fiyat_sayilari);
  const ppk = oz.ppk && (oz.ppk.PPK_ima || Object.values(oz.ppk)[0]);
  const [fb, fc] = canvasBox();
  v.append(h("div", { class: "grid g2" },
    card("Piyasanın ima ettiği politika faizi yolu", "Gecelik forward: PPK tarihlerinde basamak yapar. Gri kesik çizgi TLREF.", fb),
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
    card("Gecelik forward ve PPK basamakları", "İlk segment TLREF'e yumuşak bağlıdır; kısa bonolar TLREF'ten farklıysa fark 'kısa uç bazı' olarak görünür.", fb),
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
  const keyCols = ["kimlik", "isin", "ad", "vadeye_yil", "gösterge", "piyasa_getiri_%", "makas_bp", "gösterge_spread_bp", "gösterge_spread_z",
    "gösterge_spread_avantaj_bp", "bulut_σ_bp", "z_bulutlu", "kalman_spread_bp", "carry_roll_bp", "sinyal", "olay"];
  let all = false;
  const draw = () => holder.replaceChildren(dataTable(oz.seriler, {
    cols: all ? null : keyCols, maxH: 620,
    rowFilter: (r) => (!onlySig || r.sinyal) && (!onlyGood || r.iyi_kotasyon),
    labels: { vadeye_yil: "vade (y)", "piyasa_getiri_%": "getiri %", gösterge_spread_bp: "spread bp", gösterge_spread_z: "z",
              gösterge_spread_avantaj_bp: "avantaj bp", "bulut_σ_bp": "bulut σ", kalman_spread_bp: "KF spread", carry_roll_bp: "carry+roll bp" },
    render: { sinyal: sigTag, gösterge: (x) => (x ? "★" : "") },
    signColor: ["gösterge_spread_avantaj_bp", "gösterge_spread_bp", "carry_roll_bp"],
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
    dataTable(t, { cols: ["kimlik", "isin", "ad", "vadeye_yil", "son_iyi_kotasyon", "kaç_iş_günü_önce", "kf_adil_getiri_%", "kf_adil_temiz_fiyat",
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
    h("td", {}, h("input", { type: "number", step: "25", value: r.change_bp, onchange: (e) => (r.change_bp = e.target.value) })),
    h("td", {}, h("input", { type: "number", step: "0.05", min: "0", max: "1", value: r.prob, onchange: (e) => (r.prob = e.target.value) })),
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
      "Her kâğıt için: ISL1'in LAST_UPDATE_DT'si bugünse ISL1; bugünden eskiyse BGN'in LAST_UPDATE_DT'si bugünse BGN; o da eskiyse BVAL (tarihine bakılmaz). ",
      "BVAL da boşsa: eski fiyat varsa BAYAT (bugünkü eğriye girmez, adil fiyatı Likit olmayan sayfasında), hiç fiyat yoksa YOK. ",
      "Aynı kural, output klasöründeki fiyat_kontrol Excel'inde Bloomberg BDP formülleriyle de uygulanır.")),
    card("Dağılım", null, sb)));
  srcChart(sc, oz.fiyat_sayilari || {});
  const c = oz.fiyat.columns;
  const pcs = [...new Set(c.filter((x) => x.endsWith("_güncelleme")).map((x) => x.replace("_güncelleme", "")))];
  const cols = ["kimlik", "isin", "kaynak", "fiyat", "fiyat_tarihi", ...pcs.flatMap((p) => [`${p}_güncelleme`, `${p}_fiyat`]), "son_bilinen_tarih", "neden"];
  v.append(card("Kâğıt bazında", "Python'un her kaynaktan gördüğü son güncelleme tarihi ve fiyat; seçim nedeni.",
    dataTable(oz.fiyat, { cols, maxH: 640, render: { kaynak: srcTag } })));
};

VIEWS.kalite = (v) => {
  const n = needOzet(); if (n) return v.append(n);
  const oz = S.ozet;
  const t = oz.kalite;
  const bad = t ? t.rows.filter((r) => r[t.columns.indexOf("durum")] === "KÖTÜ").length : 0;
  const scr = t ? t.rows.filter((r) => r[t.columns.indexOf("ayıklanan_veri_hatası")]).length : 0;
  v.append(h("div", { class: "kpis" },
    h("div", { class: "kpi " + (bad ? "warn" : "good") }, h("div", { class: "k" }, "Kötü uyumlu gün"), h("div", { class: "v" }, `${bad} / ${t ? t.rows.length : 0}`), h("div", { class: "s" }, "spread istatistiğine, z-skora, backtest'e ve Kalman'a girmedi")),
    h("div", { class: "kpi " + (scr ? "warn" : "good") }, h("div", { class: "k" }, "Veri hatası ayıklanan gün"), h("div", { class: "v" }, scr), h("div", { class: "s" }, "vadeye yakın bayat bono, aralık dışı getiri…")),
    h("div", { class: "kpi" }, h("div", { class: "k" }, "Kısa uç bazı (bugün)"), h("div", { class: "v" }, oz.baz_bp?.kalman != null ? `${NF[0].format(oz.baz_bp.kalman)} bp` : "-"), h("div", { class: "s" }, "ilk segment − TLREF (Kalman)"))));
  if (oz.gecmis) {
    const [bb, bc] = canvasBox();
    v.append(card("Kısa uç bazı ve uyum hatası (geçmiş)", "Baz: eğrinin bugün→ilk PPK segmenti ile TLREF farkı. Kalıcı ise kısa bonolar TLREF'ten farklı fiyatlanıyor demektir.", bb));
    basisChart(bc, oz);
  }
  v.append(card("Günlük uyum kalitesi", "Önce kötü günler ve veri hatası olan günler. “En çok sapan 3 seri” kötü günün nedenini gösterir.",
    dataTable(t, { maxH: 600, render: { durum: (x) => h("span", { class: "tag " + (x === "KÖTÜ" ? "kotu" : "iyi") }, x) } })));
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
    h("td", {}, h("input", { type: "number", step: "0.1", value: r.amount_mn, onchange: (e) => (r.amount_mn = e.target.value) })),
    h("td", {}, h("input", { type: "number", step: "0.01", value: r.yield_pct, onchange: (e) => (r.yield_pct = e.target.value) })),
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

VIEWS.ayarlar = (v) => {
  const F = (S.durum?.ayarlar || []).filter((f) => f.key !== "ppk_dates");
  const groups = [...new Set(F.map((f) => f.group))];
  const vals = {}, reset = new Set();
  const toText = (f, x) => (Array.isArray(x) ? x.join(", ") : x ?? "");
  for (const g of groups) {
    const grid = h("div", { class: "form-grid" });
    for (const f of F.filter((x) => x.group === g)) {
      let inp;
      if (f.type === "bool") inp = h("input", { type: "checkbox", checked: !!f.value, onchange: (e) => (vals[f.key] = e.target.checked) });
      else inp = h("input", { type: f.type === "int" || f.type === "float" ? "number" : "text", step: f.type === "float" ? "any" : "1",
                              value: toText(f, f.value), onchange: (e) => (vals[f.key] = e.target.value) });
      const def = toText(f, f.default);
      grid.append(h("label", {}, f.label, f.overridden ? h("span", { class: "badge" }, "panelden") : null),
        h("div", {}, inp, h("div", { class: "help" }, f.help, def !== "" ? ` Varsayılan (settings.py): ${def}.` : "",
          f.overridden ? h("a", { href: "#", style: "margin-left:8px", onclick: (e) => { e.preventDefault(); reset.add(f.key); delete vals[f.key];
            inp.value = def; if (f.type === "bool") inp.checked = !!f.default; toast("Kaydedince varsayılana döner"); } }, "varsayılana dön") : null)));
    }
    v.append(card(g, null, grid));
  }
  v.append(h("div", { class: "row-actions" }, h("span", { class: "spacer" }),
    h("button", { class: "btn primary", onclick: async () => {
      try { toast((await api("/api/ayarlar", { degerler: vals, sifirla: [...reset] })).mesaj); await loadDurum(); render(); } catch (e) { toast(e.message, true); }
    } }, "Ayarları kaydet")));
  v.append(h("div", { class: "muted", style: "font-size:12px" }, "Ayarlar kurulum klasöründeki ayarlar.json'a yazılır ve settings.py'nin üstüne uygulanır. Bir sonraki çalıştırmada geçerli olur."));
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

// ====================================================================== yönlendirme, durum, iş takibi
async function render() {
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
        if (S.view !== "calistir") render(); else { $("#sub").textContent = S.ozet?.meta ? `Son sonuç: ${S.ozet.meta.tarih} · üretildi ${S.ozet.meta.olusturma}` : ""; }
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
