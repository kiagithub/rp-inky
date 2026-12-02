(() => {
  let savedPin = localStorage.getItem("rp_inky_pin") || "";
  let benchPollTimer = null;

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function showToast(msg, isError = false) {
    const el = $("#toast");
    el.textContent = msg;
    el.style.borderColor = isError ? "#ef4444" : "#38bdf8";
    el.classList.remove("hidden");
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.add("hidden"), 3800);
  }

  function esc(val) {
    const d = document.createElement("div");
    d.textContent = val == null ? "" : String(val);
    return d.innerHTML;
  }

  let inFlightRequests = 0;
  function setLoadingDelta(delta) {
    inFlightRequests = Math.max(0, inFlightRequests + delta);
    const bar = $("#top-loading-bar");
    if (bar) bar.classList.toggle("hidden", inFlightRequests === 0);
  }

  async function api(path, opts = {}) {
    const headers = Object.assign({ "X-Requested-With": "rp-inky" }, opts.headers || {});
    if (savedPin) headers["X-Pin"] = savedPin;
    if (opts.json !== undefined) {
      headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.json);
    }
    setLoadingDelta(1);
    try {
      const resp = await fetch(path, Object.assign({}, opts, { headers }));
      if (resp.status === 401) {
        $("#pin-modal").classList.remove("hidden");
        throw new Error("PIN required");
      }
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.error || `HTTP ${resp.status}`);
      }
      return data;
    } finally {
      setLoadingDelta(-1);
    }
  }

  // -------------------- Tabs & Auth --------------------
  let activeTab = "photos";
  $$(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      $$(".tab").forEach((b) => b.classList.remove("active"));
      $$(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      btn.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
      activeTab = btn.dataset.tab;
      $(`#tab-${activeTab}`).classList.add("active");
      if (activeTab === "vpn") loadVpnStatus();
      if (activeTab === "network") loadNetwork(false);
      if (activeTab === "aranet") loadAranet(false);
      if (activeTab === "govee") loadGovee(false);
      if (activeTab === "litterrobot") loadLitterRobot(false);
      if (activeTab === "monitor") loadMonitor();
      if (activeTab === "wol") loadWol();
    });
  });

  $("#pin-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const entered = $("#pin-input").value.trim();
    try {
      const resp = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Requested-With": "rp-inky" },
        body: JSON.stringify({ pin: entered }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        showToast(data.error || "Incorrect PIN", true);
        $("#pin-input").select();
        return;
      }
      savedPin = entered;
      localStorage.setItem("rp_inky_pin", savedPin);
      $("#pin-input").value = "";
      $("#pin-modal").classList.add("hidden");
      $("#btn-lock-dash").classList.toggle("hidden", !data.pin_enabled);
      refreshAll();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btn-lock-dash").addEventListener("click", async () => {
    try {
      await api("/api/auth/logout", { method: "POST", json: {} });
    } catch (_err) {
      // Ignore
    }
    savedPin = "";
    localStorage.removeItem("rp_inky_pin");
    $("#pin-modal").classList.remove("hidden");
    $("#pin-input").focus();
  });

  async function checkAuthState() {
    try {
      const resp = await fetch("/api/auth/check");
      const info = await resp.json();
      if (info.pin_enabled) {
        $("#btn-lock-dash").classList.remove("hidden");
        if (!info.authenticated && savedPin) {
          // Silently establish HttpOnly session cookie if user has saved PIN
          const loginResp = await fetch("/api/auth/login", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-Requested-With": "rp-inky" },
            body: JSON.stringify({ pin: savedPin }),
          });
          if (!loginResp.ok) {
            savedPin = "";
            localStorage.removeItem("rp_inky_pin");
            $("#pin-modal").classList.remove("hidden");
            return false;
          }
        } else if (!info.authenticated) {
          $("#pin-modal").classList.remove("hidden");
          return false;
        }
      }
      return true;
    } catch (_err) {
      return true;
    }
  }

  // -------------------- Tab 1: Photos & Cropper --------------------
  function refreshPreviewImage(photoName = "", view = "") {
    const params = new URLSearchParams({ t: String(Date.now()) });
    if (photoName) params.set("photo", photoName);
    if (view) params.set("view", view);
    $("#frame-preview-img").src = `/api/frame/preview?${params.toString()}`;
  }

  const photoInput = $("#photo-input");
  const cropX = $("#crop-x");
  const cropY = $("#crop-y");
  const cropImg = $("#crop-preview-img");

  function updateCropPreviewPos() {
    const px = Math.round(parseFloat(cropX.value) * 100);
    const py = Math.round(parseFloat(cropY.value) * 100);
    cropImg.style.objectPosition = `${px}% ${py}%`;
  }
  cropX.addEventListener("input", updateCropPreviewPos);
  cropY.addEventListener("input", updateCropPreviewPos);

  photoInput.addEventListener("change", () => {
    const files = photoInput.files;
    if (!files || !files.length) {
      $("#crop-box-wrap").classList.add("hidden");
      $("#file-drop-label").textContent = "Tap to select photo(s) from Camera Roll";
      return;
    }
    $("#file-drop-label").textContent =
      files.length === 1 ? `Selected: ${files[0].name}` : `Selected ${files.length} photos`;
    const first = files[0];
    if (first.type.startsWith("image/")) {
      cropImg.src = URL.createObjectURL(first);
      cropX.value = "0.5";
      cropY.value = "0.5";
      updateCropPreviewPos();
      $("#crop-box-wrap").classList.remove("hidden");
    } else {
      $("#crop-box-wrap").classList.add("hidden");
    }
  });

  $("#upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const files = photoInput.files;
    if (!files || !files.length) return;
    const fd = new FormData();
    for (const f of files) fd.append("photos", f);
    fd.append("center_x", cropX.value);
    fd.append("center_y", cropY.value);
    fd.append("location", $("#upload-location").value.trim());
    fd.append("date", $("#upload-date").value.trim());
    fd.append("show_now", $("#upload-show-now").checked ? "1" : "0");

    const btn = $("#btn-upload");
    btn.disabled = true;
    btn.textContent = "Uploading & Cropping…";
    try {
      const res = await api("/api/photos/upload", { method: "POST", body: fd });
      showToast(`Uploaded ${res.count} photo(s)!`);
      $("#upload-form").reset();
      $("#crop-box-wrap").classList.add("hidden");
      $("#file-drop-label").textContent = "Tap to select photo(s) from Camera Roll";
      await loadGallery();
      if (res.uploaded && res.uploaded.length) {
        refreshPreviewImage(res.uploaded[res.uploaded.length - 1].name);
      }
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "Upload & Crop to 480×800";
    }
  });

  async function loadGallery() {
    const data = await api("/api/photos");
    $("#album-count").textContent = data.count;
    const dash = data.dashboard || {};
    if (dash.mode) {
      $("#dash-mode").value = dash.mode;
      $("#dash-sched-wrap").classList.toggle("hidden", dash.mode !== "schedule");
    }
    if (dash.schedule_hours) $("#dash-sched").value = dash.schedule_hours;
    if (dash.content) $("#dash-content").value = dash.content;
    if (dash.custom_text !== undefined) $("#dash-custom").value = dash.custom_text || "";

    const unpinBtn = $("#btn-unpin-photo");
    if (data.pinned_image) {
      unpinBtn.classList.remove("hidden");
      $("#frame-caption").textContent = `Pinned: ${data.pinned_image}`;
    } else if (data.last_view === "dashboard") {
      unpinBtn.classList.add("hidden");
      $("#frame-caption").textContent = `Showing: Weather & Daily Wisdom (mode: ${dash.mode || "alternate"})`;
    } else {
      unpinBtn.classList.add("hidden");
      $("#frame-caption").textContent = data.current_image
        ? `Showing: ${data.current_image} (mode: ${dash.mode || "photos"}, ${data.refresh_minutes}m)`
        : "No photo displayed yet";
    }

    const grid = $("#gallery-grid");
    if (!data.photos.length) {
      grid.innerHTML = `<p class="muted">No photos in album yet. Upload from your phone above!</p>`;
      return;
    }
    grid.innerHTML = data.photos
      .map((p) => {
        const badges = [
          p.is_current ? `<span class="pill pill-ok">On Screen</span>` : "",
          p.is_pinned ? `<span class="pill pill-neutral">Pinned</span>` : "",
        ]
          .filter(Boolean)
          .join(" ");
        return `
        <div class="photo-card">
          <img src="/api/photos/file/${encodeURIComponent(p.name)}?v=${p.modified_at}" loading="lazy" alt="${esc(p.name)}">
          <div class="photo-meta">
            <div class="photo-title" title="${esc(p.name)}">${esc(p.place || p.name)}</div>
            <div class="photo-sub">${esc(p.date_display || "")} ${badges}</div>
            <div class="photo-actions">
              <button class="btn btn-primary btn-sm" data-photo-act="show" data-name="${esc(p.name)}">Show</button>
              <button class="btn btn-ghost btn-sm" data-photo-act="pin" data-name="${esc(p.name)}">Pin</button>
              <button class="btn btn-ghost btn-sm" data-photo-act="edit" data-name="${esc(p.name)}" data-loc="${esc(p.sidecar_location || p.place)}" data-date="${esc(p.sidecar_date || p.date)}">Caption</button>
              <button class="btn btn-danger btn-sm" data-photo-act="delete" data-name="${esc(p.name)}">Delete</button>
            </div>
          </div>
        </div>`;
      })
      .join("");

    grid.querySelectorAll("button[data-photo-act]").forEach((btn) => {
      btn.addEventListener("click", () => handlePhotoAction(btn));
    });
  }

  async function handlePhotoAction(btn) {
    const act = btn.dataset.photoAct;
    const name = btn.dataset.name;
    if (act === "edit") {
      $("#meta-photo-name").value = name;
      $("#meta-location").value = btn.dataset.loc || "";
      $("#meta-date").value = btn.dataset.date || "";
      $("#meta-modal").classList.remove("hidden");
      return;
    }
    btn.disabled = true;
    try {
      if (act === "delete") {
        if (!confirm(`Delete ${name} from the photo frame?`)) return;
        await api("/api/photos/delete", { method: "POST", json: { name } });
        showToast(`Deleted ${name}`);
        await loadGallery();
        refreshPreviewImage();
        return;
      }
      const res = await api("/api/frame/action", { method: "POST", json: { action: act, name } });
      const panelMsg = res.signaled ? "(e-ink panel refreshing ~30s)" : "(preview updated; check inky-photoframe service)";
      showToast(act === "pin" ? `Pinned ${name} ${panelMsg}` : `Showing ${name} ${panelMsg}`);
      refreshPreviewImage();
      await loadGallery();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  }

  $("#btn-show-dash").addEventListener("click", async () => {
    const btn = $("#btn-show-dash");
    btn.disabled = true;
    try {
      const res = await api("/api/frame/action", { method: "POST", json: { action: "dashboard" } });
      showToast(
        res.signaled
          ? "Sending Weather + Daily Quote to e-ink panel (~30s refresh)…"
          : "Preview updated (inky-photoframe service not signaled)"
      );
      refreshPreviewImage();
      await loadGallery();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  $("#btn-shuffle-wisdom").addEventListener("click", async () => {
    const btn = $("#btn-shuffle-wisdom");
    btn.disabled = true;
    try {
      const res = await api("/api/frame/action", { method: "POST", json: { action: "shuffle_wisdom" } });
      showToast(
        res.signaled
          ? "Picked new Fact/Quote & refreshing e-ink panel (~30s)…"
          : "Picked new Fact/Quote (inky-photoframe service not signaled)"
      );
      refreshPreviewImage();
      await loadGallery();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  $("#dash-mode").addEventListener("change", () => {
    $("#dash-sched-wrap").classList.toggle("hidden", $("#dash-mode").value !== "schedule");
  });

  $("#dash-mode-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const mode = $("#dash-mode").value;
      await api("/api/frame/dashboard", {
        method: "POST",
        json: {
          mode,
          schedule_hours: $("#dash-sched").value.trim(),
          content: $("#dash-content").value,
          custom_text: $("#dash-custom").value.trim(),
          refresh_now: true,
        },
      });
      showToast(`Saved settings ('${mode}') & signaled e-ink refresh (~30s)!`);
      refreshPreviewImage();
      await loadGallery();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btn-next-photo").addEventListener("click", async () => {
    const btn = $("#btn-next-photo");
    btn.disabled = true;
    try {
      const res = await api("/api/frame/action", { method: "POST", json: { action: "next" } });
      showToast(
        res.signaled
          ? "Picked next photo & refreshing e-ink panel (~30s)…"
          : "Picked next photo (inky-photoframe service not signaled)"
      );
      refreshPreviewImage();
      await loadGallery();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  $("#btn-unpin-photo").addEventListener("click", async () => {
    try {
      await api("/api/frame/action", { method: "POST", json: { action: "unpin" } });
      showToast("Unpinned photo; rotation resumed.");
      await loadGallery();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btn-refresh-gallery").addEventListener("click", () => {
    loadGallery();
    refreshPreviewImage();
  });

  $("#btn-close-meta").addEventListener("click", () => $("#meta-modal").classList.add("hidden"));
  $("#meta-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api("/api/photos/metadata", {
      method: "POST",
      json: {
        name: $("#meta-photo-name").value,
        location: $("#meta-location").value,
        date: $("#meta-date").value,
      },
    });
    $("#meta-modal").classList.add("hidden");
    showToast("Saved photo caption!");
    loadGallery();
    refreshPreviewImage($("#meta-photo-name").value);
  });

  // -------------------- Tab 2: VPN --------------------
  async function loadVpnStatus(refreshExit = false) {
    const s = await api(`/api/vpn/status${refreshExit ? "?refresh=1" : ""}`);
    const pill = $("#pill-vpn");
    const badge = $("#vpn-state-badge");
    const banner = $("#vpn-country-banner");
    const bannerSub = $("#vpn-country-sub");

    const flag = s.active_country_flag || "🌐";
    const cname = s.active_country_name || s.exit_country || "Unknown";

    if (s.connected) {
      const loc = s.exit_city ? `${s.exit_city}, ${cname}` : cname;
      pill.textContent = `VPN: ${flag} ${s.exit_city || cname}`;
      pill.className = "pill pill-ok";
      badge.textContent = "CONNECTED";
      badge.className = "pill pill-ok";
      if (banner) banner.textContent = `${flag} Active Country: ${cname}`;
      if (bannerSub) bannerSub.textContent = `Connected via ${s.active_profile} (${loc}${s.exit_ip ? ` • ${s.exit_ip}` : ""})`;
    } else {
      pill.textContent = "VPN: DOWN";
      pill.className = "pill pill-bad";
      badge.textContent = "DISCONNECTED";
      badge.className = "pill pill-bad";
      if (banner) banner.textContent = `${flag} VPN Disconnected`;
      if (bannerSub) bannerSub.textContent = "Select a country below or tap Start to connect.";
    }

    const cList = $("#vpn-country-list");
    if (cList) {
      const countries = s.countries || [];
      if (!countries.length) {
        cList.innerHTML = `<p class="muted small">No country profiles imported yet. Import .conf files below.</p>`;
      } else {
        cList.innerHTML = countries
          .map(
            (c) => `
          <button type="button" class="country-btn ${c.active ? "active" : ""}" data-switch-country="${esc(c.code)}">
            <span class="country-flag">${esc(c.flag)}</span>
            <span>${esc(c.name)}</span>
            ${c.profile_count > 1 ? `<span class="muted small">(${c.profile_count})</span>` : ""}
          </button>`
          )
          .join("");
        cList.querySelectorAll("button[data-switch-country]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const code = btn.dataset.switchCountry;
            btn.disabled = true;
            try {
              await api("/api/vpn/country", { method: "POST", json: { country: code } });
              showToast(`Switched VPN country to ${code}!`);
              await loadVpnStatus(true);
            } catch (err) {
              showToast(err.message, true);
              await loadVpnStatus();
            }
          });
        });
      }
    }

    const hs = s.handshake_age_seconds != null ? `${s.handshake_age_seconds}s ago` : "—";
    const ap = s.hotspot || {};
    const ssidInput = $("#hotspot-ssid");
    if (ssidInput && document.activeElement !== ssidInput && ap.ssid) {
      ssidInput.value = ap.ssid;
    }

    $("#vpn-kv").innerHTML = `
      <div class="kv-item"><span>Active Country</span><strong>${esc(flag)} ${esc(cname)} (${esc(s.active_profile || "None")})</strong></div>
      <div class="kv-item"><span>Public Exit IP</span><strong>${esc(s.exit_ip || "—")} ${esc(s.exit_city ? `(${s.exit_city})` : "")}</strong></div>
      <div class="kv-item"><span>Tunnel (${esc(s.tunnel_interface || "wg-vpn")})</span><strong>${esc(s.tunnel_ip || "down")} • HS ${esc(hs)}</strong></div>
      <div class="kv-item"><span>Tunnel Traffic</span><strong>↓ ${esc(s.rx_human)} / ↑ ${esc(s.tx_human)}</strong></div>
      <div class="kv-item"><span>5GHz Hotspot (${esc(ap.ssid || "-")})</span><strong>${ap.clients || 0} client(s) ${ap.phy_rate ? `• ${esc(ap.phy_rate)}` : ""}</strong></div>
      <div class="kv-item"><span>500M LAN Gateway</span><strong>${esc(s.lan_gateway_ip || s.wan_ip || "—")}</strong></div>
    `;

    $("#bench-wan-iface").textContent = s.wan_interface || "eth0";
    $("#bench-vpn-iface").textContent = s.tunnel_interface || "wg-vpn";
    renderBenchmark(s.benchmark || {});

    const pList = $("#vpn-profiles-list");
    if (!s.profiles.length) {
      pList.innerHTML = `<p class="muted">No profiles imported yet. Upload .conf / .ovpn files above.</p>`;
    } else {
      pList.innerHTML = s.profiles
        .map(
          (p) => `
        <div class="profile-card ${p.active ? "active" : ""}">
          <div>
            <strong>${esc(p.country_flag || "🌐")} ${esc(p.name)}</strong>
            <div class="muted small">${esc(p.country_name || p.country || "?")} • ${esc(p.protocol)}</div>
          </div>
          <button class="btn ${p.active ? "btn-ghost" : "btn-primary"} btn-sm" data-switch-prof="${esc(p.name)}">
            ${p.active ? "Active" : "Connect"}
          </button>
        </div>`
        )
        .join("");
      pList.querySelectorAll("button[data-switch-prof]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const prof = btn.dataset.switchProf;
          btn.disabled = true;
          btn.textContent = "Switching…";
          try {
            await api("/api/vpn/switch", { method: "POST", json: { profile: prof } });
            showToast(`Switched VPN to ${prof}!`);
            await loadVpnStatus(true);
          } catch (err) {
            showToast(err.message, true);
            await loadVpnStatus();
          }
        });
      });
    }
  }

  function renderBenchmark(b) {
    const btn = $("#btn-run-bench");
    if (b.running) {
      btn.disabled = true;
      btn.textContent = "Testing 25 MB…";
      $("#bench-meta").textContent = "Downloading test payload over WAN and Surfshark tunnel…";
      if (!benchPollTimer) {
        benchPollTimer = setInterval(async () => {
          const s = await api("/api/vpn/status");
          renderBenchmark(s.benchmark || {});
          if (!(s.benchmark || {}).running) {
            clearInterval(benchPollTimer);
            benchPollTimer = null;
          }
        }, 2000);
      }
      return;
    }
    btn.disabled = false;
    btn.textContent = "Run Speed Test";
    $("#bench-wan-val").textContent = b.wan_mbps != null ? `${b.wan_mbps} Mbps` : "—";
    $("#bench-vpn-val").textContent =
      b.vpn_mbps != null ? `${b.vpn_mbps} Mbps ${b.exit_location ? `[${b.exit_location}]` : ""}` : "—";
    $("#bench-meta").textContent = b.error ? `Error: ${b.error}` : b.updated_at ? `Last tested: ${b.updated_at}` : "";
  }

  $$("button[data-vpn-action]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const act = btn.dataset.vpnAction;
      btn.disabled = true;
      try {
        await api("/api/vpn/action", { method: "POST", json: { action: act } });
        showToast(`VPN ${act} completed.`);
        await loadVpnStatus(true);
      } catch (err) {
        showToast(err.message, true);
      } finally {
        btn.disabled = false;
      }
    });
  });

  $("#btn-run-bench").addEventListener("click", async () => {
    try {
      const b = await api("/api/vpn/benchmark", { method: "POST", json: { megabytes: 25 } });
      renderBenchmark(b);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#vpn-upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const files = $("#vpn-file-input").files;
    if (!files || !files.length) return;
    const fd = new FormData();
    for (const f of files) fd.append("profiles", f);
    try {
      await api("/api/vpn/upload", { method: "POST", body: fd });
      showToast(`Imported ${files.length} VPN profile(s)!`);
      $("#vpn-upload-form").reset();
      loadVpnStatus();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#hotspot-show-pass").addEventListener("change", () => {
    $("#hotspot-pass").type = $("#hotspot-show-pass").checked ? "text" : "password";
  });

  $("#vpn-hotspot-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const ssid = $("#hotspot-ssid").value.trim();
    const passphrase = $("#hotspot-pass").value.trim();
    if (!ssid && !passphrase) {
      showToast("Enter a new Wi-Fi name or password.", true);
      return;
    }
    const btn = $("#btn-save-hotspot");
    btn.disabled = true;
    btn.textContent = "Applying…";
    try {
      await api("/api/vpn/hotspot", { method: "POST", json: { ssid, passphrase } });
      $("#hotspot-pass").value = "";
      showToast("Updated Wi-Fi hotspot settings & restarted hotspot!");
      await loadVpnStatus();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "Save & Restart Hotspot";
    }
  });

  // -------------------- Tab 3: Watchdog & Uptime --------------------
  let notifFormDirty = false;
  $("#notif-form").addEventListener("input", () => {
    notifFormDirty = true;
  });
  $("#notif-form").addEventListener("change", () => {
    notifFormDirty = true;
  });

  $("#mon-type").addEventListener("change", () => {
    $("#mon-port-wrap").classList.toggle("hidden", $("#mon-type").value !== "tcp");
  });

  async function loadMonitor() {
    const snap = await api("/api/monitor/status");
    const wanTarget = (snap.targets || []).find((t) => t.id === "isp-wan");
    if (wanTarget && wanTarget.up !== null) {
      const wanPill = $("#pill-wan");
      wanPill.textContent = wanTarget.up
        ? `ISP: ${wanTarget.latency_ms != null ? `${wanTarget.latency_ms} ms` : "UP"}`
        : "ISP: DOWN";
      wanPill.className = wanTarget.up ? "pill pill-ok" : "pill pill-bad";
    }

    const listEl = $("#monitor-list");
    listEl.innerHTML = (snap.targets || [])
      .map((t) => {
        const badgeCls = t.up === true ? "pill-ok" : t.up === false ? "pill-bad" : "pill-neutral";
        const badgeTxt = t.up === true ? `${t.latency_ms ?? 0} ms` : t.up === false ? "DOWN" : "PENDING";
        const hist = t.history || [];
        const padded = Array(Math.max(0, 40 - hist.length))
          .fill(null)
          .concat(hist.slice(-40));
        const bars = padded
          .map((h) => {
            if (!h) return `<span class="hb-bar"></span>`;
            const cls = h.up ? "up" : "down";
            const tip = `${h.t} — ${h.up ? `${h.ms} ms` : "DOWN"}`;
            return `<span class="hb-bar ${cls}" title="${esc(tip)}"></span>`;
          })
          .join("");
        const delBtn = t.builtin
          ? ""
          : `<button class="btn btn-danger btn-sm" data-del-mon="${esc(t.id)}">Remove</button>`;
        return `
        <div class="monitor-row">
          <div class="monitor-top">
            <div>
              <strong>${esc(t.name)}</strong>
              <span class="muted small">(${esc(t.type)}: ${esc(t.host)}${t.port ? `:${t.port}` : ""})</span>
            </div>
            <div class="btn-row">
              <span class="muted small">${t.uptime_pct != null ? `${t.uptime_pct}% uptime` : ""}</span>
              <span class="pill ${badgeCls}">${esc(badgeTxt)}</span>
              ${delBtn}
            </div>
          </div>
          <div class="heartbeat-bars">${bars}</div>
        </div>`;
      })
      .join("");

    listEl.querySelectorAll("button[data-del-mon]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api("/api/monitor/targets/delete", { method: "POST", json: { id: btn.dataset.delMon } });
        loadMonitor();
      });
    });

    const incEl = $("#incidents-list");
    if (snap.incidents && snap.incidents.length) {
      incEl.innerHTML = snap.incidents
        .map((inc) => `<div><strong>[${esc(inc.status.toUpperCase())}]</strong> ${esc(inc.summary)} <span class="muted">(${esc(inc.at)})</span></div>`)
        .join("");
    } else {
      incEl.textContent = "No outages recorded.";
    }

    const n = snap.notifications || {};
    const notifForm = $("#notif-form");
    const editingNotif = notifFormDirty || (notifForm && notifForm.contains(document.activeElement));
    if (!editingNotif) {
      if (n.ntfy) {
        $("#ntfy-enabled").checked = !!n.ntfy.enabled;
        $("#ntfy-server").value = n.ntfy.server || "https://ntfy.sh";
        $("#ntfy-topic").value = n.ntfy.topic || "";
      }
      if (n.telegram) {
        $("#tg-enabled").checked = !!n.telegram.enabled;
        $("#tg-chat").value = n.telegram.chat_id || "";
        $("#tg-token").placeholder = n.telegram.bot_token_masked
          ? `Saved (${n.telegram.bot_token_masked})`
          : "Bot Token";
      }
      if (n.pushover) {
        $("#po-enabled").checked = !!n.pushover.enabled;
        $("#po-user").value = n.pushover.user_key || "";
        $("#po-token").placeholder = n.pushover.app_token_masked ? "Saved (***)" : "App Token";
      }
      if (n.webhook) {
        $("#wh-enabled").checked = !!n.webhook.enabled;
        $("#wh-url").value = n.webhook.url || "";
      }
    }

    const clockMeta = $("#digest-clock-meta");
    if (clockMeta && snap.pi_local_time) {
      const sentInfo = snap.last_digest_date ? ` • Last digest sent: ${snap.last_digest_date}` : " • No digest sent yet";
      const errInfo = snap.last_digest_error ? ` • Last error: ${snap.last_digest_error}` : "";
      clockMeta.textContent = `Pi Clock: ${snap.pi_local_time} ${snap.pi_timezone || ""}${sentInfo}${errInfo}`;
    }

    const schedForm = $("#schedule-form");
    const editingSched = schedFormDirty || (schedForm && schedForm.contains(document.activeElement));
    if (!editingSched) {
      const dg = snap.digest || {};
      const qh = snap.quiet_hours || {};
      const sp = snap.speed_schedule || {};
      if ($("#digest-enabled")) $("#digest-enabled").checked = !!dg.enabled;
      if ($("#digest-time")) $("#digest-time").value = dg.time || "08:00";
      if ($("#quiet-enabled")) $("#quiet-enabled").checked = !!qh.enabled;
      if ($("#quiet-start")) $("#quiet-start").value = qh.start || "23:00";
      if ($("#quiet-end")) $("#quiet-end").value = qh.end || "07:00";
      if ($("#speed-interval-hrs")) $("#speed-interval-hrs").value = String(sp.interval_hours || 6);
      if ($("#pi-lifecycle-alerts")) $("#pi-lifecycle-alerts").checked = snap.pi_lifecycle_alerts !== false;
      if ($("#pi-heartbeat-url")) $("#pi-heartbeat-url").value = snap.heartbeat_url || "";
    }

    renderSpeedHistoryChart(snap.speed_history || {});
  }

  let schedFormDirty = false;
  if ($("#schedule-form")) {
    $("#schedule-form").addEventListener("input", () => { schedFormDirty = true; });
    $("#schedule-form").addEventListener("change", () => { schedFormDirty = true; });
    $("#schedule-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await api("/api/monitor/schedule", {
          method: "POST",
          json: {
            digest: { enabled: $("#digest-enabled").checked, time: $("#digest-time").value.trim() },
            quiet_hours: {
              enabled: $("#quiet-enabled").checked,
              start: $("#quiet-start").value.trim(),
              end: $("#quiet-end").value.trim(),
            },
            speed_history: { enabled: true, interval_hours: parseInt($("#speed-interval-hrs").value || "6", 10) },
            pi_lifecycle_alerts: $("#pi-lifecycle-alerts") ? $("#pi-lifecycle-alerts").checked : true,
            heartbeat_url: $("#pi-heartbeat-url") ? $("#pi-heartbeat-url").value.trim() : "",
          },
        });
        schedFormDirty = false;
        showToast("Saved Schedule & Pi-Down Alert settings!");
        loadMonitor();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  }

  if ($("#btn-send-digest-now")) {
    $("#btn-send-digest-now").addEventListener("click", async () => {
      const btn = $("#btn-send-digest-now");
      btn.disabled = true;
      btn.textContent = "Sending…";
      try {
        await api("/api/monitor/digest/now", { method: "POST", json: {} });
        showToast("Morning Digest sent to your phone!");
      } catch (err) {
        showToast(err.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = "📨 Send Digest Now";
      }
    });
  }

  function renderSpeedHistoryChart(histData) {
    const el = $("#speed-history-chart");
    if (!el) return;
    const samples = histData.samples || [];
    if (!samples.length) {
      el.innerHTML = `<p class="muted small center-text" style="padding:16px 0">No speed samples yet — click <strong>⚡ Run Speed Check</strong> to log your first WAN &amp; VPN measurement.</p>`;
      return;
    }

    const W = 640, H = 175, padL = 46, padR = 16, padT = 16, padB = 26;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const allVals = samples.flatMap((s) => [s.wan_mbps, s.vpn_mbps]).filter((v) => v != null);
    const maxV = Math.max(50, Math.ceil(Math.max(...allVals, 10) * 1.15));
    const xAt = (i) => (samples.length === 1 ? padL + plotW / 2 : padL + (i / (samples.length - 1)) * plotW);
    const yAt = (v) => padT + plotH - (v / maxV) * plotH;

    const gridSvg = [maxV, maxV / 2, 0]
      .map((tv) => {
        const y = yAt(tv).toFixed(1);
        return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#263554" stroke-dasharray="3,4" stroke-width="1"/>
                <text x="${padL - 6}" y="${(Number(y) + 4).toFixed(1)}" text-anchor="end" fill="#94a3b8" font-size="11">${Math.round(tv)}</text>`;
      })
      .join("");

    const makeSeries = (key, color, label) => {
      const pts = samples.map((s, i) => (s[key] != null ? [xAt(i), yAt(s[key]), s] : null)).filter(Boolean);
      const path = pts.length >= 2 ? `<path d="${pts.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ")}" fill="none" stroke="${color}" stroke-width="2.5" stroke-linejoin="round"/>` : "";
      const dots = pts.map(([x, y, s]) => `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.5" fill="${color}"><title>${esc(formatLocalShortTime(s.t))} — ${label}: ${s[key]} Mbps</title></circle>`).join("");
      return path + dots;
    };

    const firstLbl = formatLocalShortTime(samples[0].t);
    const lastLbl = samples.length >= 2 ? formatLocalShortTime(samples[samples.length - 1].t) : "";
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="ISP and VPN speed history">
      ${gridSvg}
      ${makeSeries("wan_mbps", "#38bdf8", "WAN")}
      ${makeSeries("vpn_mbps", "#22c55e", "VPN")}
      <text x="${padL}" y="${H - 6}" fill="#94a3b8" font-size="11">${esc(firstLbl)}</text>
      ${lastLbl ? `<text x="${W - padR}" y="${H - 6}" text-anchor="end" fill="#94a3b8" font-size="11">${esc(lastLbl)}</text>` : ""}
    </svg>`;
  }

  if ($("#btn-run-speed-hist")) {
    $("#btn-run-speed-hist").addEventListener("click", async () => {
      const btn = $("#btn-run-speed-hist");
      btn.disabled = true;
      btn.textContent = "Testing 10 MB…";
      try {
        const res = await api("/api/monitor/speeds/run", { method: "POST", json: { megabytes: 10 } });
        renderSpeedHistoryChart(res);
        showToast("Speed check recorded!");
      } catch (err) {
        showToast(err.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = "⚡ Run Speed Check";
      }
    });
  }

  $("#btn-check-now").addEventListener("click", async () => {
    const btn = $("#btn-check-now");
    btn.disabled = true;
    btn.textContent = "Probing…";
    try {
      await api("/api/monitor/check", { method: "POST", json: {} });
      await loadMonitor();
      showToast("Completed health probes!");
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "Probe All Now";
    }
  });

  $("#add-monitor-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/monitor/targets/add", {
        method: "POST",
        json: {
          name: $("#mon-name").value,
          type: $("#mon-type").value,
          host: $("#mon-host").value,
          port: parseInt($("#mon-port").value || "80", 10),
        },
      });
      $("#add-monitor-form").reset();
      $("#mon-port-wrap").classList.add("hidden");
      showToast("Added monitor target!");
      setTimeout(loadMonitor, 800);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#notif-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/monitor/notifications", {
        method: "POST",
        json: {
          ntfy: {
            enabled: $("#ntfy-enabled").checked,
            server: $("#ntfy-server").value,
            topic: $("#ntfy-topic").value,
          },
          telegram: {
            enabled: $("#tg-enabled").checked,
            bot_token: $("#tg-token").value,
            chat_id: $("#tg-chat").value,
          },
          pushover: {
            enabled: $("#po-enabled").checked,
            app_token: $("#po-token").value,
            user_key: $("#po-user").value,
          },
          webhook: {
            enabled: $("#wh-enabled").checked,
            url: $("#wh-url").value,
          },
        },
      });
      $("#tg-token").value = "";
      $("#po-token").value = "";
      notifFormDirty = false;
      showToast("Saved push notification settings!");
      loadMonitor();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btn-test-alert").addEventListener("click", async () => {
    try {
      await api("/api/monitor/notifications/test", { method: "POST", json: {} });
      showToast("Test notification sent to your phone!");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // -------------------- Tab 4: Wake-on-LAN --------------------
  async function loadWol() {
    const data = await api("/api/wol/devices?ping=1");
    const el = $("#wol-list");
    if (!data.devices.length) {
      el.innerHTML = `<p class="muted">No saved Wake-on-LAN devices yet. Add one or scan LAN on the right.</p>`;
      return;
    }
    el.innerHTML = data.devices
      .map((d) => {
        const statusPill =
          d.awake === true
            ? `<span class="pill pill-ok">Awake</span>`
            : d.awake === false
            ? `<span class="pill pill-neutral">Asleep</span>`
            : "";
        return `
        <div class="wol-item">
          <div>
            <strong>${esc(d.name)}</strong> ${statusPill}
            <div class="muted small"><code>${esc(d.mac)}</code> ${d.ip ? `• ${esc(d.ip)}` : ""}</div>
          </div>
          <div class="btn-row">
            <button class="btn btn-primary btn-sm" data-wake-id="${esc(d.id)}" data-wake-name="${esc(d.name)}">⚡ Wake</button>
            <button class="btn btn-danger btn-sm" data-del-wol="${esc(d.id)}">✕</button>
          </div>
        </div>`;
      })
      .join("");

    el.querySelectorAll("button[data-wake-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const res = await api("/api/wol/wake", { method: "POST", json: { id: btn.dataset.wakeId } });
          showToast(`Magic packet sent to ${btn.dataset.wakeName} (${res.woken})!`);
        } catch (err) {
          showToast(err.message, true);
        }
      });
    });

    el.querySelectorAll("button[data-del-wol]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api("/api/wol/delete", { method: "POST", json: { id: btn.dataset.delWol } });
        loadWol();
      });
    });
  }

  $("#wol-add-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/wol/add", {
        method: "POST",
        json: {
          name: $("#wol-name").value,
          mac: $("#wol-mac").value,
          ip: $("#wol-ip").value,
        },
      });
      $("#wol-add-form").reset();
      showToast("Saved Wake-on-LAN device!");
      loadWol();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  $("#btn-refresh-wol").addEventListener("click", loadWol);
  $("#btn-scan-lan").addEventListener("click", async () => {
    const list = $("#lan-scan-list");
    list.textContent = "Scanning ARP neighbors…";
    try {
      const data = await api("/api/wol/scan");
      if (!data.neighbors.length) {
        list.textContent = "No ARP neighbors found yet.";
        return;
      }
      list.innerHTML = data.neighbors
        .map(
          (n) => `
        <div class="wol-item">
          <div><strong>${esc(n.ip)}</strong> — <code>${esc(n.mac)}</code></div>
          <button type="button" class="btn btn-ghost btn-sm" data-pick-ip="${esc(n.ip)}" data-pick-mac="${esc(n.mac)}">Use</button>
        </div>`
        )
        .join("");
      list.querySelectorAll("button[data-pick-mac]").forEach((btn) => {
        btn.addEventListener("click", () => {
          $("#wol-mac").value = btn.dataset.pickMac;
          $("#wol-ip").value = btn.dataset.pickIp;
          if (!$("#wol-name").value) $("#wol-name").value = `Device ${btn.dataset.pickIp}`;
        });
      });
    } catch (err) {
      list.textContent = err.message;
    }
  });

  // -------------------- Tab 3: Network & Devices --------------------
  let lastNetworkData = null;

  function formatDuration(sec) {
    if (sec == null || sec < 0) return "";
    if (sec < 60) return `${sec}s`;
    const mins = Math.floor(sec / 60);
    if (mins < 60) return `${mins}m`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h ${mins % 60}m`;
    return `${Math.floor(hrs / 24)}d ${hrs % 24}h`;
  }

  function renderDeviceRow(d) {
    const typePill = `<span class="pill pill-neutral">${esc(d.category_label)}</span>`;
    const newPill = d.is_new ? `<span class="pill pill-warn" title="New device not yet acknowledged">NEW</span>` : "";
    const privPill = d.is_private_mac ? `<span class="pill pill-neutral" title="Phone/tablet using randomized MAC">Private MAC</span>` : "";
    const sigPart = d.signal_dbm != null ? `<span>📶 ${d.signal_dbm} dBm</span>` : "";
    const connPart = d.connected_seconds != null ? `<span>⏱ ${formatDuration(d.connected_seconds)}</span>` : "";

    let bwHtml = "";
    if (d.bandwidth_available) {
      bwHtml = `
        <div class="device-bw">
          <div class="bw-rates">
            <span class="bw-down" title="Download speed">↓ ${esc(d.download_rate_human)}</span>
            <span class="bw-up" title="Upload speed">↑ ${esc(d.upload_rate_human)}</span>
          </div>
          <div class="bw-totals">Total: ↓ ${esc(d.download_human)} • ↑ ${esc(d.upload_human)}</div>
        </div>`;
    } else {
      bwHtml = `
        <div class="device-bw">
          <span class="bw-na" title="${esc(d.bandwidth_note || "Direct via main router")}">Direct via main router</span>
          <span class="bw-totals">Bandwidth N/A from Pi</span>
        </div>`;
    }

    const canWatch = Boolean(d.ip) && !d.is_self;
    const canWol = Boolean(d.mac) && !d.is_self && !d.is_gateway;
    const rowClasses = ["device-row", d.network === "hotspot" ? "is-hotspot" : "", d.is_new ? "is-new" : ""]
      .filter(Boolean)
      .join(" ");

    return `
      <div class="${rowClasses}">
        <div class="device-main">
          <div class="device-icon">${esc(d.icon || "📶")}</div>
          <div class="device-info">
            <div class="device-name-line">
              <span class="device-name">${esc(d.name)}</span>
              ${newPill}
              ${typePill}
              ${privPill}
            </div>
            <div class="device-meta">
              ${d.ip ? `<code>${esc(d.ip)}</code>` : ""}
              <code>${esc(d.mac)}</code>
              <span>${esc(d.vendor)}</span>
              ${sigPart}
              ${connPart}
            </div>
          </div>
        </div>
        ${bwHtml}
        <div class="device-actions">
          ${d.is_new ? `<button type="button" class="btn btn-primary btn-sm" data-dev-trust="${esc(d.mac)}">✓ Trust</button>` : ""}
          <button type="button" class="btn btn-ghost btn-sm"
            data-dev-edit="${esc(d.mac)}"
            data-dev-name="${esc(d.custom_name || "")}"
            data-dev-auto="${esc(d.name)}"
            data-dev-cat="${esc(d.custom_name ? d.category : "")}"
            data-dev-ip="${esc(d.ip || "")}">Rename</button>
          ${canWatch ? `<button type="button" class="btn btn-ghost btn-sm" data-dev-watch-ip="${esc(d.ip)}" data-dev-watch-name="${esc(d.name)}">+ Watch</button>` : ""}
          ${canWol ? `<button type="button" class="btn btn-ghost btn-sm" data-dev-wol-mac="${esc(d.mac)}" data-dev-wol-ip="${esc(d.ip || "")}" data-dev-wol-name="${esc(d.name)}">+ WoL</button>` : ""}
        </div>
      </div>`;
  }

  function renderNetworkView() {
    if (!lastNetworkData) return;
    const data = lastNetworkData;
    const sum = data.summary || {};
    $("#net-stat-total").textContent = String(sum.total_devices ?? 0);
    $("#net-stat-split").textContent = `${sum.hotspot_devices ?? 0} on VPN Hotspot • ${sum.lan_devices ?? 0} on Home LAN`;

    const vpnSt = sum.vpn_stats;
    if (vpnSt && vpnSt.available) {
      $("#net-stat-vpn-rate").textContent = `↓ ${vpnSt.rx_rate_human}  ↑ ${vpnSt.tx_rate_human}`;
      $("#net-stat-vpn-total").textContent = `${vpnSt.interface}: ↓ ${vpnSt.rx_human} • ↑ ${vpnSt.tx_human}`;
    } else {
      $("#net-stat-vpn-rate").textContent = "Disconnected";
      $("#net-stat-vpn-total").textContent = "VPN tunnel inactive";
    }

    const wanSt = sum.wan_stats;
    if (wanSt && wanSt.available) {
      $("#net-stat-wan-rate").textContent = `↓ ${wanSt.rx_rate_human}  ↑ ${wanSt.tx_rate_human}`;
      $("#net-stat-wan-total").textContent = `${wanSt.interface}: ↓ ${wanSt.rx_human} • ↑ ${wanSt.tx_human}`;
    } else {
      $("#net-stat-wan-rate").textContent = "—";
      $("#net-stat-wan-total").textContent = "Interface stats unavailable";
    }

    const q = ($("#net-search").value || "").trim().toLowerCase();
    const scope = $("#net-filter-scope").value || "all";

    const matches = (d) => {
      if (!q) return true;
      const hay = `${d.name} ${d.hostname} ${d.ip} ${d.mac} ${d.vendor} ${d.category_label} ${d.category}`.toLowerCase();
      return hay.includes(q);
    };

    const hotspotDevs = (data.devices || []).filter((d) => d.network === "hotspot" && matches(d));
    const lanDevs = (data.devices || []).filter((d) => d.network !== "hotspot" && matches(d));

    $("#net-hotspot-count").textContent = String(hotspotDevs.length);
    $("#net-lan-count").textContent = String(lanDevs.length);

    $("#net-hotspot-section").classList.toggle("hidden", scope === "lan");
    $("#net-lan-section").classList.toggle("hidden", scope === "hotspot");

    const hsList = $("#net-hotspot-list");
    hsList.innerHTML = hotspotDevs.length
      ? hotspotDevs.map(renderDeviceRow).join("")
      : `<p class="muted small">No devices currently connected to <strong>${esc(sum.hotspot_ssid || "Home-VPN")}</strong>.</p>`;

    const lanList = $("#net-lan-list");
    lanList.innerHTML = lanDevs.length
      ? lanDevs.map(renderDeviceRow).join("")
      : `<p class="muted small">No matching LAN devices found. Click <strong>Scan Whole Network</strong> to sweep your subnet.</p>`;

    $("#net-scan-meta").textContent = `Last updated: ${data.scanned_at}${sum.mdns_available ? " • mDNS/Bonjour active" : ""}`;
    $("#net-alert-new").checked = sum.alert_new_devices !== false;
    const unknownCount = sum.unknown_devices || 0;
    const trustAllBtn = $("#btn-net-trust-all");
    trustAllBtn.classList.toggle("hidden", unknownCount === 0);
    trustAllBtn.textContent = `✓ Trust All New (${unknownCount})`;

    // Bind row action buttons
    $("#tab-network").querySelectorAll("button[data-dev-trust]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          lastNetworkData = await api("/api/network/trust", { method: "POST", json: { mac: btn.dataset.devTrust } });
          renderNetworkView();
          showToast("Device marked as trusted.");
        } catch (err) {
          showToast(err.message, true);
        } finally {
          btn.disabled = false;
        }
      });
    });

    $("#tab-network").querySelectorAll("button[data-dev-edit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("#dev-modal-mac").value = btn.dataset.devEdit;
        $("#dev-modal-name").value = btn.dataset.devName || "";
        $("#dev-modal-category").value = btn.dataset.devCat || "";
        $("#dev-modal-sub").textContent = `${btn.dataset.devAuto} • ${btn.dataset.devIp || "No IP"} • ${btn.dataset.devEdit}`;
        $("#device-modal").classList.remove("hidden");
      });
    });

    $("#tab-network").querySelectorAll("button[data-dev-watch-ip]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          await api("/api/monitor/targets/add", {
            method: "POST",
            json: { name: btn.dataset.devWatchName, type: "ping", host: btn.dataset.devWatchIp },
          });
          showToast(`Added ${btn.dataset.devWatchName} to Watchdog!`);
        } catch (err) {
          showToast(err.message, true);
        } finally {
          btn.disabled = false;
        }
      });
    });

    $("#tab-network").querySelectorAll("button[data-dev-wol-mac]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          await api("/api/wol/add", {
            method: "POST",
            json: { name: btn.dataset.devWolName, mac: btn.dataset.devWolMac, ip: btn.dataset.devWolIp },
          });
          showToast(`Saved ${btn.dataset.devWolName} to Wake-on-LAN!`);
        } catch (err) {
          showToast(err.message, true);
        } finally {
          btn.disabled = false;
        }
      });
    });
  }

  async function loadAdGuardStatus() {
    try {
      const a = await api("/api/adguard/status");
      const valEl = $("#net-stat-agh");
      const subEl = $("#net-stat-agh-sub");
      if (!valEl || !subEl) return;
      const host = window.location.hostname || "raspberrypi.local";
      const url = `http://${host}:${a.port || 3000}`;
      if (a.running) {
        if (a.dns_queries != null) {
          valEl.textContent = `${a.blocked_pct ?? 0}% Blocked`;
          subEl.innerHTML = `${a.blocked_filtering} / ${a.dns_queries} queries • <a href="${esc(url)}" target="_blank" rel="noopener" style="color:var(--primary)">Open :${a.port} ↗</a>`;
        } else {
          valEl.textContent = a.dns_listening ? "Active (Port 53)" : "Setup Wizard";
          subEl.innerHTML = `<a href="${esc(url)}" target="_blank" rel="noopener" style="color:var(--primary)">Open AdGuard Home (:${a.port}) ↗</a>`;
        }
      } else {
        valEl.textContent = "Not Installed";
        subEl.textContent = "Run ./adguard/install-adguard.sh on Pi";
      }
    } catch (_err) {
      // Non-critical widget
    }
  }

  async function loadTailscaleStatus() {
    try {
      const t = await api("/api/tailscale/status");
      const valEl = $("#net-stat-ts");
      const subEl = $("#net-stat-ts-sub");
      if (!valEl || !subEl) return;
      if (t.running && t.tailscale_ip) {
        valEl.textContent = t.tailscale_ip;
        const peers = `${t.online_peers}/${t.peer_count} peers online`;
        subEl.textContent = t.dns_name ? `${t.dns_name} • ${peers}` : peers;
      } else if (t.installed) {
        valEl.textContent = t.backend_state || "Disconnected";
        subEl.textContent = "Run sudo tailscale up --accept-dns=false";
      } else {
        valEl.textContent = "Not Installed";
        subEl.textContent = "Run ./tailscale/install-tailscale.sh on Pi";
      }
    } catch (_err) {
      // Non-critical widget
    }
  }

  async function loadNetwork(sweep = false) {
    const btn = $("#btn-net-sweep");
    if (sweep && btn) {
      btn.disabled = true;
      btn.textContent = "Scanning Subnet…";
    }
    try {
      const [netData] = await Promise.all([
        api(sweep ? "/api/network/devices?sweep=1" : "/api/network/devices"),
        loadAdGuardStatus(),
        loadTailscaleStatus(),
      ]);
      lastNetworkData = netData;
      renderNetworkView();
      if (sweep) {
        showToast(`Found ${lastNetworkData.summary.total_devices} device(s) on your network!`);
      }
    } catch (err) {
      if (sweep) showToast(err.message, true);
    } finally {
      if (sweep && btn) {
        btn.disabled = false;
        btn.textContent = "🔍 Scan Whole Network";
      }
    }
  }

  $("#btn-net-refresh").addEventListener("click", () => loadNetwork(false));
  $("#btn-net-sweep").addEventListener("click", () => loadNetwork(true));
  $("#btn-net-trust-all").addEventListener("click", async () => {
    try {
      lastNetworkData = await api("/api/network/trust", { method: "POST", json: { all: true } });
      renderNetworkView();
      showToast("All current devices marked as trusted.");
    } catch (err) {
      showToast(err.message, true);
    }
  });
  $("#net-alert-new").addEventListener("change", async () => {
    try {
      lastNetworkData = await api("/api/network/settings", {
        method: "POST",
        json: { alert_new_devices: $("#net-alert-new").checked },
      });
      renderNetworkView();
      showToast(
        $("#net-alert-new").checked ? "New-device push alerts enabled." : "New-device push alerts paused."
      );
    } catch (err) {
      showToast(err.message, true);
    }
  });
  $("#net-search").addEventListener("input", renderNetworkView);
  $("#net-filter-scope").addEventListener("change", renderNetworkView);

  // -------------------- Tab 4: Aranet4 CO2 --------------------
  let lastAranetData = null;
  let aranetChartMetric = "co2";

  function formatLocalShortTime(isoStr) {
    if (!isoStr) return "";
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return String(isoStr).slice(11, 16);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function renderAranetChart() {
    const chartEl = $("#aranet-chart");
    if (!chartEl || !lastAranetData) return;

    const hist = lastAranetData.history || [];
    const thr = lastAranetData.co2_threshold_ppm || 1000;
    const unit = lastAranetData.temp_unit === "F" ? "F" : "C";

    const points = hist
      .map((h) => {
        let val = null;
        if (aranetChartMetric === "co2") val = h.co2;
        else if (aranetChartMetric === "temp" && h.temp_c != null) {
          val = unit === "F" ? Math.round((h.temp_c * 9 / 5 + 32) * 10) / 10 : h.temp_c;
        } else if (aranetChartMetric === "humidity") val = h.humidity;
        return val != null ? { t: h.t, v: Number(val) } : null;
      })
      .filter(Boolean);

    if (!points.length) {
      chartEl.innerHTML = `<p class="muted small center-text" style="padding:20px 0">No trend data yet — click <strong>⟳ Refresh Now</strong> or wait 2 minutes for automatic background readings.</p>`;
      return;
    }

    const W = 640;
    const H = 190;
    const padL = 46;
    const padR = 16;
    const padT = 16;
    const padB = 28;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;

    const vals = points.map((p) => p.v);
    let minV = Math.min(...vals);
    let maxV = Math.max(...vals);
    if (aranetChartMetric === "co2") {
      minV = Math.min(minV, 400);
      maxV = Math.max(maxV, thr + 100);
    } else if (aranetChartMetric === "humidity") {
      minV = Math.max(0, Math.floor(minV - 5));
      maxV = Math.min(100, Math.ceil(maxV + 5));
    } else {
      minV = Math.floor(minV - 2);
      maxV = Math.ceil(maxV + 2);
    }
    if (maxV <= minV) maxV = minV + 10;

    const xAt = (idx) => (points.length === 1 ? padL + plotW / 2 : padL + (idx / (points.length - 1)) * plotW);
    const yAt = (v) => padT + plotH - ((v - minV) / (maxV - minV)) * plotH;

    const strokeColor = aranetChartMetric === "co2" ? "#4ade80" : aranetChartMetric === "temp" ? "#38bdf8" : "#2dd4bf";
    const unitSuffix = aranetChartMetric === "co2" ? " ppm" : aranetChartMetric === "temp" ? `°${unit}` : "%";

    const coords = points.map((p, i) => [xAt(i), yAt(p.v), p]);
    const linePath = coords.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
    const areaPath =
      coords.length >= 2
        ? `${linePath} L${coords[coords.length - 1][0].toFixed(1)},${(padT + plotH).toFixed(1)} L${coords[0][0].toFixed(1)},${(padT + plotH).toFixed(1)} Z`
        : "";

    const midV = (minV + maxV) / 2;
    const yTicks = [maxV, midV, minV];
    const gridSvg = yTicks
      .map((tv) => {
        const y = yAt(tv).toFixed(1);
        const lbl = aranetChartMetric === "co2" ? Math.round(tv) : tv.toFixed(1);
        return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#263554" stroke-dasharray="3,4" stroke-width="1"/>
                <text x="${padL - 6}" y="${(Number(y) + 4).toFixed(1)}" text-anchor="end" fill="#94a3b8" font-size="11">${lbl}</text>`;
      })
      .join("");

    let thrSvg = "";
    if (aranetChartMetric === "co2" && thr >= minV && thr <= maxV) {
      const ty = yAt(thr).toFixed(1);
      thrSvg = `<line x1="${padL}" y1="${ty}" x2="${W - padR}" y2="${ty}" stroke="#ef4444" stroke-dasharray="6,4" stroke-width="1.5"/>
                <text x="${W - padR - 4}" y="${(Number(ty) - 4).toFixed(1)}" text-anchor="end" fill="#f87171" font-size="10">Alert ${thr} ppm</text>`;
    }

    const dotsSvg = coords
      .map(([x, y, p]) => {
        const dotColor =
          aranetChartMetric === "co2"
            ? p.v >= thr
              ? "#ef4444"
              : p.v >= Math.round(thr * 0.8)
              ? "#f59e0b"
              : "#22c55e"
            : strokeColor;
        const tip = `${formatLocalShortTime(p.t)} — ${p.v}${unitSuffix}`;
        return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${points.length > 30 ? 2.5 : 4}" fill="${dotColor}"><title>${esc(tip)}</title></circle>`;
      })
      .join("");

    const firstLbl = formatLocalShortTime(points[0].t);
    const midLbl = points.length >= 3 ? formatLocalShortTime(points[Math.floor(points.length / 2)].t) : "";
    const lastLbl = points.length >= 2 ? formatLocalShortTime(points[points.length - 1].t) : "";

    chartEl.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Aranet4 trend chart">
        <defs>
          <linearGradient id="aranetAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="${strokeColor}" stop-opacity="0.32"/>
            <stop offset="100%" stop-color="${strokeColor}" stop-opacity="0.02"/>
          </linearGradient>
        </defs>
        ${gridSvg}
        ${thrSvg}
        ${areaPath ? `<path d="${areaPath}" fill="url(#aranetAreaGrad)"/>` : ""}
        ${coords.length >= 2 ? `<path d="${linePath}" fill="none" stroke="${strokeColor}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>` : ""}
        ${dotsSvg}
        <text x="${padL}" y="${H - 8}" fill="#94a3b8" font-size="11">${esc(firstLbl)}</text>
        ${midLbl ? `<text x="${(padL + plotW / 2).toFixed(1)}" y="${H - 8}" text-anchor="middle" fill="#94a3b8" font-size="11">${esc(midLbl)}</text>` : ""}
        ${lastLbl ? `<text x="${W - padR}" y="${H - 8}" text-anchor="end" fill="#94a3b8" font-size="11">${esc(lastLbl)}</text>` : ""}
      </svg>
      ${points.length === 1 ? `<p class="muted small center-text mt-xs">1 reading logged so far — background readings are recorded automatically every 2 minutes.</p>` : ""}`;
  }

  function renderAranet(data) {
    lastAranetData = data;
    const banner = $("#aranet-install-banner");
    if (banner) banner.style.display = data.installed ? "none" : "block";

    const thr = data.co2_threshold_ppm || 1000;
    const unit = data.temp_unit === "F" ? "F" : "C";
    $("#aranet-threshold").value = String(thr);
    $("#aranet-unit").value = unit;
    $("#aranet-alerts-enabled").checked = data.alerts_enabled !== false;
    if (document.activeElement !== $("#aranet-room")) $("#aranet-room").value = data.room_name || "";
    if (document.activeElement !== $("#aranet-mac")) $("#aranet-mac").value = data.address || "";
    $("#aranet-threshold-lbl").textContent = `Alert ≥ ${thr} ppm`;
    $("#aranet-temp-unit").textContent = `°${unit}`;

    const r = data.reading;
    const co2El = $("#aranet-co2-val");
    const pill = $("#aranet-status-pill");
    const title = $("#aranet-title");
    const meta = $("#aranet-meta");

    if (r && r.co2 != null) {
      const label = data.room_name || r.name || "Aranet4";
      title.textContent = `🌬 ${label}`;
      co2El.textContent = String(r.co2);
      const colorCls = r.co2 >= thr ? "red" : r.co2 >= Math.round(thr * 0.8) ? "yellow" : "green";
      co2El.className = `co2-value ${colorCls}`;

      if (r.co2 >= thr) {
        pill.textContent = `HIGH CO₂ (≥ ${thr})`;
        pill.className = "pill pill-bad";
      } else if (r.co2 >= Math.round(thr * 0.8)) {
        pill.textContent = "MODERATE";
        pill.className = "pill pill-warn";
      } else {
        pill.textContent = "GOOD AIR";
        pill.className = "pill pill-ok";
      }

      const tempVal = unit === "F" ? r.temperature_f : r.temperature_c;
      $("#aranet-temp").textContent = tempVal != null ? String(tempVal) : "—";
      $("#aranet-hum").textContent = r.humidity != null ? String(r.humidity) : "—";
      $("#aranet-press").textContent = r.pressure_hpa != null ? `${r.pressure_hpa} hPa` : "—";
      $("#aranet-batt").textContent = r.battery != null ? `${r.battery}%` : "—";
      $("#aranet-rssi").textContent = r.rssi != null ? `${r.rssi} dBm` : "—";
      $("#aranet-age").textContent = r.age_seconds != null ? `${r.age_seconds}s ago` : "Just now";
      meta.textContent = `BLE ${r.address} • Updated ${formatLocalShortTime(r.updated_at) || "just now"}`;
    } else {
      co2El.textContent = "—";
      co2El.className = "co2-value";
      $("#aranet-temp").textContent = "—";
      $("#aranet-hum").textContent = "—";
      pill.textContent = data.error ? "ERROR" : "NO READING";
      pill.className = data.error ? "pill pill-bad" : "pill pill-neutral";
      if (data.error) {
        meta.textContent = `BLE Error: ${data.error}`;
      } else if (r && !r.smart_home_enabled) {
        meta.textContent = `Found ${r.name} (${r.address}), but Smart Home Integration is OFF in the Aranet Home app.`;
      }
    }

    renderAranetChart();

    const devList = $("#aranet-devices-list");
    const devs = data.devices || [];
    if (!devs.length) {
      devList.innerHTML = `<p class="muted small">No Aranet4 sensors detected nearby yet. Make sure Bluetooth is enabled and click <strong>⟳ Refresh Now</strong>.</p>`;
    } else {
      devList.innerHTML = devs
        .map(
          (d) => `
        <div class="wol-item">
          <div>
            <strong>${esc(d.name)}</strong> — <code>${esc(d.address)}</code>
            <div class="muted small">${d.co2 != null ? `${d.co2} ppm • Batt ${d.battery ?? "?"}%` : "Enable Smart Home Integration in Aranet app"}${d.rssi != null ? ` • ${d.rssi} dBm` : ""}</div>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" data-pick-aranet="${esc(d.address)}" data-pick-aranet-name="${esc(d.name)}">Use</button>
        </div>`
        )
        .join("");
      devList.querySelectorAll("button[data-pick-aranet]").forEach((btn) => {
        btn.addEventListener("click", () => {
          $("#aranet-mac").value = btn.dataset.pickAranet;
          if (!$("#aranet-room").value) $("#aranet-room").value = btn.dataset.pickAranetName;
        });
      });
    }
  }

  $$("button[data-aranet-metric]").forEach((btn) => {
    btn.addEventListener("click", () => {
      aranetChartMetric = btn.dataset.aranetMetric;
      $$("button[data-aranet-metric]").forEach((b) => {
        b.classList.toggle("btn-primary", b === btn);
        b.classList.toggle("btn-ghost", b !== btn);
      });
      renderAranetChart();
    });
  });

  async function loadAranet(scanNow = false) {
    const btn = $("#btn-aranet-scan");
    if (scanNow && btn) {
      btn.disabled = true;
      btn.textContent = "Refreshing…";
    }
    try {
      const data = await api(scanNow ? "/api/aranet/status?scan=1" : "/api/aranet/status");
      renderAranet(data);
      if (scanNow) {
        showToast(
          data.reading && data.reading.co2 != null
            ? `Aranet4: ${data.reading.co2} ppm CO₂`
            : data.error || "BLE scan finished."
        );
      }
    } catch (err) {
      if (scanNow) showToast(err.message, true);
    } finally {
      if (scanNow && btn) {
        btn.disabled = false;
        btn.textContent = "⟳ Refresh Now";
      }
    }
  }

  $("#btn-aranet-scan").addEventListener("click", () => loadAranet(true));
  $("#aranet-config-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/aranet/config", {
        method: "POST",
        json: {
          co2_threshold_ppm: parseInt($("#aranet-threshold").value || "1000", 10),
          temp_unit: $("#aranet-unit").value,
          room_name: $("#aranet-room").value.trim(),
          address: $("#aranet-mac").value.trim(),
          alerts_enabled: $("#aranet-alerts-enabled").checked,
        },
      });
      renderAranet(res);
      showToast("Saved Aranet4 CO₂ alert settings!");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // -------------------- Tab 5: Govee H5103 Thermometer --------------------
  let lastGoveeData = null;
  let goveeChartMetric = "temp";

  function renderGoveeChart() {
    const chartEl = $("#govee-chart");
    if (!chartEl || !lastGoveeData) return;
    const hist = lastGoveeData.history || [];
    const unit = lastGoveeData.temp_unit === "C" ? "C" : "F";
    const points = hist
      .map((h) => {
        const val = goveeChartMetric === "temp" ? (unit === "C" ? h.temp_c : h.temp_f) : h.humidity;
        return val != null ? { t: h.t, v: Number(val) } : null;
      })
      .filter(Boolean);

    if (!points.length) {
      chartEl.innerHTML = `<p class="muted small center-text" style="padding:18px 0">No readings logged yet — connect your Govee API key below and click <strong>⟳ Refresh Now</strong>.</p>`;
      return;
    }

    const W = 640;
    const H = 185;
    const padL = 46;
    const padR = 16;
    const padT = 16;
    const padB = 28;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;

    const vals = points.map((p) => p.v);
    let minV = Math.floor(Math.min(...vals) - 2);
    let maxV = Math.ceil(Math.max(...vals) + 2);
    if (goveeChartMetric === "humidity") {
      minV = Math.max(0, minV);
      maxV = Math.min(100, maxV);
    }
    if (maxV <= minV) maxV = minV + 5;

    const xAt = (i) => (points.length === 1 ? padL + plotW / 2 : padL + (i / (points.length - 1)) * plotW);
    const yAt = (v) => padT + plotH - ((v - minV) / (maxV - minV)) * plotH;
    const color = goveeChartMetric === "temp" ? "#38bdf8" : "#2dd4bf";
    const suffix = goveeChartMetric === "temp" ? `°${unit}` : "%";

    const coords = points.map((p, i) => [xAt(i), yAt(p.v), p]);
    const linePath = coords.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
    const areaPath =
      coords.length >= 2
        ? `${linePath} L${coords[coords.length - 1][0].toFixed(1)},${(padT + plotH).toFixed(1)} L${coords[0][0].toFixed(1)},${(padT + plotH).toFixed(1)} Z`
        : "";

    const gridSvg = [maxV, (minV + maxV) / 2, minV]
      .map((tv) => {
        const y = yAt(tv).toFixed(1);
        return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#263554" stroke-dasharray="3,4" stroke-width="1"/>
                <text x="${padL - 6}" y="${(Number(y) + 4).toFixed(1)}" text-anchor="end" fill="#94a3b8" font-size="11">${tv.toFixed(1)}</text>`;
      })
      .join("");

    const dotsSvg = coords
      .map(
        ([x, y, p]) =>
          `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${points.length > 30 ? 2.5 : 4}" fill="${color}"><title>${esc(formatLocalShortTime(p.t))} — ${p.v}${suffix}</title></circle>`
      )
      .join("");

    const firstLbl = formatLocalShortTime(points[0].t);
    const lastLbl = points.length >= 2 ? formatLocalShortTime(points[points.length - 1].t) : "";

    chartEl.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Govee H5103 trend chart">
        <defs>
          <linearGradient id="goveeAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="${color}" stop-opacity="0.32"/>
            <stop offset="100%" stop-color="${color}" stop-opacity="0.02"/>
          </linearGradient>
        </defs>
        ${gridSvg}
        ${areaPath ? `<path d="${areaPath}" fill="url(#goveeAreaGrad)"/>` : ""}
        ${coords.length >= 2 ? `<path d="${linePath}" fill="none" stroke="${color}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>` : ""}
        ${dotsSvg}
        <text x="${padL}" y="${H - 8}" fill="#94a3b8" font-size="11">${esc(firstLbl)}</text>
        ${lastLbl ? `<text x="${W - padR}" y="${H - 8}" text-anchor="end" fill="#94a3b8" font-size="11">${esc(lastLbl)}</text>` : ""}
      </svg>`;
  }

  function renderGovee(data) {
    lastGoveeData = data;
    const unit = data.temp_unit === "C" ? "C" : "F";
    $("#govee-unit").value = unit;
    $("#govee-high-f").value = String(data.temp_high_f ?? 82);
    $("#govee-low-f").value = String(data.temp_low_f ?? 58);
    $("#govee-hum-high").value = String(data.humidity_high ?? 70);
    $("#govee-alerts-enabled").checked = data.alerts_enabled !== false;
    $("#btn-govee-clear").classList.toggle("hidden", !data.configured);
    $("#govee-api-key").placeholder = data.api_key_masked
      ? `Saved (${data.api_key_masked}) — leave blank to keep`
      : "Paste Govee API Key";

    const meta = $("#govee-status-meta");
    if (data.error) {
      meta.textContent = `Error: ${data.error}`;
    } else if (data.updated_at) {
      meta.textContent = `Connected • Last synced: ${formatLocalShortTime(data.updated_at)}`;
    } else if (!data.configured) {
      meta.textContent = "Paste your Govee Developer API key below to connect your H5103 thermometer.";
    }

    const wrap = $("#govee-devices-wrap");
    const devs = data.devices || [];
    if (!data.configured) {
      wrap.innerHTML = "";
    } else if (!devs.length) {
      wrap.innerHTML = `<div class="card"><p class="muted">${data.error ? esc(data.error) : "No Govee thermometer/hygrometer devices found on this API key."}</p></div>`;
    } else {
      wrap.innerHTML = devs
        .map((d) => {
          const tempVal = unit === "C" ? d.temperature_c : d.temperature_f;
          const pillCls = d.is_online ? "pill-ok" : "pill-bad";
          const pillTxt = d.is_online ? "ONLINE" : "OFFLINE";
          const altUnit = unit === "C" ? (d.temperature_f != null ? `${d.temperature_f}°F` : "") : d.temperature_c != null ? `${d.temperature_c}°C` : "";
          return `
          <div class="card">
            <div class="card-header">
              <div>
                <h2>🌡 ${esc(d.name)}</h2>
                <p class="muted small">Model ${esc(d.sku || "H5103")} • ${esc(d.device)}${d.battery != null ? ` • Battery ${d.battery}%` : ""}</p>
              </div>
              <span class="pill ${pillCls}">${pillTxt}</span>
            </div>
            <div class="aranet-hero-grid" style="grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));">
              <div class="co2-main">
                <span class="hero-kicker">Temperature</span>
                <span class="co2-value temp-color">${tempVal != null ? esc(tempVal) : "—"}</span>
                <span class="co2-unit">°${unit}${altUnit ? ` (${esc(altUnit)})` : ""}</span>
              </div>
              <div class="co2-main">
                <span class="hero-kicker">Humidity</span>
                <span class="co2-value hum-color">${d.humidity != null ? esc(d.humidity) : "—"}</span>
                <span class="co2-unit">% RH</span>
              </div>
            </div>
          </div>`;
        })
        .join("");
    }
    renderGoveeChart();
  }

  $$("button[data-govee-metric]").forEach((btn) => {
    btn.addEventListener("click", () => {
      goveeChartMetric = btn.dataset.goveeMetric;
      $$("button[data-govee-metric]").forEach((b) => {
        b.classList.toggle("btn-primary", b === btn);
        b.classList.toggle("btn-ghost", b !== btn);
      });
      renderGoveeChart();
    });
  });

  async function loadGovee(force = false) {
    const btn = $("#btn-govee-refresh");
    if (force && btn) {
      btn.disabled = true;
      btn.textContent = "Refreshing…";
    }
    try {
      const data = await api(force ? "/api/govee/status?refresh=1" : "/api/govee/status");
      renderGovee(data);
      if (force) {
        showToast(data.error ? data.error : "Refreshed Govee H5103 reading!", Boolean(data.error));
      }
    } catch (err) {
      if (force) showToast(err.message, true);
    } finally {
      if (force && btn) {
        btn.disabled = false;
        btn.textContent = "⟳ Refresh Now";
      }
    }
  }

  $("#btn-govee-refresh").addEventListener("click", () => loadGovee(true));
  $("#govee-config-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("#btn-govee-save");
    btn.disabled = true;
    btn.textContent = "Connecting…";
    try {
      const res = await api("/api/govee/config", {
        method: "POST",
        json: {
          api_key: $("#govee-api-key").value.trim(),
          temp_unit: $("#govee-unit").value,
          temp_high_f: parseFloat($("#govee-high-f").value || "82"),
          temp_low_f: parseFloat($("#govee-low-f").value || "58"),
          humidity_high: parseFloat($("#govee-hum-high").value || "70"),
          alerts_enabled: $("#govee-alerts-enabled").checked,
        },
      });
      $("#govee-api-key").value = "";
      renderGovee(res);
      showToast(res.error ? `Saved (error: ${res.error})` : "Connected to Govee H5103!", Boolean(res.error));
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "Save & Connect";
    }
  });

  $("#btn-govee-clear").addEventListener("click", async () => {
    if (!confirm("Remove saved Govee API key?")) return;
    try {
      const res = await api("/api/govee/config", { method: "POST", json: { clear_key: true } });
      renderGovee(res);
      showToast("Removed Govee API key.");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // -------------------- Tab 6: Litter-Robot 4 --------------------
  function renderCatWeights(cw) {
    const sumEl = $("#lr-cats-summary");
    const chartEl = $("#lr-cats-chart");
    const metaEl = $("#lr-cats-meta");
    if (!sumEl || !chartEl) return;

    const cats = (cw && cw.cats) || [];
    if (cw && cw.split_weight != null && metaEl) {
      metaEl.innerHTML = `Auto-split at <strong>${cw.split_weight} lbs</strong> — heavier = <strong>${esc(cw.heavy_name || "Gholi")}</strong>, lighter = <strong>${esc(cw.light_name || "Coco")}</strong>.`;
    }

    const colors = ["#f59e0b", "#2dd4bf"];
    sumEl.innerHTML = cats
      .map((c, idx) => {
        const deltaStr =
          c.delta != null && c.count >= 2
            ? `${c.delta >= 0 ? "+" : ""}${c.delta.toFixed(2)} lbs`
            : "Needs 2+ visits";
        return `
        <div class="lr-gauge-box" style="border-left:3px solid ${colors[idx % 2]}">
          <div class="lr-gauge-head">
            <span>🐾 ${esc(c.name)} (${esc(c.role)})</span>
            <strong style="color:${colors[idx % 2]}">${c.latest != null ? `${c.latest} lbs` : "—"}</strong>
          </div>
          <span class="muted small">Avg: ${c.avg != null ? `${c.avg} lbs` : "—"} • Trend: ${esc(deltaStr)} • ${c.count} reading(s)</span>
        </div>`;
      })
      .join("");

    const allPts = cats.flatMap((c) => c.points || []);
    if (!allPts.length) {
      chartEl.innerHTML = `<p class="muted small center-text" style="padding:16px 0">Weight trend chart will appear automatically as Gholi and Coco visit the Litter-Robot 4.</p>`;
      return;
    }

    const W = 640, H = 185, padL = 46, padR = 16, padT = 16, padB = 28;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const allWs = allPts.map((p) => p.w);
    const minW = Math.max(0, Math.floor(Math.min(...allWs) - 1));
    const maxW = Math.ceil(Math.max(...allWs) + 1);
    const span = Math.max(2, maxW - minW);

    const allTimes = Array.from(new Set(allPts.map((p) => p.t))).sort();
    const xForTime = (t) => {
      if (allTimes.length <= 1) return padL + plotW / 2;
      const idx = allTimes.indexOf(t);
      return padL + (idx / (allTimes.length - 1)) * plotW;
    };
    const yAt = (w) => padT + plotH - ((w - minW) / span) * plotH;

    const gridSvg = [maxW, (minW + maxW) / 2, minW]
      .map((tv) => {
        const y = yAt(tv).toFixed(1);
        return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="#263554" stroke-dasharray="3,4" stroke-width="1"/>
                <text x="${padL - 6}" y="${(Number(y) + 4).toFixed(1)}" text-anchor="end" fill="#94a3b8" font-size="11">${tv.toFixed(1)}</text>`;
      })
      .join("");

    const seriesSvg = cats
      .map((c, idx) => {
        const col = colors[idx % 2];
        const pts = (c.points || []).map((p) => [xForTime(p.t), yAt(p.w), p]);
        if (!pts.length) return "";
        const line = pts.length >= 2 ? `<path d="${pts.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ")}" fill="none" stroke="${col}" stroke-width="2.5" stroke-linejoin="round"/>` : "";
        const dots = pts.map(([x, y, p]) => `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4" fill="${col}"><title>${esc(c.name)}: ${p.w} lbs (${esc(formatLocalShortTime(p.t))})</title></circle>`).join("");
        return line + dots;
      })
      .join("");

    const firstLbl = formatLocalShortTime(allTimes[0]);
    const lastLbl = allTimes.length >= 2 ? formatLocalShortTime(allTimes[allTimes.length - 1]) : "";
    chartEl.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Gholi and Coco weight trend chart">
      ${gridSvg}
      ${seriesSvg}
      <text x="${padL}" y="${H - 8}" fill="#94a3b8" font-size="11">${esc(firstLbl)}</text>
      ${lastLbl ? `<text x="${W - padR}" y="${H - 8}" text-anchor="end" fill="#94a3b8" font-size="11">${esc(lastLbl)}</text>` : ""}
    </svg>`;
  }

  function renderLitterRobot(data) {
    renderCatWeights(data.cat_weights || {});
    const installBanner = $("#lr-install-banner");
    if (installBanner) installBanner.style.display = data.installed ? "none" : "block";

    const userInput = $("#lr-username");
    if (userInput && document.activeElement !== userInput && data.username) {
      userInput.value = data.username;
    }
    $("#lr-alerts-enabled").checked = data.alerts_enabled !== false;
    $("#lr-drawer-pct").value = String(data.alert_drawer_pct || 85);
    $("#btn-lr-disconnect").classList.toggle("hidden", !data.configured);

    const meta = $("#lr-status-meta");
    if (data.error) {
      meta.textContent = `Error: ${data.error}`;
    } else if (data.updated_at) {
      meta.textContent = `Connected as ${data.username} • Last synced: ${data.updated_at}`;
    } else if (!data.configured) {
      meta.textContent = "Enter your Whisker (Litter-Robot) email and password below to connect.";
    }

    const wrap = $("#lr-robots-wrap");
    const robots = data.robots || [];
    if (!data.configured) {
      wrap.innerHTML = "";
      return;
    }
    if (!robots.length) {
      wrap.innerHTML = `<div class="card"><p class="muted">${data.error ? esc(data.error) : "No Litter-Robot devices found on this Whisker account."}</p></div>`;
      return;
    }

    wrap.innerHTML = robots
      .map((r) => {
        const waste = r.waste_drawer_level != null ? r.waste_drawer_level : 0;
        const wasteLvl = r.is_waste_drawer_full || waste >= (data.alert_drawer_pct || 85) ? "crit" : waste >= 70 ? "warn" : "ok";
        const litter = r.litter_level != null ? r.litter_level : null;
        const litterLvl = litter != null ? (litter <= 25 ? "warn" : "ok") : "";
        const statusCls = !r.is_online || r.is_waste_drawer_full ? "pill-bad" : "pill-ok";
        const weightStr = r.pet_weight != null ? `${r.pet_weight} lbs` : "—";
        const avgCycles = r.insight && r.insight.average_cycles != null ? `${r.insight.average_cycles}/day` : "—";

        const days = (r.insight && r.insight.days) || [];
        const maxDay = Math.max(1, ...days.map((d) => d.cycles || 0));
        const chartHtml = days.length
          ? `<div class="lr-chart">${days
              .map((d) => {
                const hPct = Math.max(10, Math.round(((d.cycles || 0) / maxDay) * 100));
                return `<div class="lr-chart-col" title="${esc(d.label)}: ${d.cycles} cycles">
                  <span class="lr-chart-lbl">${d.cycles}</span>
                  <div class="lr-chart-bar" style="height:${hPct}%"></div>
                  <span class="lr-chart-lbl">${esc(d.label)}</span>
                </div>`;
              })
              .join("")}</div>`
          : "";

        const histHtml = (r.history || []).length
          ? `<div class="lr-history-list">${r.history
              .slice(0, 8)
              .map(
                (h) => `<div class="lr-history-row"><span>${esc(h.action)}</span><span class="muted">${esc(h.timestamp)}</span></div>`
              )
              .join("")}</div>`
          : `<p class="muted small mt-xs">No recent activity reported yet.</p>`;

        const waitOpts = [3, 7, 15, 25, 30]
          .map((m) => `<option value="${m}" ${r.wait_time_minutes === m ? "selected" : ""}>Wait: ${m} min</option>`)
          .join("");

        return `
        <div class="card">
          <div class="card-header">
            <div>
              <h2>🐱 ${esc(r.name)}</h2>
              <p class="muted small">${esc(r.model)}${r.firmware ? ` • FW ${esc(r.firmware)}` : ""}${r.serial ? ` • ${esc(r.serial)}` : ""}</p>
            </div>
            <span class="pill ${statusCls}">${esc(r.is_online ? r.status_text : "OFFLINE")}</span>
          </div>

          <div class="lr-gauges">
            <div class="lr-gauge-box">
              <div class="lr-gauge-head"><span>Waste Drawer</span><strong>${r.waste_drawer_level != null ? `${waste}%` : "—"}</strong></div>
              <div class="lr-bar-track"><div class="lr-bar-fill ${wasteLvl}" style="width:${Math.min(100, Math.max(0, waste))}%"></div></div>
            </div>
            <div class="lr-gauge-box">
              <div class="lr-gauge-head"><span>Clean Litter</span><strong>${litter != null ? `${litter}%` : esc(r.litter_level_state || "—")}</strong></div>
              <div class="lr-bar-track"><div class="lr-bar-fill ${litterLvl}" style="width:${litter != null ? Math.min(100, Math.max(0, litter)) : 0}%"></div></div>
            </div>
            <div class="lr-gauge-box">
              <div class="lr-gauge-head"><span>Last Cat Weight</span><strong>${esc(weightStr)}</strong></div>
              <span class="muted small">7-Day Avg: ${esc(avgCycles)}${r.cycle_count != null ? ` • Total: ${r.cycle_count}` : ""}</span>
            </div>
          </div>

          <div class="lr-controls">
            <button type="button" class="btn btn-primary btn-sm" data-lr-act="clean" data-lr-id="${esc(r.id)}">🌀 Start Clean Cycle</button>
            <button type="button" class="btn ${r.night_light_enabled ? "btn-primary" : "btn-ghost"} btn-sm" data-lr-act="night_light" data-lr-val="${r.night_light_enabled ? "0" : "1"}" data-lr-id="${esc(r.id)}">💡 Night Light: ${r.night_light_enabled ? "ON" : "OFF"}</button>
            <button type="button" class="btn ${r.panel_lock_enabled ? "btn-primary" : "btn-ghost"} btn-sm" data-lr-act="panel_lock" data-lr-val="${r.panel_lock_enabled ? "0" : "1"}" data-lr-id="${esc(r.id)}">🔒 Panel Lock: ${r.panel_lock_enabled ? "ON" : "OFF"}</button>
            <button type="button" class="btn ${r.sleep_mode_enabled ? "btn-primary" : "btn-ghost"} btn-sm" data-lr-act="sleep_mode" data-lr-val="${r.sleep_mode_enabled ? "0" : "1"}" data-lr-id="${esc(r.id)}">🌙 Sleep: ${r.sleep_mode_enabled ? "ON" : "OFF"}</button>
            <select data-lr-wait="${esc(r.id)}" aria-label="Clean cycle wait time">${waitOpts}</select>
          </div>

          ${chartHtml ? `<div class="mt"><h3 class="small muted">7-Day Clean Cycles</h3>${chartHtml}</div>` : ""}
          <div class="mt"><h3 class="small muted">Recent Activity</h3>${histHtml}</div>
        </div>`;
      })
      .join("");

    wrap.querySelectorAll("button[data-lr-act]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const rid = btn.dataset.lrId;
        const act = btn.dataset.lrAct;
        const val = btn.dataset.lrVal !== undefined ? btn.dataset.lrVal === "1" : null;
        btn.disabled = true;
        try {
          const updated = await api("/api/litterrobot/action", {
            method: "POST",
            json: { robot_id: rid, action: act, value: val },
          });
          renderLitterRobot(updated);
          showToast(`Sent '${act}' command to Litter-Robot!`);
        } catch (err) {
          showToast(err.message, true);
        } finally {
          btn.disabled = false;
        }
      });
    });

    wrap.querySelectorAll("select[data-lr-wait]").forEach((sel) => {
      sel.addEventListener("change", async () => {
        try {
          const updated = await api("/api/litterrobot/action", {
            method: "POST",
            json: { robot_id: sel.dataset.lrWait, action: "wait_time", value: parseInt(sel.value, 10) },
          });
          renderLitterRobot(updated);
          showToast(`Updated cycle wait time to ${sel.value} min!`);
        } catch (err) {
          showToast(err.message, true);
        }
      });
    });
  }

  async function loadLitterRobot(force = false) {
    try {
      const data = await api(force ? "/api/litterrobot/status?refresh=1" : "/api/litterrobot/status");
      renderLitterRobot(data);
    } catch (err) {
      if (force) showToast(err.message, true);
    }
  }

  $("#btn-lr-refresh").addEventListener("click", () => loadLitterRobot(true));
  $("#lr-config-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("#btn-lr-save");
    btn.disabled = true;
    btn.textContent = "Connecting…";
    try {
      const res = await api("/api/litterrobot/config", {
        method: "POST",
        json: {
          username: $("#lr-username").value.trim(),
          password: $("#lr-password").value.trim(),
          alerts_enabled: $("#lr-alerts-enabled").checked,
          alert_drawer_pct: parseInt($("#lr-drawer-pct").value || "85", 10),
        },
      });
      $("#lr-password").value = "";
      renderLitterRobot(res);
      showToast(res.error ? `Saved (error: ${res.error})` : "Connected to Litter-Robot!", Boolean(res.error));
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "Save & Connect";
    }
  });

  $("#btn-lr-disconnect").addEventListener("click", async () => {
    if (!confirm("Sign out of your Whisker account on this Pi?")) return;
    try {
      const res = await api("/api/litterrobot/config", { method: "POST", json: { clear_credentials: true } });
      $("#lr-username").value = "";
      $("#lr-password").value = "";
      renderLitterRobot(res);
      showToast("Signed out of Whisker account.");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // -------------------- Pi System Health Bar --------------------
  function setHealthItem(sel, text, level = "") {
    const el = $(sel);
    if (!el) return;
    el.textContent = text;
    el.className = level ? `health-item ${level}` : "health-item";
  }

  async function loadSystemHealth() {
    const h = await api("/api/system/health");
    if (h.cpu_temp_c != null) {
      const lvl = h.cpu_temp_c >= 80 ? "crit" : h.cpu_temp_c >= 70 ? "warn" : "ok";
      setHealthItem("#health-temp", `🌡 CPU: ${h.cpu_temp_c.toFixed(1)}°C`, lvl);
    } else {
      setHealthItem("#health-temp", "🌡 CPU: N/A");
    }

    const mem = h.memory || {};
    if (mem.available && mem.pct != null) {
      const lvl = mem.pct >= 90 ? "crit" : mem.pct >= 80 ? "warn" : "ok";
      const totalStr = mem.total_mb >= 1024 ? `${(mem.total_mb / 1024).toFixed(1)}G` : `${mem.total_mb}M`;
      setHealthItem("#health-ram", `🧠 RAM: ${mem.used_mb}M/${totalStr} (${Math.round(mem.pct)}%)`, lvl);
    } else {
      setHealthItem("#health-ram", "🧠 RAM: N/A");
    }

    const disk = h.disk || {};
    if (disk.available && disk.pct != null) {
      const lvl = disk.pct >= 90 ? "crit" : disk.pct >= 80 ? "warn" : "ok";
      setHealthItem("#health-disk", `💾 SD: ${disk.used_gb}/${disk.total_gb} GB (${Math.round(disk.pct)}%)`, lvl);
    } else {
      setHealthItem("#health-disk", "💾 SD: N/A");
    }

    const usb = h.usb || {};
    const usbEl = $("#health-usb");
    if (usbEl) {
      if (usb.mounted && usb.pct != null) {
        const lvl = usb.pct >= 90 ? "crit" : usb.pct >= 80 ? "warn" : "ok";
        usbEl.classList.remove("hidden");
        usbEl.textContent = `💽 USB: ${usb.used_gb}/${usb.total_gb} GB (${Math.round(usb.pct)}%) ▸`;
        usbEl.className = `health-item health-btn ${lvl}`;
      } else {
        usbEl.classList.add("hidden");
      }
    }

    const thr = h.throttled || {};
    if (thr.available) {
      setHealthItem("#health-power", `⚡ Power: ${thr.summary}`, thr.status || "ok");
    } else {
      setHealthItem("#health-power", "⚡ Power: OK", "ok");
    }

    const l2r = h.log2ram || {};
    const l2rEl = $("#health-log2ram");
    if (l2rEl) {
      if (l2r.active && l2r.pct != null) {
        const lvl = l2r.pct >= 90 ? "crit" : l2r.pct >= 75 ? "warn" : "ok";
        l2rEl.classList.remove("hidden");
        setHealthItem("#health-log2ram", `🪵 Log2RAM: ${l2r.used_mb}/${l2r.total_mb}M (${Math.round(l2r.pct)}%)`, lvl);
      } else {
        l2rEl.classList.add("hidden");
      }
    }

    const loadPart = h.load_1m != null ? ` • Load ${h.load_1m.toFixed(2)}` : "";
    setHealthItem("#health-uptime", `⏱ Up: ${h.uptime_human || "—"}${loadPart}`);
  }

  // -------------------- USB Drive Explorer Modal --------------------
  let usbCurrentPath = "";
  let usbParentPath = null;

  async function loadUsbFiles(relPath = "") {
    const listEl = $("#usb-file-list");
    listEl.textContent = "Loading USB files…";
    try {
      const data = await api(`/api/usb/files?path=${encodeURIComponent(relPath)}`);
      usbCurrentPath = data.rel_path || "";
      usbParentPath = data.parent_path;
      const u = data.usage || {};
      const usageTxt = u.available ? ` • ${u.used_gb}/${u.total_gb} GB (${Math.round(u.pct || 0)}%)` : "";
      $("#usb-modal-path").textContent = `${data.mount_point}${usbCurrentPath ? `/${usbCurrentPath}` : ""}${usageTxt}`;
      $("#btn-usb-up").classList.toggle("hidden", usbParentPath === null);

      const entries = data.entries || [];
      if (!data.mounted) {
        listEl.innerHTML = `<p class="muted small">USB drive is not mounted at ${esc(data.mount_point)}.</p>`;
        return;
      }
      if (!entries.length) {
        listEl.innerHTML = `<p class="muted small">This folder is empty.</p>`;
        return;
      }

      listEl.innerHTML = entries
        .map((e) => {
          const icon = e.is_dir ? "📁" : "📄";
          const actionBtn = e.is_dir
            ? `<button type="button" class="btn btn-ghost btn-sm" data-usb-open="${esc(e.rel_path)}">Open</button>`
            : `<a class="btn btn-ghost btn-sm" href="/api/usb/download?path=${encodeURIComponent(e.rel_path)}" style="text-decoration:none">⬇</a>`;
          return `
          <div class="usb-row">
            <div class="usb-row-main">
              <span>${icon}</span>
              <span class="usb-name" title="${esc(e.name)}">${esc(e.name)}</span>
            </div>
            <div class="usb-row-meta">
              <span>${esc(e.size_human)}</span>
              <span>${esc(e.modified_at)}</span>
              ${actionBtn}
            </div>
          </div>`;
        })
        .join("");

      listEl.querySelectorAll("button[data-usb-open]").forEach((btn) => {
        btn.addEventListener("click", () => loadUsbFiles(btn.dataset.usbOpen));
      });
    } catch (err) {
      listEl.innerHTML = `<p class="muted small">Error: ${esc(err.message)}</p>`;
    }
  }

  $("#health-usb").addEventListener("click", () => {
    $("#usb-modal").classList.remove("hidden");
    loadUsbFiles("");
  });
  $("#btn-close-usb").addEventListener("click", () => $("#usb-modal").classList.add("hidden"));
  $("#btn-usb-refresh").addEventListener("click", () => loadUsbFiles(usbCurrentPath));
  $("#btn-usb-backup").addEventListener("click", async () => {
    const btn = $("#btn-usb-backup");
    btn.disabled = true;
    btn.textContent = "Backing up…";
    try {
      const res = await api("/api/usb/backup", { method: "POST", json: {} });
      showToast(`Backup saved: ${res.filename} (${res.size_human})`);
      loadUsbFiles("backups");
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "💾 Backup Now";
    }
  });
  $("#btn-usb-up").addEventListener("click", () => {
    if (usbParentPath !== null) loadUsbFiles(usbParentPath);
  });

  $("#btn-close-dev-modal").addEventListener("click", () => $("#device-modal").classList.add("hidden"));
  $("#device-alias-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      lastNetworkData = await api("/api/network/alias", {
        method: "POST",
        json: {
          mac: $("#dev-modal-mac").value,
          name: $("#dev-modal-name").value.trim(),
          category: $("#dev-modal-category").value,
        },
      });
      $("#device-modal").classList.add("hidden");
      renderNetworkView();
      showToast("Saved device label!");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  async function refreshAll() {
    try {
      const ok = await checkAuthState();
      if (!ok) return;
      await Promise.all([
        loadGallery(),
        loadVpnStatus(),
        loadMonitor(),
        loadSystemHealth(),
        loadAranet(false).catch(() => {}),
        loadGovee(false).catch(() => {}),
        loadLitterRobot(false).catch(() => {}),
      ]);
    } catch (_err) {
      // Handled by api()
    }
  }

  refreshAll();
  setInterval(() => {
    loadVpnStatus().catch(() => {});
    loadMonitor().catch(() => {});
    loadSystemHealth().catch(() => {});
    if (activeTab === "network") {
      loadNetwork(false).catch(() => {});
    }
    if (activeTab === "aranet") {
      loadAranet(false).catch(() => {});
    }
    if (activeTab === "govee") {
      loadGovee(false).catch(() => {});
    }
    if (activeTab === "litterrobot") {
      loadLitterRobot(false).catch(() => {});
    }
  }, 10000);
})();
