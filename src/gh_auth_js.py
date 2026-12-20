"""Browser-side GitHub device-flow login.

Shinylive runs Python in a Web Worker, which has no window/document, so it
can't open tabs or touch the clipboard. This script runs on the page itself
instead, and reports its state to Python as input.gh_auth().
"""

GH_AUTH_JS = r"""
(() => {
  if (window.__recipeGhAuth) return; // never install twice: two copies would each start a login
  window.__recipeGhAuth = true;

  const RELAY = "https://recipe-pr-relay.p-crain.workers.dev";
  const MAX_ERRORS = 3;

  let run = null; // { ctl, tab, navigated, timer } while a login is in progress
  let state = { status: "idle" };

  const set = (next) => {
    state = next;
    if (window.Shiny && Shiny.setInputValue) Shiny.setInputValue("gh_auth", state);
  };

  async function postJson(path, body, signal) {
    const resp = await fetch(RELAY + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
      signal,
    });
    const text = await resp.text();
    let data = {};
    try { data = JSON.parse(text); } catch (_) {}
    if (!data || typeof data !== "object") data = {};
    // Not JSON (e.g. a plain-text or HTML error page): keep the start of it so errors can show it.
    if (!data.error && !data.access_token && text) data._text = text.slice(0, 120);
    data._status = resp.status;
    console.debug("[gh-auth]", new Date().toISOString().slice(11, 19), path, "->", resp.status, data.error || data._text || "");
    return data;
  }

  // Stop everything: abort the in-flight request and cancel the next poll.
  function stop() {
    if (!run) return;
    run.ctl.abort();
    clearTimeout(run.timer);
    run = null;
  }

  function closeUnusedTab(r) {
    if (r && r.tab && !r.navigated) {
      try { r.tab.close(); } catch (_) {}
    }
  }

  function fail(message) {
    const r = run;
    stop();
    closeUnusedTab(r);
    set({ status: "error", message });
  }

  function poll(mine, flow) {
    let interval = Math.max(Number(flow.interval) || 5, 5) * 1000;
    const deadline = Date.now() + (Number(flow.expires_in) || 900) * 1000;
    let errors = 0;

    const tick = async () => {
      if (run !== mine) return;
      if (Date.now() >= deadline) {
        return fail("The login code expired. Click Connect GitHub Account to try again.");
      }
      try {
        const r = await postJson("/device/token", { device_code: flow.device_code }, mine.ctl.signal);
        if (run !== mine) return;

        if (r.access_token) {
          stop();
          return set({ status: "connected", token: r.access_token });
        }
        if (r._status === 429) {
          return fail("Rate limited (HTTP 429) while waiting for approval: " + (r.error_description || r.error || r._text || "no detail given") + ". Wait a minute, then try again.");
        }
        // An error status with no GitHub error code (e.g. the relay is down) counts as a failed attempt.
        if (r._status >= 400 && !r.error) throw new Error("HTTP " + r._status);
        errors = 0;
        if (r.error === "slow_down") {
          interval += 5000; // GitHub's spec: add 5 seconds
        } else if (r.error && r.error !== "authorization_pending") {
          return fail(r.error_description || r.error);
        }
      } catch (e) {
        if (e.name === "AbortError" || run !== mine) return;
        if (++errors >= MAX_ERRORS) return fail("Lost contact with the login service: " + e.message);
      }
      // Next poll is scheduled only after this one finishes, so requests never overlap.
      mine.timer = setTimeout(tick, interval);
    };
    mine.timer = setTimeout(tick, interval);
  }

  async function connect() {
    if (run) return; // already in progress: ignore repeat clicks

    // Has to happen synchronously inside the click, or popup blockers refuse it.
    const tab = window.open("", "_blank");
    const mine = (run = { ctl: new AbortController(), tab, navigated: false, timer: null });
    set({ status: "requesting" });

    try {
      const flow = await postJson("/device/code", {}, mine.ctl.signal);
      if (run !== mine) return;

      if (flow._status >= 400 || !flow.device_code || !flow.user_code || !flow.verification_uri) {
        return fail("Could not start GitHub login (HTTP " + flow._status + "): " + (flow.error_description || flow.error || flow._text || "no detail given"));
      }

      if (tab && !tab.closed) {
        try { tab.opener = null; } catch (_) {}
        tab.location.href = flow.verification_uri;
        mine.navigated = true;
      }
      // Best effort; the Copy Code button is the reliable path.
      if (navigator.clipboard) navigator.clipboard.writeText(flow.user_code).catch(() => {});

      set({ status: "waiting", user_code: flow.user_code, verification_uri: flow.verification_uri });
      poll(mine, flow);
    } catch (e) {
      if (e.name === "AbortError" || run !== mine) return;
      fail("Failed to start GitHub login: " + e.message);
    }
  }

  function cancel() {
    const r = run;
    stop();
    closeUnusedTab(r);
    set({ status: "idle" });
  }

  function disconnect() {
    stop();
    set({ status: "idle" });
  }

  function copyCode(btn) {
    const code = btn.dataset.ghCopy;
    if (!navigator.clipboard) { btn.textContent = "Select and copy the code"; return; }
    navigator.clipboard.writeText(code).then(
      () => { btn.textContent = "Copied!"; },
      () => { btn.textContent = "Copy failed - select the code"; }
    );
  }

  document.addEventListener("click", (e) => {
    const t = e.target.closest("#btn_gh_connect, #btn_gh_cancel, #btn_gh_disconnect, [data-gh-copy]");
    if (!t || t.disabled) return;
    if (t.id === "btn_gh_connect") connect();
    else if (t.id === "btn_gh_cancel") cancel();
    else if (t.id === "btn_gh_disconnect") disconnect();
    else copyCode(t);
  });

  window.addEventListener("pagehide", stop);
})();
"""
