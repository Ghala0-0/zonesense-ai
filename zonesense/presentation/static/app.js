(() => {
  "use strict";

  const state = {
    user: null,
    activeView: "monitoring",
    statusFilter: "all",
    alertSort: "priority",
    searchQuery: "",
    zones: [],
    statusSummary: { normal: 0, warning: 0, critical: 0, unavailable: 0 },
    energySummary: { total_estimated_kwh: 0, total_runtime_minutes: 0, waste_zones_count: 0 },
    twin: null,
    sandboxMode: false,
    sandboxTargetZone: null,
    sandboxProjection: null,
    alerts: [],
    maintenance: [],
    audit: [],
    selectedIncidentId: null,
    loadedIncidentId: null,
    incidentRequest: 0,
    alertFilter: "all",
    selectedAlertId: null,
    twinTab: "map",
    twinFloor: null,
    twinZone: null,
    configRenderedZone: null,
    powerDirty: false,
    forecastRequest: null,
    forecastKey: null,
    forecastAction: null,

    pollHandle: null,
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  const METRIC_META = {
    co2: { label: "CO₂", unit: "ppm", warn: 1000, crit: 1500, min: 350, max: 1900 },
    temperature: { label: "Temp", unit: "°C", warn: 26, crit: 30, min: 16, max: 34 },
    humidity: { label: "Humidity", unit: "%", warn: 60, crit: 75, min: 20, max: 85 },
    sound_level: { label: "Sound", unit: "dB", warn: 70, crit: 85, min: 30, max: 95 },
  };

  const FLOOR_ORDER = ["Floor 3", "Floor 2", "Floor 1", "Ground Floor", "Basement"];

  const formatAction = (s) => String(s || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

  function esc(v) {
    return String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function fmtTime(iso) {
    if (!iso) return "—";
    try { return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }); }
    catch { return iso; }
  }

  function fmtDateTime(iso) {
    if (!iso) return "—";
    try { return new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }); }
    catch { return iso; }
  }

  function showToast(msg) {
    const el = $("#toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => el.classList.add("hidden"), 3400);
  }

  async function api(path, options = {}) {
    const res = await fetch(path, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const body = await res.json().catch(() => ({}));
    if (res.status === 401 && state.user) { showLogin(); throw new Error("Session expired"); }
    if (!res.ok) throw new Error(body.error || `Request failed (${res.status})`);
    return body;
  }

  function badge(status) {
    const s = (status || "unavailable").toLowerCase();
    return `<span class="status-label status-${esc(s)}">${esc(s)}</span>`;
  }

  const isResident = () => state.user && state.user.role === "building_resident";
  const isTechnician = () => state.user && state.user.role === "hvac_technician";

  // ---------------- Charts (Gauge, Density Map, Spline, 4-Axis Radar) ----------------
  function renderComfortGauge() {
    const total = state.zones.length || 1;
    const s = state.statusSummary;
    const score = Math.max(0, Math.min(100, Math.round(
      ((s.normal * 100 + s.warning * 60 + s.unavailable * 40 + s.critical * 15) / total)
    )));

    const r = 74;
    const cx = 100;
    const cy = 94;
    const circ = Math.PI * r;
    const offset = circ * (1 - score / 100);

    const gaugeEl = $("#comfort-gauge");
    if (gaugeEl) {
      gaugeEl.innerHTML = `
      <svg width="200" height="118" viewBox="0 0 200 118" aria-label="Building Comfort Score ${score} out of 100">
        <defs><linearGradient id="comfortRose" x1="0" y1="0" x2="1" y2="0"><stop stop-color="#f2a2bc"/><stop offset="1" stop-color="#c34471"/></linearGradient></defs>
        <path d="M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${cx + r} ${cy}" fill="none" stroke="#eee3e9" stroke-width="14" stroke-linecap="round"/>
        <path d="M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${cx + r} ${cy}" fill="none" stroke="url(#comfortRose)" stroke-width="14" stroke-linecap="round"
              stroke-dasharray="${circ.toFixed(1)}" stroke-dashoffset="${offset.toFixed(1)}"/>
        <text x="${cx}" y="${cy - 18}" text-anchor="middle" fill="#47303d" font-family="Plus Jakarta Sans, sans-serif" font-size="30" font-weight="700">${score}<tspan font-size="14" fill="#816d78">/100</tspan></text>
        <text x="${cx}" y="${cy + 2}" text-anchor="middle" fill="#ce4d79" font-family="Plus Jakarta Sans, sans-serif" font-size="11" font-weight="600">Comfort index</text>
      </svg>
    `;
    }

    const bdEl = $("#comfort-breakdown");
    if (bdEl) {
      bdEl.innerHTML = `
      <div class="breakdown-row"><span>Normal zones</span><strong class="mono">${s.normal || 0}</strong></div>
      <div class="breakdown-row"><span>Warning zones</span><strong class="mono">${s.warning || 0}</strong></div>
      <div class="breakdown-row"><span>Critical zones</span><strong class="mono">${s.critical || 0}</strong></div>
      <div class="breakdown-row"><span>Unavailable</span><strong class="mono">${s.unavailable || 0}</strong></div>
      <div class="breakdown-row"><span>Energy waste flags</span><strong class="mono" style="color:var(--zs-waste);">${state.energySummary.waste_zones_count || 0}</strong></div>
    `;
    }
  }

  function renderDensityMap() {
    const mapEl = $("#density-map");
    if (!mapEl) return;
    const order = ["temperature", "co2", "humidity", "sound_level"];
    const headers = `
      <div></div>
      <div class="density-hdr">Temp <small>°C</small></div>
      <div class="density-hdr">CO₂</div>
      <div class="density-hdr">Humidity <small>%</small></div>
      <div class="density-hdr">Sound <small>dB</small></div>
    `;
    const rows = state.zones.map((z) => {
      const cells = order.map((mtype) => {
        const s = z.sensors.find((x) => x.sensor_type === mtype);
        const avail = s && s.availability_status === "available";
        const sev = avail ? (s.last_severity || "normal") : "unavailable";
        const val = avail && s.last_value !== null ? `${s.last_value}` : "N/A";
        return `<button type="button" class="density-cell dc-${esc(sev)}" data-open-zone="${esc(z.zone_id)}" title="${esc(z.zone_id)} ${esc(mtype)}: ${esc(val)}">${esc(val)}</button>`;
      }).join("");
      return `<button type="button" class="density-zone" data-open-zone="${esc(z.zone_id)}">${esc(z.zone_id)}</button>${cells}`;
    }).join("");

    mapEl.innerHTML = headers + rows;
  }

  function buildSplinePath(points) {
    if (!points.length) return "";
    let d = `M ${points[0][0].toFixed(1)} ${points[0][1].toFixed(1)}`;
    for (let i = 0; i < points.length - 1; i++) {
      const [x0, y0] = points[i];
      const [x1, y1] = points[i + 1];
      const cx = (x0 + x1) / 2;
      d += ` C ${cx.toFixed(1)} ${y0.toFixed(1)}, ${cx.toFixed(1)} ${y1.toFixed(1)}, ${x1.toFixed(1)} ${y1.toFixed(1)}`;
    }
    return d;
  }

  function renderMainSplineChart() {
    const container=$("#main-spline-chart");
    if(!container)return;
    const zones=state.zones;
    if(!zones.length){container.innerHTML='<div class="empty-state">No sensor data.</div>';return;}
    const W=Math.max(350,zones.length*45),H=205,padL=24,padR=19,padT=25,padB=24;
    const plotW=W-padL-padR,plotH=H-padT-padB,baseY=padT+plotH;
    const xAt=i=>zones.length===1?padL+plotW/2:padL+i/(zones.length-1)*plotW;
    const read=(z,k)=>{const v=z.sensors.find(x=>x.sensor_type===k);return v?.availability_status==="available"&&v.last_value!=null?Number(v.last_value):null;};
    const lines=[{key:"humidity",unit:"%",min:15,max:85,color:"#bb891c",fill:"url(#waveViolet)"},{key:"co2",unit:"ppm",min:350,max:1900,color:"#ce4d79",fill:"url(#waveCoral)"}];
    const shapes=lines.map(line=>{
      const values=zones.map(z=>read(z,line.key));
      const y=v=>baseY-(Math.max(line.min,Math.min(line.max,v))-line.min)/(line.max-line.min)*plotH;
      let segments=[],run=[];
      values.forEach((value,i)=>{if(value==null){if(run.length)segments.push(run);run=[];}else run.push([xAt(i),y(value)]);});if(run.length)segments.push(run);
      const paths=segments.map(points=>{
        const path=buildSplinePath(points),area=`${path} L ${points.at(-1)[0]} ${baseY} L ${points[0][0]} ${baseY} Z`;
        return points.length>1?`<path d="${area}" fill="${line.fill}"/><path d="${path}" fill="none" stroke="${line.color}" stroke-width="2.5" stroke-linecap="round"/>`:"";
      }).join("");
      const points=values.map((v,i)=>v==null?"":`<circle class="svg-clickable" data-open-zone="${esc(zones[i].zone_id)}" cx="${xAt(i)}" cy="${y(v)}" r="3" fill="#fff" stroke="${line.color}" stroke-width="1.8"><title>${esc(zones[i].name)}: ${v} ${line.unit}</title></circle>`).join("");
      return paths+points;
    }).join("");
    container.innerHTML=`<svg viewBox="0 0 ${W} ${H}" width="100%" height="100%" ${zones.length>8?'style="min-width:'+Math.ceil(zones.length*37)+'px"':""} aria-label="Relative CO2 and humidity readings by zone"><defs><linearGradient id="waveCoral" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#e77c9e" stop-opacity=".59"/><stop offset="1" stop-color="#f6dce7" stop-opacity=".05"/></linearGradient><linearGradient id="waveViolet" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#f5c64e" stop-opacity=".51"/><stop offset="1" stop-color="#fff3d0" stop-opacity=".04"/></linearGradient></defs>${[0,.25,.5,.75,1].map(f=>`<line x1="${padL}" x2="${W-padR}" y1="${padT+plotH*f}" y2="${padT+plotH*f}" stroke="#eee3e9" stroke-dasharray="3 4"/>`).join("")}${shapes}${zones.map((z,i)=>`<text x="${xAt(i)}" y="${H-7}" text-anchor="middle" fill="#816d78" font-family="sans-serif" font-size="10">${esc(z.zone_id)}</text>`).join("")}</svg>`;
  }

  function renderConePeaksChart() {
    const container = $("#cone-peaks-chart");
    if (!container || !state.zones.length) return;
    const zones = state.zones;
    const W = Math.max(520, zones.length * 55), H = 220, padL = 34, padR = 18, padT = 18, padB = 28;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const baseY = padT + plotH;
    const slotW = plotW / zones.length;

    const conesHtml = zones.map((z, i) => {
      const c = z.sensors.find(s => s.sensor_type === "co2");
      const n = z.sensors.find(s => s.sensor_type === "sound_level");
      const co2 = c?.availability_status === "available" && c.last_value != null ? Number(c.last_value) : null;
      const snd = n?.availability_status === "available" && n.last_value != null ? Number(n.last_value) : null;
      const co2Norm = co2 == null ? 0 : Math.max(0.08, Math.min(1, (co2 - 350) / (1800 - 350)));
      const sndNorm = snd == null ? 0 : Math.max(0.08, Math.min(1, (snd - 30) / (95 - 30)));

      const cx = padL + slotW * i + slotW / 2;
      const coneW = Math.min(26, slotW * 0.34);

      // Back cone: Sound dB (Violet-Plum 3D cone)
      const sx = cx + coneW * 0.42;
      const sh = sndNorm * (plotH - 12);
      const sy = baseY - 6 - sh;

      // Front cone: CO2 Load (Coral-Rose 3D cone)
      const fx = cx - coneW * 0.32;
      const fh = co2Norm * (plotH - 6);
      const fy = baseY - fh;

      return `
        <g class="svg-clickable" data-open-zone="${esc(z.zone_id)}">
          <title>${esc(z.zone_id)} (${esc(z.name)}): CO₂ ${co2} ppm · Sound ${snd} dB</title>
          ${snd != null ? `<ellipse cx="${sx.toFixed(1)}" cy="${(baseY - 6).toFixed(1)}" rx="${(coneW * 0.52).toFixed(1)}" ry="4" fill="#d5eadb" opacity="0.7"/>
          <polygon points="${sx.toFixed(1)},${sy.toFixed(1)} ${(sx - coneW * 0.52).toFixed(1)},${(baseY - 6).toFixed(1)} ${(sx + coneW * 0.52).toFixed(1)},${(baseY - 6).toFixed(1)}" fill="url(#coneViolet)"/>` : ""}
          ${co2 != null ? `<ellipse cx="${fx.toFixed(1)}" cy="${baseY.toFixed(1)}" rx="${(coneW * 0.58).toFixed(1)}" ry="4.5" fill="#efccd7" opacity="0.85"/>
          <polygon points="${fx.toFixed(1)},${fy.toFixed(1)} ${(fx - coneW * 0.58).toFixed(1)},${baseY.toFixed(1)} ${(fx + coneW * 0.58).toFixed(1)},${baseY.toFixed(1)}" fill="url(#coneCoral)"/>
          <polygon points="${fx.toFixed(1)},${fy.toFixed(1)} ${(fx).toFixed(1)},${baseY.toFixed(1)} ${(fx + coneW * 0.58).toFixed(1)},${baseY.toFixed(1)}" fill="rgba(120,40,68,0.12)"/>` : ""}
          ${co2 >= 1000 ? `<text x="${fx.toFixed(1)}" y="${(fy - 5).toFixed(1)}" text-anchor="middle" fill="#b72e40" font-family="IBM Plex Mono, monospace" font-size="8.5" font-weight="700">${co2.toFixed(0)}</text>` : ""}
          <text x="${cx.toFixed(1)}" y="${H - 7}" text-anchor="middle" fill="#604c58" font-family="IBM Plex Mono, monospace" font-size="9.5" font-weight="600">${esc(z.zone_id)}</text>
        </g>
      `;
    }).join("");

    container.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" width="100%" height="100%" ${zones.length>8?'style="min-width:'+Math.ceil(zones.length*40)+'px"':""} aria-label="Relative CO2 and sound peaks by zone">
        <defs>
          <linearGradient id="coneCoral" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stop-color="#ffbad1"/>
            <stop offset="55%" stop-color="#ce4d79"/>
            <stop offset="100%" stop-color="#a63760"/>
          </linearGradient>
          <linearGradient id="coneViolet" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stop-color="#ffe6a0"/>
            <stop offset="60%" stop-color="#bb891c"/>
            <stop offset="100%" stop-color="#a06d0b"/>
          </linearGradient>
        </defs>
        <!-- Subtle Isometric Floor Grid -->
        <polygon points="${padL},${baseY} ${W - padR},${baseY} ${W - padR + 10},${baseY - 12} ${padL + 10},${baseY - 12}" fill="#f9eaf0" opacity="0.6"/>
        ${[0.25, 0.5, 0.75, 1].map((f) => {
          const y = baseY - f * (plotH - 6);
          return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="#eee3e9" stroke-width="1"/>`;
        }).join("")}
        ${conesHtml}
      </svg>
    `;
  }

  function renderRangeBulletChart() {
    const container = $("#range-bullet-chart");
    if (!container || !state.zones.length) return;
    const zones = state.zones.slice().sort((a,b)=>(b.priority_score||0)-(a.priority_score||0));
    const W = 430, H = Math.max(192, zones.length * 28 + 34), padL = 46, padR = 52, padT = 10, padB = 24;
    const plotW = W - padL - padR;
    const rowH = (H - padT - padB) / Math.max(1, zones.length);
    const minT = 17, maxT = 32;
    const xT = (v) => padL + (Math.max(minT, Math.min(maxT, v)) - minT) / (maxT - minT) * plotW;

    const rowsHtml = zones.map((z, i) => {
      const s = z.sensors.find((x) => x.sensor_type === "temperature");
      const val = s && s.availability_status === "available" && s.last_value !== null ? Number(s.last_value) : null;
      const t = s?.threshold;
      const wLo = t?.warning_low ?? 20;
      const wHi = t?.warning_high ?? 26;
      const cy = padT + i * rowH + rowH / 2;
      const dotColor = val === null ? "#756c74" : s.last_severity === "critical" ? "#b72e40" : s.last_severity === "warning" ? "#9c580d" : "#177445";

      return `
        <g class="svg-clickable" data-open-zone="${esc(z.zone_id)}">
          <title>${esc(z.zone_id)} (${esc(z.name)}): ${val !== null ? `${val}°C` : "Unavailable"} (Safe ${wLo}–${wHi}°C)</title>
          <text x="6" y="${(cy + 3.5).toFixed(1)}" fill="#604c58" font-family="IBM Plex Mono, monospace" font-size="10" font-weight="600">${esc(z.zone_id)}</text>
          <!-- Full Scale Track -->
          <rect x="${padL}" y="${(cy - 5).toFixed(1)}" width="${plotW}" height="10" rx="5" fill="#f6eef1"/>
          <!-- Safe Comfort Band Capsule -->
          <rect x="${xT(wLo).toFixed(1)}" y="${(cy - 5).toFixed(1)}" width="${Math.max(8, xT(wHi) - xT(wLo)).toFixed(1)}" height="10" rx="5" fill="url(#bandPlum)"/>
          ${val !== null ? `
            <line x1="${xT(val).toFixed(1)}" y1="${(cy - 8).toFixed(1)}" x2="${xT(val).toFixed(1)}" y2="${(cy + 8).toFixed(1)}" stroke="${dotColor}" stroke-width="2" opacity="0.5"/>
            <circle cx="${xT(val).toFixed(1)}" cy="${cy.toFixed(1)}" r="5.5" fill="${dotColor}" stroke="#FFFFFF" stroke-width="1.8"/>
          ` : ""}
          <text x="${W - 6}" y="${(cy + 3.5).toFixed(1)}" text-anchor="end" fill="${dotColor}" font-family="IBM Plex Mono, monospace" font-size="9.5" font-weight="700">${val !== null ? `${val.toFixed(1)}°C` : "N/A"}</text>
        </g>
      `;
    }).join("");

    const ticks = [18, 20, 23, 26, 30];
    const ticksHtml = ticks.map((tk) => `
      <text x="${xT(tk).toFixed(1)}" y="${H - 6}" text-anchor="middle" fill="#816d78" font-family="IBM Plex Mono, monospace" font-size="8.5">${tk}°</text>
    `).join("");

    container.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" width="100%" height="100%" ${zones.length>6?'style="min-height:'+H+'px;max-height:none"':""} aria-label="Horizontal thermal comfort range bullet chart">
        <defs>
          <linearGradient id="bandPlum" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stop-color="#d5eadb"/>
            <stop offset="100%" stop-color="#b7ddc6"/>
          </linearGradient>
        </defs>
        ${rowsHtml}
        ${ticksHtml}
      </svg>
    `;
  }

  function renderTwinDonutChart(twin) {
    const container = $("#twin-donut-chart");
    if (!container || !twin || !twin.zones) return;

    let efficientMin = 0, wasteMin = 0, idleMin = 0;
    twin.zones.forEach((z) => {
      const rt = Number(z.energy?.runtime_minutes || 0);
      if (z.energy?.waste_flag) wasteMin += rt;
      else efficientMin += rt;
      idleMin += Math.max(0, 60 - rt);
    });
    const total = Math.max(1, efficientMin + wasteMin + idleMin);
    const effScore = Math.round(((efficientMin + idleMin * 0.9) / total) * 100);

    const r = 56, cx = 76, cy = 76, circ = 2 * Math.PI * r;
    const segs = [
      { label: "Efficient active", val: efficientMin, color: "#ce4d79" },
      { label: "Energy waste", val: wasteMin, color: "#d49a26" },
      { label: "Idle / standby", val: idleMin, color: "#efccd7" },
    ];
    let acc = 0;
    const arcsHtml = segs.map((seg) => {
      const frac = seg.val / total;
      const len = frac * circ;
      const dashOffset = -acc * circ;
      acc += frac;
      if (len < 1) return "";
      return `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${seg.color}" stroke-width="18" stroke-dasharray="${len.toFixed(1)} ${(circ - len).toFixed(1)}" stroke-dashoffset="${dashOffset.toFixed(1)}" transform="rotate(-90 ${cx} ${cy})"/>`;
    }).join("");

    const legendHtml = segs.map((seg) => `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:0.78rem;margin-bottom:8px;">
        <span style="display:inline-flex;align-items:center;gap:6px;"><span class="chart-dot" style="background:${seg.color};width:10px;height:10px;"></span>${esc(seg.label)}</span>
        <strong class="mono">${Math.round((seg.val / total) * 100)}%</strong>
      </div>
    `).join("");

    container.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:16px;width:100%;flex-wrap:wrap;">
        <svg width="152" height="152" viewBox="0 0 152 152" aria-label="Energy efficiency mix ${effScore}%">
          <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="#f6eef1" stroke-width="18"/>
          ${arcsHtml}
          <text x="${cx}" y="${cy + 2}" text-anchor="middle" fill="#47303d" font-family="Plus Jakarta Sans, sans-serif" font-size="24" font-weight="700">${effScore}%</text>
          <text x="${cx}" y="${cy + 17}" text-anchor="middle" fill="#816d78" font-family="Plus Jakarta Sans, sans-serif" font-size="9.5" font-weight="600">Efficiency</text>
        </svg>
        <div style="flex:1;min-width:130px;">${legendHtml}</div>
      </div>
    `;
  }

  function renderTwinComboChart(twin) {
    const container = $("#twin-combo-chart");
    if (!container || !twin || !twin.zones || !twin.zones.length) return;
    const zones = twin.zones;
    const W = Math.max(620,zones.length*57), H = 216, padL = 36, padR = 34, padT = 20, padB = 28;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const baseY = padT + plotH;
    const slotW = plotW / zones.length;

    const maxKw = Math.max(6, ...zones.map((z) => Math.max(Number(z.rated_power_kw || 3.5), Number(z.energy?.estimated_kwh || 0))));
    const yKw = (v) => baseY - (Math.max(0, v) / maxKw) * plotH;
    const yRt = (min) => baseY - (Math.max(0, Math.min(60, min)) / 60) * plotH;

    const barW = Math.min(18, slotW * 0.24);
    const linePts = [];

    const barsHtml = zones.map((z, i) => {
      const cx = padL + slotW * i + slotW / 2;
      const kwh = Number(z.energy?.estimated_kwh || 0);
      const rated = Number(z.rated_power_kw || 3.5);
      const rt = Number(z.energy?.runtime_minutes || 0);
      const hKwh = Math.max(4, baseY - yKw(kwh));
      const hRated = Math.max(4, baseY - yKw(rated));
      linePts.push([cx, yRt(rt), rt, z.zone_id]);

      return `
        <g class="svg-clickable" data-open-zone="${esc(z.zone_id)}">
          <title>${esc(z.zone_id)}: Est. ${kwh.toFixed(2)} kWh · Rated ${rated} kW · Runtime ${rt.toFixed(0)} min</title>
          <rect x="${(cx - barW - 2).toFixed(1)}" y="${(baseY - hKwh).toFixed(1)}" width="${barW.toFixed(1)}" height="${hKwh.toFixed(1)}" rx="5" fill="url(#energyRoseBar)"/>
          <rect x="${(cx + 2).toFixed(1)}" y="${(baseY - hRated).toFixed(1)}" width="${barW.toFixed(1)}" height="${hRated.toFixed(1)}" rx="5" fill="url(#energyBlushBar)"/>
          <text x="${cx.toFixed(1)}" y="${H - 8}" text-anchor="middle" fill="#604c58" font-family="IBM Plex Mono, monospace" font-size="9.5" font-weight="600">${esc(z.zone_id)}</text>
        </g>
      `;
    }).join("");

    const polyLine = linePts.map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
    const dotsHtml = linePts.map(([x, y, rt]) => `
      <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4.2" fill="#FFFFFF" stroke="#bb891c" stroke-width="2.4"/>
      <text x="${x.toFixed(1)}" y="${(y - 8).toFixed(1)}" text-anchor="middle" fill="#a06d0b" font-family="IBM Plex Mono, monospace" font-size="8.5" font-weight="600">${rt.toFixed(0)}m</text>
    `).join("");

    container.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" width="100%" height="100%" ${zones.length>10?'style="min-width:'+Math.ceil(zones.length*43)+'px"':""} aria-label="Zone energy kWh versus rated capacity bars with HVAC runtime trend line">
        <defs><linearGradient id="energyRoseBar" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#c34471"/><stop offset="1" stop-color="#f7c2d4"/></linearGradient><linearGradient id="energyBlushBar" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#e4adc2"/><stop offset="1" stop-color="#f9e4ed"/></linearGradient></defs>
        ${[0, 0.25, 0.5, 0.75, 1].map((f) => {
          const y = baseY - f * plotH;
          const label = (f * maxKw).toFixed(0);
          return `
            <line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="#eee3e9" stroke-width="1"/>
            <text x="${padL - 6}" y="${(y + 3).toFixed(1)}" text-anchor="end" fill="#816d78" font-family="IBM Plex Mono, monospace" font-size="8.5">${label}</text>
          `;
        }).join("")}
        ${barsHtml}
        <polyline points="${polyLine}" fill="none" stroke="#bb891c" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
        ${dotsHtml}
      </svg>
    `;
  }

  function renderRadarChart() {
    const container = $("#radar-chart");
    if (!container || !state.zones.length) return;
    const axes = [
      { key: "temperature", label: "Temp", angle: -Math.PI / 2 },
      { key: "co2", label: "CO₂", angle: 0 },
      { key: "humidity", label: "Hum", angle: Math.PI / 2 },
      { key: "sound_level", label: "Sound", angle: Math.PI },
    ];
    const cx = 100, cy = 84, maxR = 54;
    const avgRatio = (key) => {
      const meta = METRIC_META[key];
      const vals = state.zones.map(z => z.sensors.find(x => x.sensor_type === key && x.availability_status === "available")?.last_value).filter(v => v !== null && v !== undefined);
      if (!vals.length) return 0;
      const avg = vals.reduce((a, b) => a + Number(b), 0) / vals.length;
      return Math.max(0.2, Math.min(1, (avg - meta.min) / (meta.max - meta.min)));
    };

    const polyPts = axes.map((a) => {
      const r = avgRatio(a.key) * maxR;
      return `${(cx + Math.cos(a.angle) * r).toFixed(1)},${(cy + Math.sin(a.angle) * r).toFixed(1)}`;
    }).join(" ");

    const rings = [0.35, 0.7, 1].map((f) => {
      const r = maxR * f;
      const pts = axes.map((a) => `${(cx + Math.cos(a.angle) * r).toFixed(1)},${(cy + Math.sin(a.angle) * r).toFixed(1)}`).join(" ");
      return `<polygon points="${pts}" fill="none" stroke="#eee3e9" stroke-width="1"/>`;
    }).join("");

    container.innerHTML = `
      <svg viewBox="0 0 200 168" width="100%" height="165">
        ${rings}
        ${axes.map((a) => `<line x1="${cx}" y1="${cy}" x2="${cx + Math.cos(a.angle) * maxR}" y2="${cy + Math.sin(a.angle) * maxR}" stroke="#eee3e9"/>`).join("")}
        <polygon points="${polyPts}" fill="rgba(206, 77, 121, 0.16)" stroke="#ce4d79" stroke-width="2"/>
        ${axes.map((a) => `<text x="${cx + Math.cos(a.angle) * (maxR + 14)}" y="${cy + Math.sin(a.angle) * (maxR + 14) + 3}" text-anchor="middle" fill="#604c58" font-size="10" font-weight="600">${a.label}</text>`).join("")}
      </svg>
    `;
  }

  // ---------------- Console session & route navigation ----------------
  const VIEW_TITLES = {monitoring:"Overview", insights:"AI Insights", twin:"Digital Twin & Energy", alerts:"Alerts & Decisions", maintenance:"Maintenance", config:"Thresholds & Power", audit:"Audit & Simulator"};
  const routeFor = view => view === "monitoring" ? "/dashboard" : "/dashboard/" + view;
  const viewFromPath = () => location.pathname.split("/")[2] || "monitoring";

  async function checkSession() {
    const data = await api("/api/auth/me");
    if (data.authenticated && data.user) await enterApp(data.user);
    else location.replace("/login");
  }
  function showLogin() {
    if (state.pollHandle) clearInterval(state.pollHandle);
    location.replace("/login");
  }
  async function enterApp(user) {
    state.user = user;
    const shortName = user.full_name.split("(")[0].trim();
    $("#user-avatar").textContent = shortName.split(" ").slice(0, 2).map(w => w[0] || "").join("").toUpperCase() || "ZS";
    $("#user-fullname").textContent = shortName;
    $("#user-role-chip").textContent = user.role.replaceAll("_"," ");
    $$(".resident-only").forEach(el => el.classList.toggle("hidden", !isResident()));
    $("#twin-role-badge").classList.toggle("hidden", isResident());
    switchView(document.body.dataset.initialView || viewFromPath(), false);
    await refreshAll();
    if (state.pollHandle) clearInterval(state.pollHandle);
    state.pollHandle = setInterval(() => refreshAll(true), 4000);
  }
  function switchView(view, navigate = true) {
    if (!VIEW_TITLES[view] || (view === "config" && !isResident())) view = "monitoring";
    const changed = state.activeView !== view;
    state.activeView = view;
    $("#workspace-title").textContent = VIEW_TITLES[view];
    document.title = VIEW_TITLES[view] + " | ZoneSense";
    if (navigate && location.pathname !== routeFor(view)) history.pushState({view}, "", routeFor(view));
    if (changed) window.scrollTo({top:0, behavior:"instant"});
    $$(".nav-btn").forEach(b => {
      const active = b.dataset.view === view;
      b.classList.toggle("active", active);
      if (active) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
    });
    Object.keys(VIEW_TITLES).forEach(v => $("#view-"+v).classList.toggle("hidden",v !== view));
    renderCurrentView();
  }
  window.addEventListener("popstate", () => { if (state.user) switchView(viewFromPath(), false); });

  async function refreshAll(silent = false) {
    if (!state.user) return;
    try {
      const [zonesRes, twinRes, alertsRes, maintRes, auditRes] = await Promise.all([
        api("/api/zones"),
        api("/api/twin"),
        api("/api/alerts?limit=100"),
        api("/api/maintenance"),
        api("/api/audit"),
      ]);
      state.zones = zonesRes.zones || [];
      state.statusSummary = zonesRes.status_summary || state.statusSummary;
      state.energySummary = zonesRes.energy_summary || state.energySummary;
      state.twin = twinRes;
      state.alerts = alertsRes.alerts || [];
      state.maintenance = maintRes.records || [];
      state.audit = auditRes.events || [];

      const pending = state.alerts.filter((a) => a.proposal && a.proposal.status === "Proposed");
      $("#nav-zones-count").textContent = String(state.zones.length || "");
      $("#nav-waste-count").textContent = String(state.energySummary.waste_zones_count || "");
      $("#nav-pending-count").textContent = String(pending.length || "");
      $("#nav-maint-count").textContent = String(state.maintenance.length || "");
      $("#last-sync").textContent = fmtTime(new Date().toISOString());

      const cap = $("#zone-capacity-badge");
      if (cap) cap.textContent = `${state.zones.length} / ${zonesRes.max_zones}`;

      populateZoneSelectors();
      renderCurrentView();
    } catch (err) {
      if (!silent) showToast(err.message);
    }
  }

  function renderCurrentView() {
    if (state.activeView === "monitoring") renderMonitoring();
    if (state.activeView === "insights") refreshForecast();
    if (state.activeView === "twin") renderDigitalTwin();
    if (state.activeView === "alerts") renderAlerts();
    if (state.activeView === "maintenance") renderMaintenance();
    if (state.activeView === "config" && isResident()) renderConfig();
    if (state.activeView === "audit") renderAudit();
  }

  function drawForecastChart(history, points, unit) {
    const width = 640, height = 244, left = 70, right = 612, top = 15, bottom = 214;
    const first = Date.parse(history[0].time), last = Date.parse(points.at(-1).time);
    const values = [...history.map(point => point.value), ...points.flatMap(point => [point.lower, point.upper])];
    const min = Math.min(...values), max = Math.max(...values);
    const padding = Math.max(0.2, (max - min) * 0.08);
    const low = min - padding, high = max + padding;
    const x = time => left + (Date.parse(time) - first) / (last - first) * (right - left);
    const y = value => bottom - (value - low) / (high - low) * (bottom - top);
    const xy = (point, field = "value") => `${x(point.time).toFixed(1)},${y(point[field]).toFixed(1)}`;
    const area = [...points.map(point => xy(point, "upper")), ...points.slice().reverse().map(point => xy(point, "lower"))].join(" ");
    const grid = Array.from({length: 5}, (_, index) => {
      const value = low + (high - low) * index / 4;
      return `<line x1="${left}" x2="${right}" y1="${y(value)}" y2="${y(value)}" class="forecast-gridline"/><text x="${left - 8}" y="${y(value) + 4}" text-anchor="end">${value.toFixed(high - low < 5 ? 1 : 0)}</text>`;
    }).join("");
    const observation = history.at(-1);
    return `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Observed and forecast readings in ${esc(unit)} with a prediction band">
      ${grid}
      <polygon points="${area}" class="forecast-band"/>
      <polyline points="${history.map(point => xy(point)).join(" ")}" class="forecast-observed"/>
      <polyline points="${[observation, ...points].map(point => xy(point)).join(" ")}" class="forecast-predicted"/>
      ${points.map(point => `<circle cx="${x(point.time)}" cy="${y(point.value)}" r="3" class="forecast-dot"/>`).join("")}
      <text x="${left}" y="${height - 6}">Observed</text>
      <text x="${right}" y="${height - 6}" text-anchor="end">+5 min</text>
    </svg>`;
  }

  function showForecastStatus(message) {
    $("#forecast-status").textContent = message;
    $("#forecast-visual").classList.add("hidden");
    $("#forecast-action").classList.add("hidden");
    $("#forecast-preview").classList.add("hidden");
    $("#forecast-recommendation").textContent = "Waiting for a forecast.";
    state.forecastAction = null;
  }

  async function refreshForecast() {
    const zone = $("#forecast-zone").value;
    const measurement = $("#forecast-measurement").value;
    if (!zone) {
      showForecastStatus(state.zones.length ? "Select a zone." : "Waiting for monitored zones.");
      return;
    }
    const key = `${zone}/${measurement}`;
    if (state.forecastRequest?.key === key) return;
    if (state.forecastKey !== key) showForecastStatus("Loading sensor history…");
    const request = {key};
    state.forecastRequest = request;
    state.forecastKey = key;
    try {
      const data = await api(`/api/zones/${encodeURIComponent(zone)}/forecast/${encodeURIComponent(measurement)}`);
      if (state.forecastRequest !== request || state.activeView !== "insights") return;
      if (data.status !== "ready") {
        showForecastStatus(data.status === "unavailable" ? "Waiting for a recent sensor reading." :
          `Collecting sensor history (${data.sample_count} of ${data.minimum_samples} readings).`);
        return;
      }
      $("#forecast-status").textContent = `Fitted locally using ${data.sample_count} recent readings.`;
      $("#forecast-chart").innerHTML = drawForecastChart(data.history, data.points, data.unit);
      const unit = esc(data.unit);
      $("#forecast-points").innerHTML = data.points.map(point => `<tr><td>+${point.minute} min</td><td>${point.value} ${unit}</td><td>${point.lower} to ${point.upper} ${unit}</td><td>${badge(point.severity)}</td></tr>`).join("");
      $("#forecast-recommendation").textContent = data.recommendation;
      state.forecastAction = data.suggested_action;
      $("#forecast-action").textContent = formatAction(state.forecastAction);
      $("#forecast-action").classList.toggle("hidden", !state.forecastAction);
      $("#forecast-preview").classList.toggle("hidden", !state.forecastAction || !isResident());
      $("#forecast-visual").classList.remove("hidden");
    } catch (err) {
      if (state.forecastRequest === request && state.activeView === "insights") showForecastStatus(err.message);
    } finally {
      if (state.forecastRequest === request) state.forecastRequest = null;
    }
  }

  async function submitDecision(proposalId, choice, btn) {
    if (btn) btn.disabled = true;
    try {
      const res = await api(`/api/proposals/${encodeURIComponent(proposalId)}/decision`, {
        method: "POST", body: JSON.stringify({ decision: choice }),
      });
      showToast(`${res.final_status}: ${res.execution_message}`);
      await refreshAll();
    } catch (err) {
      showToast(err.message);
      if (btn) btn.disabled = false;
    }
  }

  function openInWhatIfSandbox(zoneId, actionName = "") {
    if (!isResident()) {
      showToast("What-If simulation is restricted to Building Residents.");
      return;
    }
    state.sandboxMode = true;
    state.sandboxTargetZone = zoneId;
    state.sandboxProjection = null;
    state.twinTab = "map";
    state.twinZone = zoneId;
    state.twinFloor = state.zones.find(z => z.zone_id === zoneId)?.floor || null;
    switchView("twin");
    const zSel = $("#whatif-zone");
    const aSel = $("#whatif-action");
    if (zSel && zoneId) zSel.value = zoneId;
    if (aSel && actionName) aSel.value = actionName;
    renderDigitalTwin();
    if (zoneId && actionName) {
      $("#whatif-form").requestSubmit();
    }
  }

  function metricCard(label, value, sub = "", tone = "") {
    return `<div class="kpi-card"><div class="kpi-label">${esc(label)}</div><div class="kpi-value" ${tone ? 'style="color:var(--zs-'+tone+')"' : ''}>${value}</div>${sub ? '<div class="kpi-sub">'+esc(sub)+'</div>' : ''}</div>`;
  }
  const metricName = key => ({temperature:"Temperature",co2:"CO₂",humidity:"Humidity",sound_level:"Sound level"})[key] || key;
  const readingText = (value, unit) => value === null || value === undefined ? "Unavailable" : `${esc(value)} <small>${esc(unit)}</small>`;

  // ---------------- Overview ----------------
  function renderMonitoring() {
    const s = state.statusSummary;
    const e = state.energySummary;
    const pending = state.alerts.filter(a => a.proposal?.status === "Proposed").sort((a,b)=>(b.priority_score||0)-(a.priority_score||0));
    $("#kpi-strip").innerHTML = [
      metricCard("Monitored zones",state.zones.length,"of 20 zones"),
      metricCard("Normal zones",s.normal || 0,"","normal"),
      metricCard("Warning / critical",(s.warning||0)+(s.critical||0),`${s.critical||0} critical`,(s.critical||0)?"critical":"warning"),
      metricCard("Estimated HVAC energy",Number(e.total_estimated_kwh||0).toFixed(1)+" <small>kWh</small>","","energy"),
      metricCard("Energy waste",e.waste_zones_count||0,"flagged zones","waste"),
      metricCard("Pending approvals",pending.length,"","coral")
    ].join("");
    renderComfortGauge();
    renderDensityMap();
    renderMainSplineChart();
    renderRadarChart();
    renderConePeaksChart();
    renderRangeBulletChart();
    $("#queue-count-label").textContent = String(pending.length);
    $("#dispatch-rail").innerHTML = pending.length ? pending.map(a => `<div class="rail-item"><div class="detail-line" style="border:0;padding:0"><strong>${esc(a.zone_id)} · ${esc(metricName(a.abnormal_measurement))}</strong>${badge(a.severity)}</div><p style="font-size:12px;margin:5px 0;color:var(--zs-ink-muted)">${esc(formatAction(a.proposal.proposed_action))}</p><button class="text-btn" type="button" data-alert-jump="${esc(a.alert_id)}">Review proposal &#8594;</button></div>`).join("") : '<div class="empty-state">No pending approvals.</div>';
    $("#recent-activity-list").innerHTML = state.audit.slice(0,4).map(e=>`<div style="display:flex;justify-content:space-between;gap:8px"><span>${esc(e.zone_id||"System")} · ${esc(e.action_or_decision)}</span><time class="muted">${fmtTime(e.timestamp)}</time></div>`).join("") || '<div class="empty-state">No recent activity.</div>';
    const q=state.searchQuery.trim().toLowerCase();
    const filtered=state.zones.filter(z=>(state.statusFilter==="all"||z.status===state.statusFilter)&&(!q||[z.zone_id,z.name,z.floor].some(x=>String(x||"").toLowerCase().includes(q)))).sort((a,b)=>(b.priority_score||0)-(a.priority_score||0)||a.zone_id.localeCompare(b.zone_id));
    $("#zone-grid").innerHTML=filtered.map(z=>{
      const energy=z.energy||{};
      const readings=z.sensors.map(sen=>{
        const available=sen.availability_status==="available";
        const sev=available ? sen.last_severity||"normal" : "unavailable";
        return `<div><div class="metric-chip-top">${esc(metricName(sen.sensor_type))}</div><div class="metric-chip-val sev-${esc(sev)}">${available&&sen.last_value!==null ? readingText(sen.last_value,sen.unit) : "Unavailable"}</div></div>`;
      }).join("");
      return `<article class="zone-card st-${esc(z.status)}" data-open-zone="${esc(z.zone_id)}" tabindex="0" role="button" aria-label="View ${esc(z.name)}"><div class="zone-card-head"><div><strong>${esc(z.name)}</strong><div class="muted" style="font-size:11px">${esc(z.zone_id)} · ${esc(z.floor)}</div></div>${badge(z.status)}</div><div class="zone-metrics">${readings}</div><div class="zone-energy-footer"><span>${esc(formatAction(z.hvac_state||"idle"))}</span><strong>${Number(energy.estimated_kwh||0).toFixed(2)} kWh</strong>${energy.waste_flag ? '<span class="pill-waste">Waste flagged</span>' : ''}</div></article>`;
    }).join("") || '<div class="empty-state">No matching zones.</div>';
  }

  // ---------------- Digital Twin & Energy ----------------
  function selectTwinZone(id) {
    const zone=state.twin?.zones?.find(z=>z.zone_id===id);
    if(!zone) return;
    state.twinZone=id;
    state.twinFloor=zone.floor;
    if(state.sandboxMode){
      if(state.sandboxTargetZone!==id){state.sandboxProjection=null; renderWhatIfResult(null);}
      state.sandboxTargetZone=id;
      $("#whatif-zone").value=id;
    }
    state.twinTab="map";
    renderDigitalTwin();
  }

  function renderDigitalTwin() {
    const twin=state.twin;
    if(!twin) return;
    const zones=twin.zones||[], e=twin.energy_summary||{};
    const floors=[...new Set(zones.map(z=>z.floor||"Floor 1"))].sort((a,b)=>{
      const i=FLOOR_ORDER.indexOf(a),j=FLOOR_ORDER.indexOf(b);
      return (i<0?99:i)-(j<0?99:j)||a.localeCompare(b);
    });
    const chosen=zones.find(z=>z.zone_id===(state.sandboxMode?state.sandboxTargetZone:state.twinZone));
    if(chosen) state.twinFloor=chosen.floor||"Floor 1";
    if(!floors.includes(state.twinFloor)) state.twinFloor=floors[0]||null;
    const rooms=zones.filter(z=>(z.floor||"Floor 1")===state.twinFloor);
    if(!rooms.some(z=>z.zone_id===state.twinZone)) state.twinZone=rooms[0]?.zone_id||null;
    if(state.sandboxMode){
      state.twinTab="map";
      if(!zones.some(z=>z.zone_id===state.sandboxTargetZone)) state.sandboxTargetZone=state.twinZone;
      state.twinZone=state.sandboxTargetZone;
      $("#whatif-zone").value=state.sandboxTargetZone||"";
    }
    $("#twin-map-page").classList.toggle("hidden",state.twinTab!=="map");
    $("#twin-energy-page").classList.toggle("hidden",state.twinTab!=="energy");
    $$("[data-twin-tab]").forEach(b=>{
      b.classList.toggle("active",b.dataset.twinTab===state.twinTab);
      b.disabled=state.sandboxMode&&b.dataset.twinTab==="energy";
    });
    $("#twin-sandbox-banner").classList.toggle("hidden",!state.sandboxMode);
    $("#whatif-panel").classList.toggle("hidden",!state.sandboxMode||!isResident());
    $("#twin-blueprint").classList.toggle("sandbox-active",state.sandboxMode);
    const toggle=$("#toggle-sandbox-btn");
    toggle.textContent=state.sandboxMode?"Exit simulation":"What-if simulation";
    toggle.className="btn btn-sm resident-only "+(state.sandboxMode?"btn-sandbox":"btn-sandbox-soft");
    toggle.classList.toggle("hidden",!isResident());
    $("#twin-energy-kpis").innerHTML=[
      metricCard("Estimated energy",Number(e.total_estimated_kwh||0).toFixed(2)+" <small>kWh</small>","Latest hourly estimate","energy"),
      metricCard("HVAC runtime",Number(e.total_runtime_minutes||0).toFixed(0)+" <small>min</small>","Combined across zones"),
      metricCard("Active HVAC zones",e.active_hvac_zones||0,"of "+zones.length+" zones"),
      metricCard("Energy waste",e.waste_zones_count||0,"Flagged zones","waste")
    ].join("");
    $("#twin-floor-tabs").innerHTML=floors.map(f=>`<button type="button" class="floor-tab ${f===state.twinFloor?"active":""}" data-floor="${esc(f)}" aria-pressed="${f===state.twinFloor}">${esc(f)}</button>`).join("");
    const projection=z=>state.sandboxMode&&state.sandboxProjection?.zone_id===z.zone_id ? state.sandboxProjection.projected : null;
    const getReading=(z,k)=>{const pr=projection(z);return pr ? pr.readings[k] : (z.sensors[k]?.availability_status==="available"?z.sensors[k].value:null);};
    const roomMarkup=z=>{
      const pr=projection(z),status=pr?.status||z.status;
      const temp=getReading(z,"temperature");
      const active=z.zone_id===state.twinZone;
      return `<button type="button" class="plan-room st-${esc(status)} ${active?"selected":""}" data-twin-room="${esc(z.zone_id)}" aria-pressed="${active}"><span class="room-header"><span>${esc(z.zone_id)}</span><span>${esc(formatAction(status))}</span></span><span class="room-name">${esc(z.name)}</span><strong class="room-reading">${readingText(temp,"°C")}</strong><span class="room-sub">${Number(pr?.estimated_kwh??z.energy?.estimated_kwh??0).toFixed(2)} kWh ${pr?"projected":"est."}</span></button>`;
    };
    const split=Math.ceil(rooms.length/2);
    $("#twin-blueprint").innerHTML=rooms.length?`<div class="floor-plan ${rooms.length===1?"single-room":""}">${rooms.slice(0,split).map(roomMarkup).join("")}<div class="plan-corridor">${esc(state.twinFloor)} · Corridor</div>${rooms.slice(split).map(roomMarkup).join("")}</div>`:'<div class="floor-empty">No zones on this floor.</div>';
    const selected=zones.find(z=>z.zone_id===state.twinZone);
    if(selected){
      const pr=projection(selected),eng=selected.energy||{},status=pr?.status||selected.status;
      $("#twin-zone-detail").innerHTML=`<div class="zone-detail-head"><div><h3>${esc(selected.name)}</h3><small>${esc(selected.zone_id)} · ${esc(selected.floor)}</small></div>${badge(status)}</div><div class="zone-detail-grid">${["temperature","co2","humidity","sound_level"].map(k=>`<div><span>${esc(metricName(k))}</span><strong>${readingText(getReading(selected,k),selected.sensors[k]?.unit||METRIC_META[k]?.unit||"")}</strong></div>`).join("")}</div><div class="detail-line"><span>HVAC state</span><strong>${esc(formatAction(pr?.hvac_state||selected.hvac_state||"idle"))}</strong></div><div class="detail-line"><span>Rated power</span><strong>${esc(selected.rated_power_kw)} kW</strong></div><div class="detail-line"><span>${pr?"Projected":"Estimated"} energy</span><strong>${Number(pr?.estimated_kwh??eng.estimated_kwh??0).toFixed(2)} kWh</strong></div><div class="detail-line"><span>Runtime</span><strong>${Number(eng.runtime_minutes||0).toFixed(0)} min</strong></div>${eng.waste_flag&&!pr?`<p class="pill-waste">${esc(eng.waste_reason||"Energy waste flagged")}</p>`:""}<div class="zone-detail-actions"><button type="button" class="btn btn-soft btn-sm" data-open-zone="${esc(selected.zone_id)}">Zone history</button></div>`;
    } else $("#twin-zone-detail").innerHTML='<div class="empty-state">Select a zone.</div>';
    $("#twin-priority-list").innerHTML=(twin.priority_queue||[]).map(item=>`<button type="button" class="priority-row" data-select-twin="${esc(item.zone_id)}"><span class="rank">${esc(item.rank)}</span><span class="priority-name">${esc(item.name)}<small>${esc(item.zone_id)} · Priority ${esc(item.priority_score)}/100</small></span>${badge(item.status)}</button>`).join("")||'<div class="empty-state">No zones need attention.</div>';
    renderTwinDonutChart(twin);
    renderTwinComboChart(twin);
    const sorted=[...zones].sort((a,b)=>Number(b.energy?.estimated_kwh||0)-Number(a.energy?.estimated_kwh||0));
    const peak=Math.max(.01,...sorted.map(z=>Number(z.energy?.estimated_kwh||0)));
    $("#twin-energy-bars").innerHTML=sorted.map(z=>{
      const value=Number(z.energy?.estimated_kwh||0),pct=Math.min(100,Math.max(0,value/peak*100));
      return `<div class="energy-bar-row" title="${esc(z.name)}"><span class="energy-zone-name">${esc(z.name)}<small>${esc(z.zone_id)}</small></span><div class="energy-bar-track"><div class="energy-bar-fill ${z.energy?.waste_flag?"waste":""}" style="width:${pct}%"></div></div><strong class="energy-bar-value">${value.toFixed(2)}</strong></div>`;
    }).join("")||'<div class="empty-state">No energy data.</div>';
    $("#twin-waste-list").innerHTML=sorted.filter(z=>z.energy?.waste_flag).map(z=>`<div class="waste-item"><div><strong>${esc(z.name)}</strong><span class="pill-waste">${Number(z.energy.estimated_kwh||0).toFixed(2)} kWh</span></div><p>${esc(z.energy.waste_reason||"Energy waste flagged")}</p><button class="text-btn" data-select-twin="${esc(z.zone_id)}">View zone &#8594;</button></div>`).join("")||'<div class="empty-state">No energy waste flagged.</div>';
  }

  function renderWhatIfResult(res) {
    const box = $("#whatif-result");
    if (!res) {
      box.classList.add("hidden");
      return;
    }
    const delta = Number(res.projected.kwh_delta || 0);
    const deltaSign = delta >= 0 ? "+" : "";
    const sensorRows = Object.entries(res.projected.sensors || {}).map(([k, info]) => {
      const label = (METRIC_META[k] || {}).label || k;
      return `
        <div class="sim-compare-row">
          <span>${esc(label)}</span>
          <span class="mono">${info.baseline_value ?? "N/A"} → <strong>${info.projected_value ?? "N/A"} ${esc(info.unit)}</strong> (${esc(info.projected_severity)})</span>
        </div>
      `;
    }).join("");

    box.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:8px;">
        <strong style="color:var(--zs-sandbox);font-size:0.84rem;">Simulation: ${esc(res.zone_id)}</strong>
        <span class="pill-sandbox">${esc(res.live_hvac_commands_sent)} live commands</span>
      </div>
      <div class="sim-compare-row">
        <span>Zone status</span>
        <span>${badge(res.baseline.status)} → ${badge(res.projected.status)}</span>
      </div>
      <div class="sim-compare-row">
        <span>Est. hourly energy</span>
        <span class="mono">${Number(res.baseline.estimated_kwh).toFixed(2)} → <strong>${Number(res.projected.estimated_kwh).toFixed(2)} kWh</strong> (${deltaSign}${delta.toFixed(2)} kWh)</span>
      </div>
      ${sensorRows}
      <div class="muted" style="font-size:0.72rem;margin-top:8px;">Sandbox ID ${esc(res.simulation_id)} · ${esc(res.live_sensor_rows_written)} rows written to live sensor history.</div>
    `;
    box.classList.remove("hidden");
  }

  // ---------------- Drawer, Alerts, Maintenance, Config, Audit ----------------
  async function openZoneDrawer(zoneId) {
    try {
      const [zoneRes, histRes] = await Promise.all([api(`/api/zones/${encodeURIComponent(zoneId)}`), api(`/api/zones/${encodeURIComponent(zoneId)}/history`)]);
      const z = zoneRes.zone;
      const eng = z.energy || { estimated_kwh: 0, runtime_minutes: 0, waste_flag: false, waste_reason: "" };
      $("#drawer-zone-title").textContent = `${z.zone_id} — ${z.name}`;
      $("#drawer-zone-sub").innerHTML = `<span class="muted">${esc(z.floor)}</span> ${badge(z.status)} <span class="pill-hvac">${esc(z.hvac_state || "idle")}</span> <span class="pill-energy">${esc(z.rated_power_kw)} kW rated</span> ${eng.waste_flag ? `<span class="pill-waste">Energy waste</span>` : ""}`;

      const sensorsRows = z.sensors.map((s) => `<tr><td><strong>${esc(s.sensor_type)}</strong></td><td>${s.availability_status === "available" ? badge("normal") : `${badge("unavailable")} (${s.missed_intervals} missed)`}</td><td class="mono">${s.last_value !== null ? `${s.last_value} ${esc(s.unit)}` : "—"}</td><td>${s.last_severity ? badge(s.last_severity) : "—"}</td><td class="mono muted">${fmtTime(s.last_reading_at)}</td></tr>`).join("");

      const energyRows = (histRes.energy_metrics || []).slice(0, 10).map((m) => `<tr><td class="mono muted">${fmtDateTime(m.recorded_at)}</td><td class="mono">${Number(m.runtime_minutes).toFixed(0)} min</td><td class="mono"><strong>${Number(m.estimated_kwh).toFixed(2)} kWh</strong></td><td class="mono">${m.cycle_count}</td><td>${m.waste_flag ? `<span class="pill-waste">${esc(m.waste_reason || "Waste flagged")}</span>` : `<span class="status-label status-normal">Efficient</span>`}</td></tr>`).join("") || `<tr><td colspan="5" class="muted">No energy summaries recorded yet.</td></tr>`;

      const alertsRows = (histRes.alerts || []).slice(0, 15).map((a) => `<tr><td class="mono muted">${fmtDateTime(a.timestamp)}</td><td>${esc(a.abnormal_measurement)}</td><td class="mono">${esc(a.current_reading)}</td><td>${badge(a.severity)}</td><td class="mono">${a.suppressed_repeats.length}</td><td>${a.proposal ? `${esc(formatAction(a.proposal.proposed_action))} (${esc(a.proposal.status)})` : "None"}</td></tr>`).join("") || `<tr><td colspan="6" class="muted">No alerts recorded.</td></tr>`;

      $("#drawer-body").innerHTML = `
        <h3 style="margin:0 0 10px 0;font-size:0.95rem;">Sensor readings</h3>
        <div class="table-wrap" style="margin-bottom:22px;"><table><thead><tr><th>Sensor</th><th>Availability</th><th>Reading</th><th>Severity</th><th>Last update</th></tr></thead><tbody>${sensorsRows}</tbody></table></div>
        <h3 style="margin:0 0 10px 0;font-size:0.95rem;">Hourly Energy Efficiency Summaries (Est. — FR24)</h3>
        <div class="table-wrap" style="margin-bottom:22px;"><table><thead><tr><th>Recorded</th><th>Runtime</th><th>Est. Energy</th><th>Cycles</th><th>Efficiency</th></tr></thead><tbody>${energyRows}</tbody></table></div>
        <h3 style="margin:0 0 10px 0;font-size:0.95rem;">Zone Alert &amp; Decision History (12-Month — UC-5)</h3>
        <div class="table-wrap"><table><thead><tr><th>Time</th><th>Metric</th><th>Value</th><th>Severity</th><th>Suppressed</th><th>HVAC</th></tr></thead><tbody>${alertsRows}</tbody></table></div>
      `;
      $("#zone-drawer-backdrop").classList.remove("hidden");
    } catch (err) { showToast(err.message); }
  }

  function renderLifecycle(status) {
    if (status === "Rejected") return `<div class="lifecycle-track"><span class="lc-step done">Proposed</span><span class="lc-step rejected">Rejected (0 commands)</span></div>`;
    const steps = ["Proposed", "Approved", "Sent", status === "Failed" ? "Failed" : "Executed"];
    const idx = steps.indexOf(status);
    return `<div class="lifecycle-track">${steps.map((st, i) => `<span class="lc-step ${st === "Failed" && status === "Failed" ? "rejected" : i < idx ? "done" : i === idx ? (status === "Executed" ? "done" : "current") : ""}">${esc(st)}</span>`).join("")}</div>`;
  }

  function renderAlerts() {
    const pending=state.alerts.filter(a=>a.proposal?.status==="Proposed").length;
    const critical=state.alerts.filter(a=>a.severity==="critical").length;
    $("#alert-summary").innerHTML=[metricCard("All alerts",state.alerts.length),metricCard("Pending approvals",pending,"","coral"),metricCard("Critical alerts",critical,"","critical")].join("");
    const sorted=[...state.alerts].filter(a=>state.alertFilter==="all"||(state.alertFilter==="pending"?a.proposal?.status==="Proposed":a.proposal&&a.proposal.status!=="Proposed")).sort((a,b)=>{
      if(state.alertSort==="priority"){
        const pa=(a.proposal?.status==="Proposed"?1000:0)+(a.priority_score||0);
        const pb=(b.proposal?.status==="Proposed"?1000:0)+(b.priority_score||0);
        return pb-pa||new Date(b.timestamp)-new Date(a.timestamp);
      }
      return new Date(b.timestamp)-new Date(a.timestamp);
    });
    if(!sorted.some(a=>a.alert_id===state.selectedAlertId)) state.selectedAlertId=sorted[0]?.alert_id||null;
    $$("[data-alert-filter]").forEach(btn=>btn.classList.toggle("active",btn.dataset.alertFilter===state.alertFilter));
    $("#alerts-list").innerHTML=sorted.map(a=>{
      const active=a.alert_id===state.selectedAlertId;
      return `<button type="button" class="alert-row ${active?"active":""}" data-alert-id="${esc(a.alert_id)}" aria-pressed="${active}"><span class="alert-mark ${esc(a.severity)}"></span><span class="alert-row-body"><span class="alert-row-title">${esc(a.zone_name||a.zone_id)}</span><span class="alert-row-sub">${esc(metricName(a.abnormal_measurement))}: ${esc(a.current_reading)} ${esc(a.unit)}</span><span class="alert-row-sub"><span>${esc(a.zone_id)}</span><span class="alert-row-status">${esc(a.proposal?.status==="Proposed"?"Awaiting decision":a.proposal?.status||"No HVAC proposal")}</span></span></span><span class="alert-row-aside">${badge(a.severity)}<time>${fmtDateTime(a.timestamp)}</time></span></button>`;
    }).join("")||'<div class="empty-state">No alerts in this view.</div>';
    const a=sorted.find(x=>x.alert_id===state.selectedAlertId);
    if(!a){$("#alert-detail").innerHTML='<div class="empty-state"><strong>No alert selected</strong>Select an alert to review its details.</div>';return;}
    const p=a.proposal,canDecide=isResident()&&p?.status==="Proposed";
    let proposal="";
    if(p){
      const impact=Number(p.est_kwh_impact||0);
      proposal=`<div class="decision-area"><div class="decision-heading"><h4>${esc(formatAction(p.proposed_action))}</h4><span class="decision-status">${esc(p.status==="Proposed"?"Awaiting approval":p.status)}</span></div>${p.description?`<p>${esc(p.description)}</p>`:""}<div class="decision-data"><div><span>Reason</span><p>${esc(p.rationale||"Configured threshold exceeded.")}</p></div><div><span>Expected recovery</span><p>${esc(p.expected_recovery||"Not specified")}</p></div><div><span>Estimated energy impact</span><strong>${impact>=0?"+":""}${impact.toFixed(2)} kWh</strong></div>${p.control_action?`<div><span>Execution</span><p>${esc(p.control_action.execution_message||p.control_action.execution_status||"")}</p></div>`:""}</div>${renderLifecycle(p.status)}${canDecide?`<div class="decision-actions"><button class="btn btn-approve" data-decide="${esc(p.proposal_id)}" data-choice="approved">Approve &amp; execute</button><button class="btn btn-reject" data-decide="${esc(p.proposal_id)}" data-choice="rejected">Reject</button><button class="btn btn-sandbox-soft" data-preview-zone="${esc(a.zone_id)}" data-preview-action="${esc(p.proposed_action)}">Simulate</button></div>`:""}</div>`;
    } else {
      proposal=`<div class="decision-area"><h4 style="margin:0 0 8px">No HVAC action proposed</h4><p>${a.abnormal_measurement==="sound_level"?"Sound-level alerts require investigation only. No audio is recorded.":"This alert has no associated control proposal."}</p></div>`;
    }
    $("#alert-detail").innerHTML=`<div class="detail-heading"><div><h3>${esc(a.zone_name||a.zone_id)}</h3><p>${esc(a.zone_id)} · ${fmtDateTime(a.timestamp)}</p></div>${badge(a.severity)}</div><div class="detail-metrics"><div><span>${esc(metricName(a.abnormal_measurement))}</span><strong>${readingText(a.current_reading,a.unit)}</strong></div><div><span>Priority</span><strong>${esc(a.priority_score??0)}<small>/100</small></strong></div><div><span>Repeat alerts</span><strong>${a.suppressed_repeats_count??a.suppressed_repeats?.length??0}</strong></div></div>${proposal}<div style="margin-top:18px"><button type="button" class="text-btn" data-open-zone="${esc(a.zone_id)}">View zone history &#8594;</button></div>`;
  }
  function renderMaintenance() {
    const ordered=[...state.alerts].sort((a,b)=>new Date(b.timestamp)-new Date(a.timestamp));
    if(!ordered.some(a=>a.alert_id===state.selectedIncidentId)) state.selectedIncidentId=ordered[0]?.alert_id||null;
    $("#incident-list").innerHTML=ordered.map(a=>`<button class="incident-row ${a.alert_id===state.selectedIncidentId?"active":""}" type="button" data-inc-id="${esc(a.alert_id)}"><div class="incident-row-top"><strong>${esc(a.zone_name||a.zone_id)}</strong>${badge(a.severity)}</div><small>${esc(a.zone_id)} · ${esc(metricName(a.abnormal_measurement))}: ${esc(a.current_reading)} ${esc(a.unit)}</small><small>${fmtDateTime(a.timestamp)}</small></button>`).join("")||'<div class="empty-state">No incidents recorded.</div>';
    if(state.selectedIncidentId&&state.loadedIncidentId!==state.selectedIncidentId){
      state.loadedIncidentId=state.selectedIncidentId;
      loadIncidentDetail(state.selectedIncidentId);
    } else if(!state.selectedIncidentId){
      $("#incident-detail").innerHTML='<div class="empty-state">Select an incident.</div>';
      state.loadedIncidentId=null;
    }
    $("#maintenance-table-body").innerHTML=state.maintenance.map(m=>`<tr><td class="mono">${esc(m.record_id)}</td><td><strong>${esc(m.zone_id)}</strong></td><td class="mono muted">${esc(m.alert_id)}</td><td>${esc(m.technician_id)}</td><td>${esc(m.work_performed)}</td><td>${esc(formatAction(m.status))}</td><td>${m.resolved?"Yes":"No"}</td><td class="muted">${fmtDateTime(m.timestamp)}</td></tr>`).join("")||'<tr><td colspan="8" class="muted">No maintenance records yet.</td></tr>';
  }
  async function loadIncidentDetail(alertId) {
    const request=++state.incidentRequest;
    $("#incident-detail").innerHTML='<div class="empty-state">Loading incident…</div>';
    try {
      const d=await api(`/api/incidents/${encodeURIComponent(alertId)}`);
      if(request!==state.incidentRequest||state.selectedIncidentId!==alertId) return;
      const eng=d.energy;
      const energyBox=eng?`<div class="detail-line"><span>HVAC state</span><strong>${esc(formatAction(d.hvac_state||"idle"))}</strong></div><div class="detail-line"><span>Rated power</span><strong>${esc(d.rated_power_kw)} kW</strong></div><div class="detail-line"><span>Estimated use</span><strong>${Number(eng.estimated_kwh||0).toFixed(2)} kWh</strong></div><div class="detail-line"><span>Runtime</span><strong>${Number(eng.runtime_minutes||0).toFixed(0)} min</strong></div>${eng.waste_flag?`<p class="pill-waste">${esc(eng.waste_reason||"Energy waste flagged")}</p>`:""}`:"";
      const formHtml=isTechnician()?`<form id="maintenance-form" class="incident-form"><h3>Record maintenance</h3><div class="form-group"><label for="mnt-work">Work performed</label><textarea id="mnt-work" class="form-control" rows="4" required></textarea></div><div class="form-pair"><div class="form-group"><label for="mnt-status">Status</label><select id="mnt-status" class="form-control"><option value="in_progress">In progress</option><option value="completed" selected>Completed</option><option value="escalated">Escalated</option></select></div><div class="form-group" style="justify-content:center"><label><input id="mnt-resolved" type="checkbox" checked> Resolved</label></div></div><button type="submit" class="btn btn-coral">Save record</button></form>`:"";
      $("#incident-detail").innerHTML=`<div class="detail-heading"><div><h3>${esc(d.zone_name||d.zone_id)}</h3><p>${esc(d.zone_id)} · ${esc(metricName(d.abnormal_measurement))}</p></div>${badge(d.severity||d.zone_status)}</div><div class="detail-metrics"><div><span>Reading</span><strong>${esc(d.current_reading)}</strong></div><div><span>Priority</span><strong>${esc(d.priority_score??0)}<small>/100</small></strong></div><div><span>Zone status</span><strong style="font-size:14px">${esc(formatAction(d.zone_status))}</strong></div></div>${d.control_proposal?`<div class="detail-line"><span>HVAC proposal</span><strong>${esc(formatAction(d.control_proposal.proposed_action))} · ${esc(d.control_proposal.status)}</strong></div>`:""}${energyBox}${formHtml}`;
      const form=$("#maintenance-form");
      if(form) form.addEventListener("submit",async e=>{
        e.preventDefault();
        const submit=form.querySelector('button[type="submit"]');submit.disabled=true;
        try{
          await api(`/api/incidents/${encodeURIComponent(alertId)}/maintenance`,{method:"POST",body:JSON.stringify({work_performed:$("#mnt-work").value,status:$("#mnt-status").value,resolved:$("#mnt-resolved").checked})});
          showToast("Maintenance record saved.");
          state.loadedIncidentId=null;
          await refreshAll();
        }catch(err){showToast(err.message);}finally{submit.disabled=false;}
      });
    }catch(err){
      if(request===state.incidentRequest) $("#incident-detail").innerHTML='<div class="empty-state">Could not load incident details.</div>';
      state.loadedIncidentId=null;
      showToast(err.message);
    }
  }

  function populateZoneSelectors() {
    const options=state.zones.map(z=>`<option value="${esc(z.zone_id)}">${esc(z.zone_id)} · ${esc(z.name)}</option>`).join("");
    ["#config-zone-select","#sim-zone","#whatif-zone","#forecast-zone"].forEach(id=>{
      const sel=$(id);if(!sel)return;
      if(sel.dataset.optionsHtml===options)return;
      const current=sel.value;
      sel.innerHTML=options;
      sel.dataset.optionsHtml=options;
      if(current&&state.zones.some(z=>z.zone_id===current))sel.value=current;
    });
    if(state.sandboxTargetZone&&state.zones.some(z=>z.zone_id===state.sandboxTargetZone))$("#whatif-zone").value=state.sandboxTargetZone;
  }

  function selectConfigZone(zoneId){
    if(state.configRenderedZone===zoneId&&$("#config-zone-select").value===zoneId)return;
    $("#config-zone-select").value=zoneId;
    state.powerDirty=false;
    state.configRenderedZone=null;
    renderConfig();
  }

  function renderConfig() {
    const zid=$("#config-zone-select").value;
    const zone=state.zones.find(z=>z.zone_id===zid);
    const listHtml=state.zones.map(z=>`<button type="button" class="zone-setting-row ${z.zone_id===zid?"active":""}" data-config-zone="${esc(z.zone_id)}" aria-pressed="${z.zone_id===zid}"><strong>${esc(z.name)}</strong><small>${esc(z.zone_id)} · ${esc(z.floor)}</small></button>`).join("");
    if($("#config-zone-list").dataset.listHtml!==listHtml){
      $("#config-zone-list").innerHTML=listHtml;
      $("#config-zone-list").dataset.listHtml=listHtml;
    }
    if(!zone){
      $("#config-zone-name").textContent="Zone settings";
      $("#config-zone-floor").textContent="";
      $("#thresholds-editor").innerHTML='<div class="empty-state">Select or add a zone.</div>';
      return;
    }
    $("#config-zone-name").textContent=zone.name;
    $("#config-zone-floor").textContent=zone.zone_id+" · "+zone.floor;
    const changed=state.configRenderedZone!==zid;
    if(changed)state.powerDirty=false;
    if(!state.powerDirty&&document.activeElement!==$("#config-zone-power"))$("#config-zone-power").value=zone.rated_power_kw??3.5;
    const signature=JSON.stringify(zone.sensors.map(s=>[s.sensor_type,s.threshold]));
    const dirty=$$("#thresholds-editor .threshold-form.dirty").length>0||$("#thresholds-editor").contains(document.activeElement);
    if(!changed&&(dirty||state.configSignature===signature))return;
    state.configRenderedZone=zid;
    state.configSignature=signature;
    const field=(key,label,value,unit,enabled=true)=>{
      if(!enabled)return '<span class="threshold-na" aria-hidden="true">—</span>';
      const repeat=key==="repeat_interval_minutes";
      return `<div class="threshold-field"><label>${esc(label)}</label><input aria-label="${esc(label+" ("+unit+")")}" name="${key}" class="form-control" type="number" step="${repeat?1:0.1}" ${repeat?'min="1" max="60"':""} value="${esc(value)}" required></div>`;
    };
    const header='<div class="threshold-grid threshold-header"><span>Sensor</span><span>Warning low</span><span>Warning high</span><span>Critical low</span><span>Critical high</span><span>Repeat (min)</span><span></span></div>';
    $("#thresholds-editor").innerHTML=header+zone.sensors.filter(sensor=>sensor.threshold).map(sensor=>{
      const t=sensor.threshold,range=sensor.sensor_type==="temperature"||sensor.sensor_type==="humidity";
      return `<form class="threshold-form threshold-grid" data-zone="${esc(zid)}" data-type="${esc(sensor.sensor_type)}"><div class="threshold-name"><strong>${esc(metricName(sensor.sensor_type))}</strong><small>${esc(sensor.unit)}</small></div>${field("warning_low","Warning low",t.warning_low,sensor.unit,range)}${field("warning_high","Warning high",t.warning_high,sensor.unit)}${field("critical_low","Critical low",t.critical_low,sensor.unit,range)}${field("critical_high","Critical high",t.critical_high,sensor.unit)}${field("repeat_interval_minutes","Repeat (min)",t.repeat_interval_minutes,"min")}<button type="submit" class="btn btn-soft btn-sm">Save</button></form>`;
    }).join("");
    $$("#thresholds-editor .threshold-form").forEach(form=>{
      form.addEventListener("input",()=>{form.classList.add("dirty");form.querySelector('button[type="submit"]').classList.replace("btn-soft","btn-coral");});
      form.addEventListener("submit",async e=>{
        e.preventDefault();
        const fd=new FormData(form),button=form.querySelector('button[type="submit"]');
        button.disabled=true;
        try{
          await api(`/api/zones/${encodeURIComponent(form.dataset.zone)}/thresholds/${encodeURIComponent(form.dataset.type)}`,{method:"PUT",body:JSON.stringify({warning_low:fd.has("warning_low")?Number(fd.get("warning_low")):null,warning_high:Number(fd.get("warning_high")),critical_low:fd.has("critical_low")?Number(fd.get("critical_low")):null,critical_high:Number(fd.get("critical_high")),repeat_interval_minutes:Number(fd.get("repeat_interval_minutes"))})});
          form.classList.remove("dirty");button.classList.replace("btn-coral","btn-soft");
          showToast("Threshold saved.");
          await refreshAll();
        } catch(err){showToast(err.message);}finally{button.disabled=false;}
      });
    });
  }

  function renderAudit() {
    $("#audit-table-body").innerHTML = state.audit.map((e) => `<tr><td class="mono muted">${fmtDateTime(e.timestamp)}</td><td class="mono">${esc(e.event_type)}</td><td class="mono">${esc(e.user_id || "SYSTEM")}</td><td class="mono">${esc(e.zone_id || "—")}</td><td>${esc(e.action_or_decision)}</td><td class="mono muted">${esc(e.result)}</td></tr>`).join("") || `<tr><td colspan="6" class="muted">No audit events.</td></tr>`;
  }

  // ---------------- Console controls ----------------
  $("#logout-btn").addEventListener("click",async()=>{
    try{await api("/api/auth/logout",{method:"POST"});showLogin();}catch(err){showToast(err.message);}
  });
  $$(".nav-btn").forEach(btn=>btn.addEventListener("click",()=>switchView(btn.dataset.view)));
  $("#quick-add-zone-btn").addEventListener("click",()=>{switchView("config");$("#add-zone-dialog").showModal();});
  $("#add-zone-btn").addEventListener("click",()=>$("#add-zone-dialog").showModal());
  $("#close-add-zone-btn").addEventListener("click",()=>$("#add-zone-dialog").close());
  $("#zone-search").addEventListener("input",e=>{state.searchQuery=e.target.value;renderMonitoring();});
  $$(".filter-btn[data-filter]").forEach(p=>p.addEventListener("click",()=>{state.statusFilter=p.dataset.filter;$$(".filter-btn[data-filter]").forEach(x=>x.classList.toggle("active",x===p));renderMonitoring();}));
  $("#sort-alerts-priority").addEventListener("click",()=>{state.alertSort="priority";$("#sort-alerts-priority").classList.add("active");$("#sort-alerts-recent").classList.remove("active");renderAlerts();});
  $("#sort-alerts-recent").addEventListener("click",()=>{state.alertSort="recent";$("#sort-alerts-recent").classList.add("active");$("#sort-alerts-priority").classList.remove("active");renderAlerts();});
  $("#refresh-now-btn").addEventListener("click",async()=>{if(state.activeView==="maintenance"&&!$("#mnt-work")?.value)state.loadedIncidentId=null;await refreshAll();});
  $("#close-drawer-btn").addEventListener("click",()=>$("#zone-drawer-backdrop").classList.add("hidden"));
  $("#zone-drawer-backdrop").addEventListener("click",e=>{if(e.target.id==="zone-drawer-backdrop")$("#zone-drawer-backdrop").classList.add("hidden");});
  $("#config-zone-select").addEventListener("change",e=>selectConfigZone(e.target.value));
  $("#forecast-zone").addEventListener("change", refreshForecast);
  $("#forecast-measurement").addEventListener("change", refreshForecast);
  $("#forecast-preview").addEventListener("click", () => {
    if (state.forecastAction) openInWhatIfSandbox($("#forecast-zone").value, state.forecastAction);
  });
  $("#config-zone-power").addEventListener("input",()=>{state.powerDirty=true;});
  $$("[data-twin-tab]").forEach(btn=>btn.addEventListener("click",()=>{if(btn.disabled)return;state.twinTab=btn.dataset.twinTab;renderDigitalTwin();}));
  document.addEventListener("click",e=>{
    const el=e.target.closest("[data-open-zone],[data-decide],[data-preview-zone],[data-view-jump],[data-alert-jump],[data-alert-id],[data-alert-filter],[data-floor],[data-twin-room],[data-select-twin],[data-inc-id],[data-config-zone]");
    if(!el)return;
    const d=el.dataset;
    if(d.openZone){openZoneDrawer(d.openZone);return;}
    if(d.decide){submitDecision(d.decide,d.choice,el);return;}
    if(d.previewZone){openInWhatIfSandbox(d.previewZone,d.previewAction);return;}
    if(d.viewJump){switchView(d.viewJump);return;}
    if(d.alertJump){state.alertFilter="all";state.selectedAlertId=d.alertJump;switchView("alerts");return;}
    if(d.alertId){state.selectedAlertId=d.alertId;renderAlerts();return;}
    if(d.alertFilter){state.alertFilter=d.alertFilter;renderAlerts();return;}
    if(d.floor){const zone=state.twin?.zones?.find(z=>(z.floor||"Floor 1")===d.floor);if(zone)selectTwinZone(zone.zone_id);return;}
    if(d.twinRoom||d.selectTwin){selectTwinZone(d.twinRoom||d.selectTwin);return;}
    if(d.incId){state.selectedIncidentId=d.incId;renderMaintenance();return;}
    if(d.configZone){selectConfigZone(d.configZone);return;}
  });
  document.addEventListener("keydown",e=>{
    if(e.key==="Escape")$("#zone-drawer-backdrop").classList.add("hidden");
    if((e.key==="Enter"||e.key===" ")&&e.target.matches('[role="button"][data-open-zone]')){e.preventDefault();openZoneDrawer(e.target.dataset.openZone);}
  });

  // Digital Twin What-If Sandbox bindings (UC-7, FR29, NFR14)
  $("#toggle-sandbox-btn").addEventListener("click", () => {
    state.sandboxMode = !state.sandboxMode;
    if (!state.sandboxMode) {
      state.sandboxProjection = null;
      renderWhatIfResult(null);
      showToast("Exited What-If mode — temporary sandbox discarded.");
    } else {
      state.sandboxTargetZone = state.twinZone || $("#whatif-zone").value || state.zones[0]?.zone_id;
      state.twinTab = "map";
      showToast("Simulation started. No live HVAC commands.");
    }
    renderDigitalTwin();
  });
  $("#exit-sandbox-btn").addEventListener("click", () => {
    state.sandboxMode = false;
    state.sandboxProjection = null;
    renderWhatIfResult(null);
    showToast("Exited What-If mode — live 2D twin restored.");
    renderDigitalTwin();
  });
  $("#whatif-zone").addEventListener("change", (e) => {
    selectTwinZone(e.target.value);
  });
  $("#whatif-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const zid = $("#whatif-zone").value;
    const action = $("#whatif-action").value || null;
    const simMetric = $("#whatif-sim-metric").value;
    const simValRaw = $("#whatif-sim-val").value;
    const warnHiRaw = $("#whatif-warn-hi").value;
    const critHiRaw = $("#whatif-crit-hi").value;

    const payload = { zone_id: zid, candidate_hvac_action: action };
    if (simMetric && simValRaw !== "") {
      payload.simulated_readings = { [simMetric]: Number(simValRaw) };
    }
    if (simMetric && (warnHiRaw !== "" || critHiRaw !== "")) {
      const zone = state.zones.find((z) => z.zone_id === zid);
      const sObj = zone ? zone.sensors.find((s) => s.sensor_type === simMetric) : null;
      const t = sObj ? sObj.threshold : null;
      payload.candidate_thresholds = {
        [simMetric]: {
          warning_low: t ? t.warning_low : null,
          critical_low: t ? t.critical_low : null,
          warning_high: warnHiRaw !== "" ? Number(warnHiRaw) : (t ? t.warning_high : 100),
          critical_high: critHiRaw !== "" ? Number(critHiRaw) : (t ? t.critical_high : 150),
        },
      };
    }

    try {
      const res = await api("/api/twin/simulate", { method: "POST", body: JSON.stringify(payload) });
      state.sandboxTargetZone = zid;
      state.twinZone = zid;
      state.sandboxProjection = res;
      renderWhatIfResult(res);
      renderDigitalTwin();
      showToast(`Isolated preview ready: ${res.baseline.status} → ${res.projected.status} (0 live HVAC cmds)`);
    } catch (err) {
      showToast(err.message);
    }
  });

  // Config & Power bindings (UC-1, FR24)
  $("#create-zone-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/zones", {
        method: "POST",
        body: JSON.stringify({
          zone_id: $("#new-zone-id").value,
          name: $("#new-zone-name").value,
          floor: $("#new-zone-floor").value,
          rated_power_kw: Number($("#new-zone-power").value),
        }),
      });
      const addedId = $("#new-zone-id").value;
      $("#new-zone-id").value = "";
      $("#new-zone-name").value = "";
      $("#add-zone-dialog").close();
      showToast("Zone added.");
      await refreshAll();
      if(state.zones.some(z=>z.zone_id===addedId))selectConfigZone(addedId);
    } catch (err) { showToast(err.message); }
  });

  $("#save-zone-power-btn").addEventListener("click", async () => {
    const zid = $("#config-zone-select").value;
    const kw = Number($("#config-zone-power").value);
    try {
      await api(`/api/zones/${encodeURIComponent(zid)}`, { method: "PUT", body: JSON.stringify({ rated_power_kw: kw }) });
      showToast("Rated power saved.");
      state.powerDirty=false;
      await refreshAll();
    } catch (err) { showToast(err.message); }
  });

  // Live Simulator bindings
  $("#sim-inject-btn").addEventListener("click", async () => {
    try { const res = await api("/api/simulator/inject", { method: "POST", body: JSON.stringify({ action: "reading", zone_id: $("#sim-zone").value, sensor_type: $("#sim-sensor").value, value: Number($("#sim-value").value) }) }); showToast(`Sent ${res.zone_id} ${res.sensor_type}=${res.value}`); await refreshAll(); }
    catch (err) { showToast(err.message); }
  });
  $("#sim-dropout-btn").addEventListener("click", async () => {
    try { await api("/api/simulator/inject", { method: "POST", body: JSON.stringify({ action: "dropout", zone_id: $("#sim-zone").value, sensor_type: $("#sim-sensor").value }) }); showToast("Sensor marked unavailable."); await refreshAll(); }
    catch (err) { showToast(err.message); }
  });
  $("#sim-restore-btn").addEventListener("click", async () => {
    try { await api("/api/simulator/inject", { method: "POST", body: JSON.stringify({ action: "restore", zone_id: $("#sim-zone").value, sensor_type: $("#sim-sensor").value }) }); showToast("Sensor restored."); await refreshAll(); }
    catch (err) { showToast(err.message); }
  });
  $("#sim-tick-btn").addEventListener("click", async () => {
    try { const res = await api("/api/simulator/inject", { method: "POST", body: JSON.stringify({ action: "normal_tick" }) }); showToast(`Sent ${res.readings_emitted} readings.`); await refreshAll(); }
    catch (err) { showToast(err.message); }
  });
  $("#sim-adapter-select").addEventListener("change", async (e) => {
    try { const res = await api("/api/simulator/hvac-adapter", { method: "POST", body: JSON.stringify({ mode: e.target.value }) }); showToast(`Adapter: ${res.adapter_class}`); await refreshAll(); }
    catch (err) { showToast(err.message); }
  });

  checkSession().catch(() => showLogin());
})();


