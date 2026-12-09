(() => {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));
  const clamp = (n, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, n));
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  const wide = window.matchMedia("(min-width: 1001px)");
  const root = document.documentElement;
  const nav = $("#living-links");
  const navToggle = $("#nav-toggle");

  function closeNav() {
    nav.classList.remove("open");
    navToggle.setAttribute("aria-expanded", "false");
    navToggle.setAttribute("aria-label", "Open navigation");
  }
  navToggle.addEventListener("click", () => {
    if (nav.classList.contains("open")) closeNav();
    else {
      nav.classList.add("open");
      navToggle.setAttribute("aria-expanded", "true");
      navToggle.setAttribute("aria-label", "Close navigation");
    }
  });
  $$("#living-links a").forEach(a => a.addEventListener("click", closeNav));
  document.addEventListener("keydown", e => { if (e.key === "Escape") closeNav(); });

  // Only illustrative information is shown on the public page.
  // Neither selectors nor the animation perform operational API calls.
  const sensors = {
    temperature:{image:"library",room:"Library reading room",label:"Temperature",value:"23.4°C",description:"Thermal comfort"},
    co2:{image:"laboratory",room:"Computer science laboratory",label:"CO₂ level",value:"680 ppm",description:"Air quality"},
    humidity:{image:"library",room:"Library reading room",label:"Humidity",value:"48% RH",description:"Indoor moisture"},
    sound:{image:"laboratory",room:"Computer science laboratory",label:"Sound level",value:"42 dB",description:"Numerical sound reading"}
  };
  function selectSensor(key) {
    const info = sensors[key];
    if (!info) return;
    $$("[data-sensor]").forEach(button => {
      const active = button.dataset.sensor === key;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    });
    $$(".sensor-image").forEach(img => {
      const active = img.id === "sensor-photo-" + info.image;
      img.classList.toggle("active", active);
      img.setAttribute("aria-hidden", String(!active));
    });
    $("#sensor-illustration-name").textContent = info.room;
    $("#sensor-photo-label").textContent = info.label;
    $("#sensor-photo-value").textContent = info.value;
    $("#sensor-photo-description").textContent = info.description;
  }
  $$("[data-sensor]").forEach(button => button.addEventListener("click", () => selectSensor(button.dataset.sensor)));
  selectSensor("temperature");

  const floors = {
    second:{title:"Floor 02",status:"Needs attention",watch:true,temp:"27.6°C",co2:"1,180 ppm",hum:"43%",energy:"4.20 kWh",description:"Two monitored spaces. Review elevated readings in the lecture theatre."},
    first:{title:"Floor 01",status:"Normal",watch:false,temp:"22.6°C",co2:"657 ppm",hum:"44%",energy:"1.89 kWh",description:"Library and study spaces shown at their illustrated comfort readings."},
    ground:{title:"Ground floor",status:"Normal",watch:false,temp:"23.5°C",co2:"607 ppm",hum:"43%",energy:"1.38 kWh",description:"Lobby and reception. View the current zone status and estimated HVAC use."}
  };
  let selectedFloor = "second";
  let manuallySelected = false;
  const floorLayers = $$(".floor-layer");
  const floorButtons = $$("[data-floor-select]");

  function selectFloor(key, manual = false) {
    const info = floors[key];
    if (!info) return;
    if (manual) manuallySelected = true;
    if (key === selectedFloor && !manual) return;
    selectedFloor = key;
    floorLayers.forEach(layer => {
      const active = layer.dataset.floor === key;
      layer.classList.toggle("active", active);
      layer.setAttribute("aria-pressed", String(active));
    });
    floorButtons.forEach(button => {
      const active = button.dataset.floorSelect === key;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    });
    $("#floor-info-title").textContent = info.title;
    const status = $("#floor-info-status");
    status.textContent = info.status;
    status.classList.toggle("status-watch", info.watch);
    $("#floor-temp").textContent = info.temp;
    $("#floor-co2").textContent = info.co2;
    $("#floor-hum").textContent = info.hum;
    $("#floor-energy").textContent = info.energy;
    $("#floor-description").textContent = info.description;
    const detail = $(".floor-info");
    detail.classList.remove("changed");
    if (!reduced.matches) {
      void detail.offsetWidth;
      detail.classList.add("changed");
    }
  }
  floorButtons.forEach(button => {
    button.addEventListener("click", () => selectFloor(button.dataset.floorSelect, true));
    button.addEventListener("pointerenter", e => { if (e.pointerType === "mouse") selectFloor(button.dataset.floorSelect, true); });
  });
  floorLayers.forEach(layer => {
    layer.addEventListener("click", () => selectFloor(layer.dataset.floor, true));
    layer.addEventListener("pointerenter", e => { if (e.pointerType === "mouse") selectFloor(layer.dataset.floor, true); });
    layer.addEventListener("keydown", e => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        selectFloor(layer.dataset.floor, true);
      }
    });
  });

  const steps = {
    detect:{
      title:"A reading exceeds its threshold.",
      description:"Temperature, CO₂, humidity and sound are evaluated against configured limits. An abnormal reading creates a prioritized alert.",
      preview:'<div class="decision-preview"><div class="decision-preview-head"><span>Computer science laboratory</span><span class="decision-severity">Critical</span></div><strong>1,620 <small>ppm</small></strong><div class="decision-bar"><i></i><em></em></div><div class="decision-scale"><span>Normal</span><span>Warning</span><span>Critical</span></div><p>CO₂ exceeds the configured 1,500 ppm critical threshold.</p></div>'
    },
    recommend:{
      title:"The system suggests a response.",
      description:"For eligible conditions, ZoneSense proposes an HVAC action with a reason, expected recovery and an estimated energy impact.",
      preview:'<div class="decision-preview"><div class="decision-preview-head"><span>Recommended action</span><span>Proposed</span></div><strong style="font-size:28px">Increase ventilation</strong><p>Reduce elevated CO₂ in the laboratory by improving air exchange.</p><div class="decision-action-row"><span>Threshold</span><b>1,500 ppm</b></div><div class="decision-action-row"><span>Est. energy impact</span><b>+1.21 kWh</b></div></div>'
    },
    approve:{
      title:"The resident makes the decision.",
      description:"Authorized residents review the proposal, reject it, or approve execution. They can also preview an action in an isolated simulation.",
      preview:'<div class="decision-preview"><div class="decision-preview-head"><span>HVAC proposal</span><span style="color:#ae4370">Awaiting approval</span></div><strong style="font-size:28px">Increase ventilation</strong><p>Review the recommendation before an HVAC command is sent.</p><div class="decision-buttons"><span>Approve</span><span>Reject</span><span style="background:#f4e9dd;color:#7d5945;border-color:#eddaca">Simulate</span></div></div>'
    },
    record:{
      title:"The outcome is recorded.",
      description:"Decisions, command outcomes and maintenance entries remain traceable in the audit history for future review.",
      preview:'<div class="decision-preview"><div class="decision-preview-head"><span>Example audit trail</span><span>Recorded</span></div><strong style="font-size:27px">Decision history</strong><div class="decision-log"><div><span>Proposal created</span><b>10:24</b></div><div><span>Resident approved</span><b>10:26</b></div><div><span>Command outcome recorded</span><b>10:26</b></div></div></div>'
    }
  };
  const controlButtons = $$("[data-step]");
  function selectStep(key) {
    const info = steps[key];
    if (!info) return;
    controlButtons.forEach(button => {
      const active = button.dataset.step === key;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    });
    $("#control-title").textContent = info.title;
    $("#control-description").textContent = info.description;
    const visual = $("#control-visual");
    visual.innerHTML = info.preview;
    visual.classList.remove("changed");
    if (!reduced.matches) {
      void visual.offsetWidth;
      visual.classList.add("changed");
    }
  }
  controlButtons.forEach(button => button.addEventListener("click", () => selectStep(button.dataset.step)));

  // Arrow keys supplement each group's ordinary tab navigation.
  function enableArrowKeys(buttons) {
    buttons.forEach((button, index) => button.addEventListener("keydown", e => {
      const delta = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
      if (!delta) return;
      e.preventDefault();
      const next = buttons[(index + delta + buttons.length) % buttons.length];
      next.focus();
      next.click();
    }));
  }
  enableArrowKeys($$("[data-sensor]"));
  enableArrowKeys(floorButtons);
  enableArrowKeys(controlButtons);

  // Respect the operating system's reduced-motion setting, including changes
  // made while the page is open. Content is visible even when JS is disabled.
  const revealItems = $$(".reveal");
  const counted = new WeakSet();
  function finishCount(element) {
    element.textContent = String(Number(element.dataset.count)).padStart(Number(element.dataset.pad || 0), "0") + (element.dataset.suffix || "");
  }
  function countUp(element) {
    if (counted.has(element)) return;
    counted.add(element);
    const target = Number(element.dataset.count);
    if (reduced.matches || !Number.isFinite(target)) { finishCount(element); return; }
    const start = performance.now();
    function tick(now) {
      if (reduced.matches) { finishCount(element); return; }
      const p = clamp((now - start) / 900);
      const val = Math.round(target * (1 - Math.pow(1 - p, 3)));
      element.textContent = String(val).padStart(Number(element.dataset.pad || 0), "0") + (element.dataset.suffix || "");
      if (p < 1) requestAnimationFrame(tick);
      else finishCount(element);
    }
    requestAnimationFrame(tick);
  }
  let revealObserver, countObserver;
  function setupMotion() {
    if (revealObserver) revealObserver.disconnect();
    if (countObserver) countObserver.disconnect();
    if (reduced.matches || typeof IntersectionObserver === "undefined") {
      root.classList.remove("motion-enabled");
      revealItems.forEach(el => el.classList.add("is-visible"));
      $$("[data-count]").forEach(finishCount);
      return;
    }
    root.classList.add("motion-enabled");
    revealObserver = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          revealObserver.unobserve(entry.target);
        }
      });
    }, {threshold:0.08,rootMargin:"0px 0px -25px 0px"});
    revealItems.forEach(el => { if (!el.classList.contains("is-visible")) revealObserver.observe(el); });
    countObserver = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (entry.isIntersecting) {
          countUp(entry.target);
          countObserver.unobserve(entry.target);
        }
      });
    }, {threshold:0.45});
    $$("[data-count]").forEach(el => countObserver.observe(el));
  }
  setupMotion();

  // One requestAnimationFrame per scroll frame. The building moves only while
  // its chapter is in range; the rest of the page uses one-shot reveal effects.
  const hero = $(".living-hero");
  const heroImg = $(".hero-image");
  const heroReadings = $$(".hero-measure");
  const chapter = $(".twin-chapter");
  const sticky = $(".twin-sticky");
  let queued = false;
  let previousProgress = -1;
  function updateMotion() {
    queued = false;
    const desktopMotion = !reduced.matches && wide.matches;
    const heroBounds = hero.getBoundingClientRect();
    if (desktopMotion && heroBounds.bottom > 0) {
      const progress = clamp(-heroBounds.top / Math.max(1,heroBounds.height));
      heroImg.style.setProperty("--hero-parallax", (progress * 28).toFixed(1) + "px");
      heroReadings.forEach((el,index) => el.style.setProperty("--measure-shift", (-progress * (index === 0 ? 22 : 13)).toFixed(1) + "px"));
    } else if (!desktopMotion) {
      heroImg.style.setProperty("--hero-parallax", "0px");
      heroReadings.forEach(el => el.style.setProperty("--measure-shift", "0px"));
    }
    const rect = chapter.getBoundingClientRect();
    if (desktopMotion) {
      const stickyHeight = sticky.getBoundingClientRect().height;
      const distance = Math.max(1, rect.height - stickyHeight - 115);
      const progress = clamp((90 - rect.top) / distance);
      if (Math.abs(previousProgress - progress) > .002) {
        previousProgress = progress;
        const separation = 42 + progress * 86;
        floorLayers.forEach(layer => {
          const sign = layer.dataset.floor === "ground" ? 1 : layer.dataset.floor === "second" ? -1 : 0;
          layer.style.setProperty("--shift", (sign * separation).toFixed(1) + "px");
        });
        if (!manuallySelected && rect.top < window.innerHeight && rect.bottom > 90) {
          selectFloor(progress < .35 ? "second" : progress < .72 ? "first" : "ground");
        }
      }
      if (rect.bottom < 0 || rect.top > window.innerHeight + 100) manuallySelected = false;
    } else {
      previousProgress = -1;
      floorLayers.forEach(layer => {
        const sign = layer.dataset.floor === "ground" ? 1 : layer.dataset.floor === "second" ? -1 : 0;
        layer.style.setProperty("--shift", (sign * 120) + "px");
      });
    }
  }
  function scheduleMotion() {
    if (!queued) {
      queued = true;
      requestAnimationFrame(updateMotion);
    }
  }
  window.addEventListener("scroll", scheduleMotion, {passive:true});
  window.addEventListener("resize", scheduleMotion, {passive:true});
  reduced.addEventListener("change", () => { setupMotion(); scheduleMotion(); });
  wide.addEventListener("change", scheduleMotion);
  scheduleMotion();
})();
