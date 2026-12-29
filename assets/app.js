import { shortHash } from "./crypto.js";
import { merkleProof, verifyMerkleProof } from "./ledger.js";
import {
  DEMO_ACCOUNTS,
  BallotError,
  seedDemoState,
  loadState,
  saveState,
  authenticate,
  makeSession,
  sessionValid,
  noteLoginFailure,
  noteLogin,
  noteLogout,
  registerVoter,
  castVote,
  minePending,
  getVoterBallot,
  setElectionStatus,
  addCandidate,
  updateElectionSetting,
  getTallies,
  electionSummary,
  verifyState,
  tamperDrill,
  verifyPublicLedger,
  createBackup,
  exportPublic,
  appendAudit,
} from "./state.js";
import { initHeroCanvas, stopHeroCanvas, animateCounters, confetti } from "./animations.js";

const viewRoot = document.getElementById("view-root");
const authDialog = document.getElementById("auth-dialog");
const authBody = document.getElementById("auth-body");
const miningDialog = document.getElementById("mining-dialog");
const miningBody = document.getElementById("mining-body");
const toastHost = document.getElementById("toasts");

const MAX_LOGIN_ATTEMPTS = 5;
const LOCKOUT_MS = 60_000;

const app = {
  state: null,
  session: null,
  view: "home",
  verification: null,
  verifiedAt: null,
  selectedCandidate: null,
  selectedBlock: null,
  chainSearch: "",
  drill: null,
  fileVerify: null,
  authTarget: "home",
  authTab: "signin",
  authBusy: false,
  busy: false,
  menuOpen: false,
  loginAttempts: new Map(),
  celebratingAt: null,
  bootError: null,
  miningOpen: false,
};

// ─── Tiny helpers ───────────────────────────────────────────────────────────

const ICONS = {
  vote: '<path d="M5 12.5l4 4L19 7"/><path d="M4 20h16"/>',
  shield: '<path d="M12 3 5 6v6c0 4.2 2.8 7.4 7 9 4.2-1.6 7-4.8 7-9V6Z"/><path d="m9 12 2.2 2.2L15.5 10"/>',
  lock: '<rect x="5" y="10" width="14" height="11" rx="2.5"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="m11 12 8-8"/><path d="m16 7 3 3"/><path d="m19 4 2 2"/>',
  cube: '<path d="m12 2.8 8 4.6v9.2l-8 4.6-8-4.6V7.4Z"/><path d="m4 7.4 8 4.6 8-4.6"/><path d="M12 12v9.2"/>',
  link: '<path d="M10 13.5a4 4 0 0 0 5.7 0l2.8-2.8a4 4 0 0 0-5.7-5.7L11.4 6.4"/><path d="M14 10.5a4 4 0 0 0-5.7 0l-2.8 2.8a4 4 0 0 0 5.7 5.7l1.4-1.4"/>',
  hash: '<path d="M5 9h14"/><path d="M5 15h14"/><path d="M10 4 8 20"/><path d="M16 4l-2 16"/>',
  spark: '<path d="m12 3 1.8 6.2L20 11l-6.2 1.8L12 19l-1.8-6.2L4 11l6.2-1.8Z"/>',
  arrow: '<path d="M4 12h15"/><path d="m13 6 6 6-6 6"/>',
  arrowUpRight: '<path d="M7 17 17 7"/><path d="M8 7h9v9"/>',
  download: '<path d="M12 4v12"/><path d="m7 11 5 5 5-5"/><path d="M5 20h14"/>',
  upload: '<path d="M12 16V4"/><path d="m7 9 5-5 5 5"/><path d="M5 20h14"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-6.5 8-6.5s8 2.5 8 6.5"/>',
  close: '<path d="m6 6 12 12"/><path d="m18 6-12 12"/>',
  copy: '<rect x="8" y="8" width="11" height="11" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
  check: '<path d="m5 12 4.2 4.2L19 6.5"/>',
  alert: '<path d="M12 3 2.8 19h18.4Z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 8h.01"/>',
  file: '<path d="M6 3h8l4 4v14H6Z"/><path d="M14 3v5h5"/><path d="M9 13h6"/><path d="M9 17h4"/>',
  play: '<path d="M8 5v14l11-7Z"/>',
  flag: '<path d="M5 21V4"/><path d="M5 5c4-2.5 7 2.5 11 0v9c-4 2.5-7-2.5-11 0"/>',
  chart: '<path d="M4 20V4"/><path d="M4 20h16"/><path d="m7 15 4-5 3 3 5-7"/>',
  zap: '<path d="M13 2 4 14h7l-1 8 9-12h-7Z"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  server: '<rect x="4" y="4" width="16" height="7" rx="2"/><rect x="4" y="13" width="16" height="7" rx="2"/><path d="M8 7.5h.01"/><path d="M8 16.5h.01"/>',
  fingerprint: '<path d="M12 10a3 3 0 0 0-3 3c0 3 1 5 1 7"/><path d="M12 10a3 3 0 0 1 3 3c0 2-.4 4-.8 5"/><path d="M7 8a7 7 0 0 1 11 2"/><path d="M5 11a9 9 0 0 1 2-5"/><path d="M16 19c.6-2 1-4.5 1-6"/>',
};

function icon(name, size = 18) {
  return `<svg class="icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ICONS.info}</svg>`;
}

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function short(value, head = 10, tail = 6) {
  return shortHash(String(value || ""), head, tail);
}

function formatDate(ts, { withTime = true } = {}) {
  const date = new Date(ts);
  if (Number.isNaN(date.getTime())) return "—";
  const datePart = date.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  if (!withTime) return datePart;
  return `${datePart} · ${date.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })}`;
}

function timeAgo(ts) {
  const diff = Date.now() - Number(ts || 0);
  if (!Number.isFinite(diff)) return "—";
  if (diff < 60_000) return "just now";
  const minutes = Math.floor(diff / 60_000);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

function initials(name) {
  return String(name || "?")
    .split(/\s+/)
    .map((part) => part[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
}

function roleLabel(role) {
  return { admin: "Admin", officer: "Officer", voter: "Voter", public: "Public", protocol: "Protocol", system: "Protocol" }[role] || role;
}

function statusLabel(status) {
  return {
    draft: "Draft",
    open: "Voting open",
    paused: "Voting paused",
    ended: "Voting closed",
    declared: "Result declared",
  }[status] || status;
}

function statusShort(status) {
  return { draft: "Draft", open: "Open", paused: "Paused", ended: "Closed", declared: "Declared" }[status] || status;
}

function partyColor(candidate, index = 0) {
  const color = candidate?.color;
  return /^#[0-9a-f]{6}$/i.test(color || "") ? color : ["#5ee7f7", "#a78bfa", "#ff5fd2", "#ffcb6b"][index % 4];
}

function candidateById(id) {
  return app.state?.candidates.find((candidate) => candidate.id === id) || null;
}

function toast(message, tone = "info") {
  while (toastHost.children.length >= 3) toastHost.firstElementChild.remove();
  const node = document.createElement("div");
  node.className = `toast toast-${tone}`;
  node.innerHTML = `${icon(tone === "error" ? "alert" : tone === "success" ? "check" : "info", 15)}<span>${esc(message)}</span>`;
  toastHost.appendChild(node);
  requestAnimationFrame(() => node.classList.add("show"));
  window.setTimeout(() => {
    node.classList.remove("show");
    window.setTimeout(() => node.remove(), 300);
  }, 4000);
}

function downloadFile(filename, content, type = "application/json") {
  const blob = new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1200);
}

async function copyText(text, label = "Copied") {
  try {
    await navigator.clipboard.writeText(String(text));
    toast(label, "success");
  } catch {
    const area = document.createElement("textarea");
    area.value = String(text);
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try {
      document.execCommand("copy");
      toast(label, "success");
    } catch {
      toast("Copy failed — select the text manually.", "error");
    }
    area.remove();
  }
}

// ─── Persist + verification ─────────────────────────────────────────────────

function persist() {
  const ok = saveState(app.state);
  if (!ok) toast("Storage is blocked in this browser; changes will not survive a reload.", "error");
  return ok;
}

async function refreshVerification() {
  if (!app.state) return;
  try {
    app.verification = await verifyState(app.state);
    app.verifiedAt = Date.now();
  } catch {
    app.verification = null;
  }
}

function handleError(error) {
  if (error instanceof BallotError && error.code === "session-expired") {
    expireSession("Your session expired. Sign in again to continue.");
    return;
  }
  toast(error?.message || "Something went wrong.", "error");
}

function expireSession(message = "Session expired. Sign in again.") {
  if (app.session) {
    noteLogout(app.state, app.session, Date.now());
    persist();
    app.session = null;
    refreshVerification().then(() => {
      syncTopbar();
      if (["vote", "console"].includes(app.view)) renderView({ scroll: false });
      if (app.state) openAuth(app.view === "console" ? "console" : "vote");
    });
  }
  toast(message, "info");
}

// ─── Routing + topbar ───────────────────────────────────────────────────────

const VIEWS = ["home", "vote", "results", "chain", "security", "console"];

function currentHashView() {
  const raw = String(location.hash || "").replace(/^#\/?/, "").split("?")[0];
  return VIEWS.includes(raw) ? raw : "home";
}

function navigate(view, { replace = false } = {}) {
  const target = `#/${VIEWS.includes(view) ? view : "home"}`;
  if (location.hash === target) {
    renderView({ scroll: true });
    return;
  }
  if (replace) history.replaceState(null, "", target);
  else location.hash = target;
  if (replace) renderView({ scroll: true });
}

function syncTopbar() {
  if (!app.state) return;
  const status = app.state.election.status;
  const pill = document.getElementById("election-pill");
  if (pill) {
    pill.className = `election-pill status-${status}`;
    pill.innerHTML = `<i></i><span>${esc(statusLabel(status))}</span>`;
  }
  document.querySelectorAll("[data-nav]").forEach((link) => {
    const active = link.dataset.nav === app.view;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  const consoleLink = document.getElementById("nav-console");
  const canConsole = app.session && ["officer", "admin"].includes(app.session.role);
  if (consoleLink) consoleLink.hidden = !canConsole;

  const slot = document.getElementById("auth-slot");
  if (slot) {
    if (app.session) {
      const user = app.session;
      slot.innerHTML = `<div class="user-chip" title="${esc(user.email)}">
          <span class="user-avatar" aria-hidden="true">${esc(initials(user.name))}</span>
          <span class="user-copy"><strong>${esc(user.name.split(" ")[0])}</strong><small>${esc(roleLabel(user.role))}</small></span>
        </div>
        <button class="btn btn-ghost btn-sm signout-btn" type="button" data-action="logout">Sign out</button>`;
    } else {
      const target = ["vote", "console"].includes(app.view) ? app.view : "home";
      slot.innerHTML = `<button class="btn btn-primary btn-sm" type="button" data-action="open-auth" data-target="${target}">${icon("lock", 14)} Sign in</button>`;
    }
  }

  const toggle = document.querySelector("[data-action='toggle-menu']");
  if (toggle) {
    toggle.setAttribute("aria-expanded", String(app.menuOpen));
    toggle.classList.toggle("open", app.menuOpen);
  }
  const menu = document.getElementById("mobile-menu");
  if (menu) {
    menu.hidden = !app.menuOpen;
    menu.innerHTML = app.menuOpen ? mobileMenuHtml() : "";
  }
}

function mobileMenuHtml() {
  return `<div class="mobile-nav">
      ${VIEWS.filter((view) => view !== "console" || (app.session && ["officer", "admin"].includes(app.session.role)))
        .map((view) => `<a href="#/${view}" class="${app.view === view ? "active" : ""}">${view === "home" ? "Home" : view === "vote" ? "Vote" : view === "results" ? "Results" : view === "chain" ? "Ledger" : view === "security" ? "Security" : "Console"}</a>`)
        .join("")}
    </div>
    <div class="mobile-auth">
      ${app.session ? `<span class="fine">Signed in as ${esc(app.session.name)} · ${esc(roleLabel(app.session.role))}</span><button class="btn btn-ghost btn-sm" type="button" data-action="logout">Sign out</button>` : `<button class="btn btn-primary btn-sm" type="button" data-action="open-auth" data-target="home">Sign in</button>`}
    </div>`;
}

function setMenu(open) {
  app.menuOpen = open;
  syncTopbar();
}

// ─── Auth dialog ────────────────────────────────────────────────────────────

function demoCardHtml() {
  return `<div class="demo-access">
    <div class="demo-head"><span class="kicker">DEMO IDENTITIES</span><span class="fine">one click · real keys</span></div>
    <div class="demo-grid">
      ${[
        ["voter", "Voter", "Cast a signed ballot", "vote"],
        ["officer", "Officer", "Run the election", "console"],
        ["admin", "Admin", "Settings, backup, reset", "console"],
      ]
        .map(
          ([role, label, note]) => `<button class="demo-btn" type="button" data-action="demo-login" data-role="${role}">
            <span class="demo-icon">${icon(role === "voter" ? "vote" : role === "officer" ? "flag" : "key", 17)}</span>
            <span class="demo-copy"><strong>${label}</strong><em>${note}</em><small>${esc(DEMO_ACCOUNTS[role].email)}</small></span>
            ${icon("arrow", 14)}
          </button>`,
        )
        .join("")}
    </div>
    <p class="fine">Passwords: voter <code>${esc(DEMO_ACCOUNTS.voter.password)}</code> · officer <code>${esc(DEMO_ACCOUNTS.officer.password)}</code> · admin <code>${esc(DEMO_ACCOUNTS.admin.password)}</code>. The buttons above sign in with one click.</p>
  </div>`;
}

function authHtml() {
  const tab = app.authTab === "register" ? "register" : "signin";
  return `<div class="auth-shell">
    <div class="modal-top">
      <span class="modal-glyph">${icon("fingerprint", 22)}</span>
      <button class="round-btn" type="button" data-action="close-auth" aria-label="Close sign in">${icon("close", 18)}</button>
    </div>
    <span class="kicker">YOUR IDENTITY</span>
    <h2 id="auth-title">${tab === "signin" ? "Step into the election." : "Forge your voter key."}</h2>
    <p class="modal-lede">${tab === "signin" ? "Voters sign ballots with a private key that never leaves this tab. Officers and admins unlock the control room." : "Registration generates a real ECDSA P-256 keypair. Your private key is encrypted with your password before it is stored."}</p>
    <div class="auth-tabs" role="tablist" aria-label="Access mode">
      <button class="auth-tab ${tab === "signin" ? "active" : ""}" type="button" role="tab" aria-selected="${tab === "signin"}" data-action="auth-tab" data-tab="signin">Sign in</button>
      <button class="auth-tab ${tab === "register" ? "active" : ""}" type="button" role="tab" aria-selected="${tab === "register"}" data-action="auth-tab" data-tab="register">Create voter identity</button>
    </div>
    <div id="auth-error" class="auth-error" role="alert" hidden></div>
    ${
      tab === "signin"
        ? `<form id="signin-form" class="auth-form" novalidate>
            <label class="field"><span>Email</span><input id="signin-email" name="email" type="email" autocomplete="username" placeholder="you@example.com" required /></label>
            <label class="field"><span>Password</span><input id="signin-password" name="password" type="password" autocomplete="current-password" placeholder="Your password" required /></label>
            <button class="btn btn-primary btn-wide" type="submit" id="signin-submit">${icon("arrow", 16)} Unlock my identity</button>
            <p class="fine">${icon("shield", 12)} Sessions are memory-only and expire after 30 minutes. Reloading signs you out.</p>
          </form>`
        : `<form id="register-form" class="auth-form" novalidate>
            <div class="field-row">
              <label class="field"><span>Full name</span><input id="reg-name" name="name" type="text" autocomplete="name" placeholder="As it should appear" maxlength="80" required /></label>
              <label class="field"><span>Voter ID</span><input id="reg-voter-id" name="voterId" type="text" placeholder="BC-2026-0042" maxlength="20" required /></label>
            </div>
            <label class="field"><span>Email</span><input id="reg-email" name="email" type="email" autocomplete="email" placeholder="you@example.com" required /></label>
            <div class="field-row">
              <label class="field"><span>Date of birth</span><input id="reg-dob" name="dob" type="date" required /></label>
              <label class="field"><span>Password</span><input id="reg-password" name="password" type="password" autocomplete="new-password" placeholder="8+ characters, letter + number" required /></label>
            </div>
            <label class="field"><span>Confirm password</span><input id="reg-confirm" name="confirm" type="password" autocomplete="new-password" placeholder="Repeat it" required /></label>
            <button class="btn btn-primary btn-wide" type="submit" id="register-submit">${icon("key", 16)} Generate my key &amp; register</button>
            <p class="fine">${icon("lock", 12)} Your private key is encrypted with AES-GCM using a PBKDF2 key derived from this password. It is never stored in plaintext.</p>
          </form>`
    }
    ${demoCardHtml()}
    <button class="text-btn auth-close" type="button" data-action="close-auth">Back to the election</button>
  </div>`;
}

function renderAuth() {
  authBody.innerHTML = authHtml();
}

function setAuthError(message) {
  const el = document.getElementById("auth-error");
  if (!el) return;
  el.hidden = !message;
  el.textContent = message || "";
}

function openAuth(target = "home", tab = "signin") {
  if (!app.state) return;
  app.authTarget = target;
  app.authTab = tab;
  app.authError = "";
  app.selectedCandidate = null;
  if (app.session) {
    // Switching identity: close the current session first so roles never mix.
    noteLogout(app.state, app.session, Date.now());
    persist();
    refreshVerification();
    app.session = null;
    syncTopbar();
  }
  renderAuth();
  if (typeof authDialog.showModal === "function") {
    if (!authDialog.open) authDialog.showModal();
  } else authDialog.setAttribute("open", "");
  window.setTimeout(() => document.getElementById(app.authTab === "register" ? "reg-name" : "signin-email")?.focus(), 60);
}

function closeAuth() {
  if (authDialog.open) authDialog.close();
  else authDialog.removeAttribute("open");
}

function authErrorFrom(error) {
  return error instanceof BallotError ? error.message : error?.message || "Something went wrong. Try again.";
}

function checkLockout(email) {
  const key = String(email || "").trim().toLowerCase();
  const entry = app.loginAttempts.get(key);
  if (entry?.lockedUntil && entry.lockedUntil > Date.now()) {
    return Math.ceil((entry.lockedUntil - Date.now()) / 1000);
  }
  return 0;
}

function recordFailure(email) {
  const key = String(email || "").trim().toLowerCase() || "unknown";
  const current = app.loginAttempts.get(key) || { count: 0, lockedUntil: 0 };
  current.count += 1;
  if (current.count >= MAX_LOGIN_ATTEMPTS) {
    current.lockedUntil = Date.now() + LOCKOUT_MS;
    current.count = 0;
  }
  app.loginAttempts.set(key, current);
  return current;
}

async function doLogin(email, password, { target = app.authTarget, silent = false } = {}) {
  if (app.authBusy) return;
  const cleanEmail = String(email || "").trim().toLowerCase();
  const locked = checkLockout(cleanEmail);
  if (locked) {
    setAuthError(`Too many attempts. Try again in ${locked}s.`);
    return;
  }
  app.authBusy = true;
  const submit = document.getElementById("signin-submit");
  if (submit) submit.disabled = true;
  setAuthError("");
  try {
    if (app.session) {
      noteLogout(app.state, app.session, Date.now());
      persist();
      app.session = null;
    }
    const result = await authenticate(app.state, cleanEmail, password, Date.now());
    if (!result.ok) {
      recordFailure(cleanEmail);
      noteLoginFailure(app.state, cleanEmail, Date.now());
      persist();
      await refreshVerification();
      const entry = app.loginAttempts.get(cleanEmail);
      if (entry?.lockedUntil > Date.now()) {
        setAuthError(`Too many attempts. Sign-in is locked for ${Math.ceil((entry.lockedUntil - Date.now()) / 1000)}s.`);
      } else {
        setAuthError("Email or password is incorrect.");
      }
      if (app.view === "security" || app.view === "chain") renderView({ scroll: false });
      return;
    }
    app.loginAttempts.delete(cleanEmail);
    app.session = result.session;
    app.selectedCandidate = null;
    app.selectedBlock = null;
    noteLogin(app.state, app.session, Date.now());
    persist();
    await refreshVerification();
    closeAuth();
    syncTopbar();
    const role = app.session.role;
    const desired = target === "console" && role !== "voter" ? "console" : target === "vote" && role === "voter" ? "vote" : target === "home" ? "home" : role === "voter" ? "vote" : "console";
    navigate(desired);
    if (silent) return;
    toast(`Welcome, ${app.session.name.split(" ")[0]} — ${role === "voter" ? "your ballot is ready" : "the control room is open"}.`, "success");
  } catch (error) {
    setAuthError(authErrorFrom(error));
  } finally {
    app.authBusy = false;
    if (submit) submit.disabled = false;
  }
}

async function doRegister(form) {
  if (app.authBusy) return;
  const fields = form.elements;
  const password = String(fields.password.value || "");
  const confirm = String(fields.confirm.value || "");
  if (password !== confirm) {
    setAuthError("Passwords do not match.");
    return;
  }
  app.authBusy = true;
  const submit = document.getElementById("register-submit");
  if (submit) submit.disabled = true;
  setAuthError("");
  try {
    const result = await registerVoter(app.state, {
      name: fields.name.value,
      email: fields.email.value,
      voterId: fields.voterId.value,
      dob: fields.dob.value,
      password,
    });
    const session = makeSession(result.identity, result.privateJwk, Date.now());
    app.session = session;
    app.selectedCandidate = null;
    app.selectedBlock = null;
    noteLogin(app.state, session, Date.now());
    persist();
    await refreshVerification();
    closeAuth();
    syncTopbar();
    navigate("vote");
    toast("Voter key forged. Welcome to the roll.", "success");
    confetti({ count: 80, duration: 1600 });
  } catch (error) {
    setAuthError(authErrorFrom(error));
  } finally {
    app.authBusy = false;
    if (submit) submit.disabled = false;
  }
}

function logout() {
  if (!app.session) return;
  noteLogout(app.state, app.session, Date.now());
  persist();
  app.session = null;
  refreshVerification().then(() => {
    syncTopbar();
    renderView({ scroll: false });
  });
  closeAuth();
  toast("Signed out. Your keys are gone from memory.", "info");
}

// ─── Mining dialog ──────────────────────────────────────────────────────────

function miningHtml() {
  return `<div class="mining-shell">
    <div class="mining-visual" aria-hidden="true">
      <span class="mining-ring ring-a"></span>
      <span class="mining-ring ring-b"></span>
      <span class="mining-core">${icon("cube", 34)}</span>
    </div>
    <span class="kicker">PROOF OF WORK</span>
    <h2 id="mining-title">Sealing a block.</h2>
    <p class="mining-lede" id="mining-status">Searching for a SHA-256 hash that starts with <strong id="mining-target">000…</strong>. Your browser is doing the work — no server, no shortcuts.</p>
    <div class="mining-hash" id="mining-hash">0x…</div>
    <div class="mining-stats">
      <div><span>Nonce</span><strong id="mining-nonce">0</strong></div>
      <div><span>Attempts</span><strong id="mining-attempts">0</strong></div>
      <div><span>Target</span><strong id="mining-target-stat">000…</strong></div>
    </div>
    <p class="fine">Every nonce is a new hash. When the target is found, the block links to its parent and the ballots become immutable.</p>
  </div>`;
}

function openMining() {
  if (!app.miningOpen) {
    miningBody.innerHTML = miningHtml();
    if (typeof miningDialog.showModal === "function") {
      if (!miningDialog.open) miningDialog.showModal();
    } else miningDialog.setAttribute("open", "");
    app.miningOpen = true;
  }
  updateMining({ nonce: 0, attempts: 0, hash: "", difficulty: app.state.election.difficulty, done: false });
}

function updateMining(update) {
  if (!app.miningOpen) return;
  const target = "0".repeat(Number(update.difficulty ?? app.state.election.difficulty) || 0) + "…";
  const hash = document.getElementById("mining-hash");
  const nonce = document.getElementById("mining-nonce");
  const attempts = document.getElementById("mining-attempts");
  const targetStat = document.getElementById("mining-target-stat");
  const targetInline = document.getElementById("mining-target");
  const status = document.getElementById("mining-status");
  if (hash) hash.textContent = update.hash ? `0x${update.hash}` : "0x…";
  if (nonce) nonce.textContent = Number(update.nonce || 0).toLocaleString("en-US");
  if (attempts) attempts.textContent = Number(update.attempts || 0).toLocaleString("en-US");
  if (targetStat) targetStat.textContent = target;
  if (targetInline) targetInline.textContent = target;
  if (status && update.done) status.innerHTML = "Target found. <strong>The block is sealed.</strong>";
  if (hash) {
    hash.classList.remove("found");
    if (update.hash) void hash.offsetWidth;
    hash.classList.toggle("found", Boolean(update.done));
  }
}

function closeMining() {
  if (miningDialog.open) miningDialog.close();
  else miningDialog.removeAttribute("open");
  app.miningOpen = false;
}

// ─── View templates ─────────────────────────────────────────────────────────

function brandKicker(text) {
  return `<span class="kicker"><i></i>${esc(text)}</span>`;
}

function candidateCardHtml(candidate, index, { count = null, href = "#/vote", mode = "home" } = {}) {
  const color = partyColor(candidate, index);
  return `<article class="candidate-card glass reveal" style="--accent:${color};--delay:${index * 70}ms">
    <div class="cc-top">
      <span class="cc-avatar" style="--accent:${color}">${esc(candidate.initials || initials(candidate.name))}</span>
      <span class="cc-party">${esc(candidate.party)}</span>
      ${mode === "ballot" ? `<span class="cc-ballot-mark" aria-hidden="true">${icon("vote", 14)}</span>` : ""}
    </div>
    <h3>${esc(candidate.name)}</h3>
    <p>${esc(candidate.tagline)}</p>
    <div class="cc-foot">
      ${count !== null ? `<span class="cc-count"><strong>${count}</strong> confirmed ballot${count === 1 ? "" : "s"}</span>` : `<span class="cc-count">Signed choice</span>`}
      ${mode === "home" ? `<a class="cc-link" href="${href}">View ballot ${icon("arrow", 14)}</a>` : ""}
    </div>
    <span class="cc-glow" aria-hidden="true"></span>
  </article>`;
}

function homeView() {
  const state = app.state;
  const summary = electionSummary(state);
  const tallies = getTallies(state);
  const verified = app.verification?.valid === true;
  const latest = state.blocks[state.blocks.length - 1];
  const latestTxs = latest?.transactions || [];
  const tickerItems = [
    ...state.blocks.slice(-6).reverse().map((block) => `BLOCK #${String(block.index).padStart(4, "0")} · ${short(block.hash, 16, 8)} · ${block.transactions.length} BALLOT${block.transactions.length === 1 ? "" : "S"} · VERIFIED`),
    `MERKLE ROOT ${short(latest?.merkleRoot || "", 14, 8)}`,
    "ECDSA P-256 SIGNATURES",
    "SHA-256 PROOF OF WORK",
    "NO SERVER · YOUR BROWSER",
  ];
  return `<div class="view home-view">
    <section class="hero">
      <canvas id="hero-canvas" class="hero-canvas" aria-hidden="true"></canvas>
      <div class="wrap hero-grid">
        <div class="hero-copy">
          <div class="eyebrow reveal">${icon("spark", 14)} ${esc(state.election.title.toUpperCase())} <span>/</span> CRYPTOGRAPHIC BALLOT</div>
          <h1 class="reveal" style="--delay:60ms">An election<br/>you can <em>verify.</em></h1>
          <p class="hero-lede reveal" style="--delay:120ms">Every ballot is signed with its voter's key, sealed into a proof-of-work block and open for anyone to check. No black box, no back room — just maths you can audit.</p>
          <div class="hero-actions reveal" style="--delay:180ms">
            <a class="btn btn-primary btn-lg" href="#/vote">${icon("vote", 17)} Cast your ballot ${icon("arrow", 16)}</a>
            <a class="btn btn-ghost btn-lg" href="#/chain">${icon("cube", 16)} Explore the ledger</a>
          </div>
          <div class="trust-row reveal" style="--delay:240ms">
            <span>${icon("key", 14)} ECDSA P-256</span>
            <span>${icon("hash", 14)} SHA-256 proof-of-work</span>
            <span>${icon("shield", 14)} Browser-local keys</span>
          </div>
          <div class="hero-stats reveal" style="--delay:300ms">
            <div class="hero-stat"><span class="stat-num" data-count="${summary.blocks}">0</span><span class="stat-label">Blocks mined</span></div>
            <div class="hero-stat"><span class="stat-num" data-count="${summary.confirmed}">0</span><span class="stat-label">Ballots sealed</span></div>
            <div class="hero-stat"><span class="stat-num" data-count="${summary.turnoutPct}" data-suffix="%">0</span><span class="stat-label">Turnout</span></div>
            <div class="hero-stat"><span class="stat-num stat-verified"><i></i>${verified ? "Valid" : "Pending"}</span><span class="stat-label">Chain status</span></div>
          </div>
        </div>
        <div class="hero-art reveal" style="--delay:160ms" aria-hidden="true">
          <div class="hero-orbit orbit-one"></div>
          <div class="hero-orbit orbit-two"></div>
          <div class="hero-orbit orbit-three"></div>
          <div class="cube-scene">
            <div class="cube cube-a">
              <span class="face f-front"></span><span class="face f-back"></span><span class="face f-right"></span><span class="face f-left"></span><span class="face f-top"></span><span class="face f-bottom"></span>
              <span class="cube-tag">BALLOT</span>
            </div>
            <div class="cube cube-b">
              <span class="face f-front"></span><span class="face f-back"></span><span class="face f-right"></span><span class="face f-left"></span><span class="face f-top"></span><span class="face f-bottom"></span>
              <span class="cube-tag">SIGNED</span>
            </div>
            <div class="cube cube-c">
              <span class="face f-front"></span><span class="face f-back"></span><span class="face f-right"></span><span class="face f-left"></span><span class="face f-top"></span><span class="face f-bottom"></span>
              <span class="cube-tag">SEALED</span>
            </div>
            <span class="chain-beam beam-one"></span>
            <span class="chain-beam beam-two"></span>
          </div>
          <div class="hero-ballot glass-card">
            <div class="hb-top"><span class="mono-label">BALLOT · ${esc(state.election.position.toUpperCase())}</span><span class="hb-verified"><i></i>Signed</span></div>
            <div class="hb-candidate">
              <span class="hb-avatar" style="--accent:${partyColor(state.candidates[0] || {}, 0)}">${esc(state.candidates[0]?.initials || "BC")}</span>
              <div><strong>${esc(state.candidates[0]?.name || "Your choice")}</strong><em>${esc(state.candidates[0]?.party || "")}</em></div>
            </div>
            <div class="hb-bars" aria-hidden="true"><span></span><span></span><span></span><span></span><span></span><span></span></div>
            <div class="hb-hash">${short(latest?.hash || "", 18, 8)}</div>
            <div class="hb-foot"><span>ECDSA P-256</span><span>Block #${latest?.index ?? 0}</span></div>
          </div>
          <div class="hero-latest glass-card">
            <div class="hl-head"><span class="mono-label">LATEST BLOCK</span><span class="hl-pulse"></span></div>
            <strong>#${String(latest?.index ?? 0).padStart(3, "0")}</strong>
            <span class="hl-meta">${latestTxs.length} ballot${latestTxs.length === 1 ? "" : "s"} · ${esc(formatDate(latest?.timestamp || Date.now(), { withTime: false }))}</span>
            <code>${short(latest?.hash || "", 14, 8)}</code>
          </div>
        </div>
      </div>
    </section>

    <div class="ticker" aria-hidden="true">
      <div class="ticker-track">${tickerItems.map((item) => `<span>${icon("spark", 11)} ${esc(item)}</span>`).join("")}${tickerItems.map((item) => `<span>${icon("spark", 11)} ${esc(item)}</span>`).join("")}</div>
    </div>

    <section class="section candidates-section" id="candidates">
      <div class="wrap">
        <div class="section-head reveal">
          <div>${brandKicker("ON THE BALLOT")}<h2>Four names.<br/><em>One signed choice.</em></h2></div>
          <p>${esc(state.election.title)} for ${esc(state.election.position)}. Every candidate below is committed to the same chain; counts are read live from sealed blocks.</p>
        </div>
        <div class="candidate-grid">
          ${state.candidates.map((candidate, index) => candidateCardHtml(candidate, index, { count: tallies.counts[candidate.id] || 0 })).join("")}
        </div>
        <div class="section-cta reveal">
          <a class="btn btn-primary" href="#/vote">${icon("vote", 15)} Open my ballot ${icon("arrow", 14)}</a>
          <a class="text-link" href="#/results">See the live count ${icon("arrowUpRight", 13)}</a>
        </div>
      </div>
    </section>

    <section class="section how-section">
      <div class="wrap">
        <div class="section-head reveal">
          <div>${brandKicker("HOW A BALLOT BECOMES A BLOCK")}<h2>Four steps.<br/><em>Nothing hidden.</em></h2></div>
          <p>A vote is not a row in a database. It is a signature over a canonical payload, wrapped in a Merkle tree, mined into a block and linked to every block before it.</p>
        </div>
        <div class="steps-grid">
          ${[
            ["01", "key", "Forge an identity", "Registration creates an ECDSA P-256 keypair. The private key is encrypted with AES-GCM using a key derived from your password; only the public address goes on-chain."],
            ["02", "vote", "Sign one ballot", "Your chosen candidate and election id are signed with your private key. One address, one ballot — enforced against both mined and pending transactions."],
            ["03", "cube", "Seal the block", "Pending ballots are hashed into a Merkle root and mined through SHA-256 proof-of-work. The block header points at the previous block's hash."],
            ["04", "shield", "Verify anywhere", "Anyone can re-check links, hashes, work, roots, signatures, duplicates and the audit trail — live in this tab or from an exported public ledger."],
          ]
            .map(([num, iconName, title, text], index) => `<article class="step-card glass reveal" style="--delay:${index * 70}ms">
              <div class="step-top"><span class="step-num">${num}</span><span class="step-icon">${icon(iconName, 19)}</span></div>
              <h3>${title}</h3><p>${text}</p>
            </article>`)
            .join("")}
        </div>
      </div>
    </section>

    <section class="section security-preview">
      <div class="wrap">
        <div class="security-banner glass reveal">
          <div class="sb-copy">
            ${brandKicker("TRUST, BUT VERIFY")}
            <h2>Security you can <em>re-run.</em></h2>
            <p>Not a claim on a slide. The same checks the app uses are one click away: chain links, proof-of-work, Merkle roots, ECDSA signatures, the double-vote guard and a tamper-evident audit chain.</p>
            <div class="sb-actions">
              <a class="btn btn-primary" href="#/security">${icon("shield", 15)} Open the security centre</a>
              <button class="btn btn-ghost" type="button" data-action="run-tamper">${icon("zap", 14)} Run a tamper drill</button>
            </div>
          </div>
          <div class="sb-grid">
            ${[
              ["key", "ECDSA P-256", "Ballot signatures"],
              ["hash", "SHA-256", "Proof-of-work + Merkle"],
              ["lock", "AES-GCM-256", "Encrypted private keys"],
              ["fingerprint", "PBKDF2", "210k password hardening"],
            ]
              .map(([ic, title, sub]) => `<div class="sb-card"><span>${icon(ic, 18)}</span><strong>${title}</strong><em>${sub}</em></div>`)
              .join("")}
          </div>
        </div>
      </div>
    </section>

    <section class="section demo-section">
      <div class="wrap">
        <div class="demo-banner glass reveal">
          <div>
            ${brandKicker("TRY IT WITHOUT AN ACCOUNT")}
            <h2>Three demo identities.<br/><em>Real keys, one click.</em></h2>
            <p>The seeded election ships with a voter who has not voted yet, a returning officer and an admin. Every seed ballot is a real signature; every block is really mined in your browser.</p>
          </div>
          <div class="demo-actions">
            <button class="btn btn-primary" type="button" data-action="demo-login" data-role="voter">${icon("vote", 15)} Enter as voter</button>
            <button class="btn btn-ghost" type="button" data-action="demo-login" data-role="officer">${icon("flag", 15)} Enter as officer</button>
            <button class="btn btn-ghost" type="button" data-action="demo-login" data-role="admin">${icon("key", 15)} Enter as admin</button>
            <span class="fine">Passwords are shown in the sign-in sheet. Sessions live in memory only.</span>
          </div>
        </div>
      </div>
    </section>
  </div>`;
}

function accessGateHtml({ target = "vote", title, lede, roles = ["voter"], note = "" }) {
  const demoRoles = roles.map((role) => {
    const account = DEMO_ACCOUNTS[role];
    return `<button class="demo-btn" type="button" data-action="demo-login" data-role="${role}">
      <span class="demo-icon">${icon(role === "voter" ? "vote" : role === "officer" ? "flag" : "key", 17)}</span>
      <span class="demo-copy"><strong>${roleLabel(role)}</strong><em>${role === "voter" ? "Cast a signed ballot" : role === "officer" ? "Run the election" : "Settings, backup, reset"}</em><small>${esc(account.email)}</small></span>
      ${icon("arrow", 14)}
    </button>`;
  }).join("");
  return `<div class="view gate-view">
    <div class="wrap">
      <div class="gate-grid">
        <div class="gate-copy reveal">
          ${brandKicker("ACCESS")}
          <h1>${title}</h1>
          <p>${lede}</p>
          <div class="gate-actions">
            <button class="btn btn-primary btn-lg" type="button" data-action="open-auth" data-target="${target}">${icon("lock", 16)} Sign in ${icon("arrow", 15)}</button>
            <button class="btn btn-ghost btn-lg" type="button" data-action="open-auth" data-target="${target}" data-tab="register">${icon("key", 16)} Create voter identity</button>
          </div>
          <p class="fine">${icon("shield", 13)} ${note || "Sessions are memory-only and expire after 30 minutes. Your private key never enters localStorage."}</p>
        </div>
        <div class="gate-card glass reveal" style="--delay:120ms">
          <div class="gate-card-head"><span class="kicker">DEMO ACCESS</span><span class="fine">one click · real keys</span></div>
          <div class="demo-grid">${demoRoles}</div>
          <p class="fine">Passwords: voter <code>${esc(DEMO_ACCOUNTS.voter.password)}</code> · officer <code>${esc(DEMO_ACCOUNTS.officer.password)}</code> · admin <code>${esc(DEMO_ACCOUNTS.admin.password)}</code>. Emails are on each row above. Every demo identity has a real keypair.</p>
          ${app.session ? `<p class="fine">Currently signed in as <strong>${esc(app.session.name)}</strong> (${esc(roleLabel(app.session.role))}). Choosing a demo identity will end this session first.</p>` : ""}
        </div>
      </div>
    </div>
  </div>`;
}

function receiptHtml(ballot, { compact = false } = {}) {
  const color = ballot.color || "#5ee7f7";
  const block = ballot.status === "mined" ? app.state.blocks[ballot.block] : null;
  let proof = null;
  if (block) {
    const index = block.transactions.findIndex((tx) => tx.id === ballot.txId);
    proof = merkleProof(block.transactions, index);
  }
  return `<div class="receipt-card glass" style="--accent:${color}">
    <div class="receipt-top">
      <div class="receipt-badge"><span class="receipt-icon">${icon(ballot.status === "mined" ? "check" : "clock", 20)}</span><div><span class="kicker">${ballot.status === "mined" ? "BALLOT SEALED" : "BALLOT SIGNED · PENDING"}</span><h2>${esc(ballot.candidateName)}</h2><p>${esc(ballot.party)} · ${esc(app.state.election.position)}</p></div></div>
      <span class="pill ${ballot.status === "mined" ? "pill-lime" : "pill-gold"}">${ballot.status === "mined" ? "Sealed" : "Pending"}</span>
    </div>
    <div class="receipt-meta">
      <div><span>Transaction</span><code>${esc(short(ballot.txId, 16, 10))}</code></div>
      <div><span>Voter address</span><code>${esc(short(ballot.voterAddress, 12, 8))}</code></div>
      <div><span>${ballot.status === "mined" ? `Block #${String(ballot.block).padStart(4, "0")}` : "Status"}</span><code>${ballot.status === "mined" ? esc(short(ballot.blockHash, 16, 8)) : "Awaiting the next block"}</code></div>
      <div><span>Signed</span><code>${esc(formatDate(ballot.timestamp))}</code></div>
    </div>
    <div class="receipt-verify">
      <div class="rv-item"><span class="rv-dot"></span><strong>Signature</strong><em>ECDSA P-256 over a canonical ballot</em></div>
      <div class="rv-item"><span class="rv-dot"></span><strong>${proof ? (verifyMerkleProof(proof.leaf, proof.proof, block.merkleRoot) ? "Merkle inclusion" : "Merkle inclusion failed") : "Merkle inclusion"}</strong><em>${proof ? `${proof.proof.length} hash${proof.proof.length === 1 ? "" : "es"} to the block root` : "Proves into the root once mined"}</em></div>
      <div class="rv-item"><span class="rv-dot"></span><strong>Chain</strong><em>${app.verification?.valid ? "Live verification passed" : "Verification pending"}</em></div>
    </div>
    ${compact ? "" : `<div class="receipt-actions">
      <a class="btn btn-primary" href="#/chain">${icon("cube", 15)} Find it on the ledger</a>
      <button class="btn btn-ghost" type="button" data-action="download-receipt" data-tx="${esc(ballot.txId)}">${icon("download", 14)} Download receipt</button>
      <button class="btn btn-ghost" type="button" data-action="copy" data-copy="${esc(ballot.txId)}" data-label="Transaction copied">${icon("copy", 14)} Copy tx</button>
    </div>`}
    ${ballot.status === "pending" ? `<p class="fine">${icon("info", 13)} This ballot is signed and in the pending pool. An officer can mine it now; if auto-mine is on, it seals when the threshold is reached.</p>` : ""}
  </div>`;
}

function voteView() {
  if (!app.session) {
    return accessGateHtml({
      target: "vote",
      title: "One person.<br/><em>One signed ballot.</em>",
      lede: "Sign in to see your ballot. Your choice is signed on this device and written to the chain as a public address only — never your name or email.",
      roles: ["voter"],
      note: "The voter role can cast one ballot. Officers and admins run the count; they cannot vote from those roles.",
    });
  }
  if (app.session.role !== "voter") {
    return `<div class="view gate-view"><div class="wrap"><div class="gate-card glass gate-single reveal">
      <span class="modal-glyph">${icon("flag", 22)}</span>
      ${brandKicker("NOT A VOTER SESSION")}
      <h2>You're in the control room, <em>${esc(app.session.name.split(" ")[0])}.</em></h2>
      <p>Officials run the election; they do not cast ballots from those roles. Switch to the demo voter to see the ballot experience, or head to the console.</p>
      <div class="gate-actions"><a class="btn btn-primary" href="#/console">${icon("flag", 15)} Open the console</a><button class="btn btn-ghost" type="button" data-action="demo-login" data-role="voter">${icon("vote", 15)} Switch to demo voter</button></div>
    </div></div></div>`;
  }
  const state = app.state;
  const ballot = getVoterBallot(state, app.session);
  const status = state.election.status;
  const candidateList = state.candidates;
  const selected = candidateById(app.selectedCandidate);
  const tallies = getTallies(state);
  const canVote = status === "open" && !ballot;
  const statusCopy = {
    paused: {
      h1: "The ballot box is <em>paused.</em>",
      lede: "Voting is paused right now. Your identity is still valid and no ballot has been cast — come back when the returning officer resumes.",
      kicker: "VOTING PAUSED",
      icon: "clock",
      title: "The returning officer has <em>paused</em> the ballot.",
      body: "Your identity is still valid and no ballot has been cast. Come back when voting resumes; the ledger and the live count are still open to inspection.",
    },
    ended: {
      h1: "The ballot box is <em>closed.</em>",
      lede: "Voting has closed. No ballot was recorded for this identity, and the sealed count is open to verification.",
      kicker: "VOTING CLOSED",
      icon: "lock",
      title: "The ballot box is <em>closed.</em>",
      body: "Voting has ended and no ballot was recorded for this identity. The sealed result and every signature remain open to verification.",
    },
    declared: {
      h1: "The result is <em>sealed.</em>",
      lede: "The election has been declared. No ballot was recorded for this identity; the sealed count and the proof behind it are open to everyone.",
      kicker: "RESULT DECLARED",
      icon: "spark",
      title: "The result has been <em>declared.</em>",
      body: "Voting has ended and no ballot was recorded for this identity. Explore the declared count and verify the chain that produced it.",
    },
    draft: {
      h1: "Voting has not <em>opened</em> yet.",
      lede: "The ballot is still a draft. Once the returning officer opens voting, this page becomes your ballot.",
      kicker: "DRAFT",
      icon: "clock",
      title: "The ballot is still a <em>draft.</em>",
      body: "Voting has not opened yet. Check back once the returning officer opens the ballot.",
    },
  }[status] || {
    h1: "The ballot box is <em>closed.</em>",
    lede: "Voting is not open right now.",
    kicker: "VOTING CLOSED",
    icon: "lock",
    title: "The ballot box is <em>closed.</em>",
    body: "Voting is not open right now. Explore the ledger and the live count instead.",
  };
  return `<div class="view vote-view">
    <div class="wrap">
      <div class="view-head reveal">
        <div>${brandKicker("YOUR BALLOT")}<h1>${ballot ? "Your ballot is <em>sealed.</em>" : canVote ? "Mark one. <em>Sign it. Seal it.</em>" : statusCopy.h1}</h1>
          <p>${ballot ? "This is your receipt. It proves your signed choice was included, without revealing who you are." : canVote ? "Pick a candidate, then sign the ballot with the private key generated for your identity. One address, one ballot." : statusCopy.lede}</p>
        </div>
        <div class="view-meta"><span class="pill ${status === "open" ? "pill-lime" : status === "paused" ? "pill-gold" : status === "declared" ? "pill-cyan" : "pill-muted"}">${esc(statusLabel(status))}</span><span class="fine">${esc(state.election.title)} · closes ${esc(formatDate(state.election.closesAt, { withTime: false }))}</span></div>
      </div>
      ${ballot ? `<div class="vote-grid vote-receipt-grid">${receiptHtml(ballot)}<aside class="vote-aside"><div class="glass side-card reveal"><span class="kicker">WHAT JUST HAPPENED</span><h3>Your voice, with a proof.</h3><p>Your browser signed a canonical ballot with your ECDSA key, then wrapped it into a signed transaction. The chain stores only your public address, the candidate id and the signature.</p><div class="side-steps"><span>${icon("key", 15)} Signed locally</span><span>${icon("cube", 15)} ${ballot.status === "mined" ? "Sealed in a block" : "Queued for mining"}</span><span>${icon("shield", 15)} Verifiable by anyone</span></div></div></aside></div>` : ""}
      ${
        canVote
          ? `<div class="vote-grid">
              <div class="ballot-panel">
                <div class="ballot-bar glass"><span class="kicker">CHOOSE ONE</span><span class="fine">${esc(state.election.position)} · ${candidateList.length} candidates</span></div>
                <div class="ballot-list" role="radiogroup" aria-label="Candidates">
                  ${candidateList.map((candidate, index) => {
                    const active = selected?.id === candidate.id;
                    return `<button class="ballot-option glass ${active ? "selected" : ""} reveal" type="button" role="radio" aria-checked="${active}" data-action="select-candidate" data-candidate="${esc(candidate.id)}" style="--accent:${partyColor(candidate, index)};--delay:${index * 60}ms">
                      <span class="bo-radio" aria-hidden="true"><i></i></span>
                      <span class="bo-avatar" style="--accent:${partyColor(candidate, index)}">${esc(candidate.initials || initials(candidate.name))}</span>
                      <span class="bo-copy"><span class="bo-party">${esc(candidate.party)}</span><strong>${esc(candidate.name)}</strong><em>${esc(candidate.tagline)}</em></span>
                      <span class="bo-check">${icon("check", 16)}</span>
                    </button>`;
                  }).join("")}
                </div>
              </div>
              <aside class="vote-aside">
                <div class="summary-card glass reveal" style="--delay:120ms">
                  <span class="kicker">YOUR SIGNED BALLOT</span>
                  <h3>${selected ? esc(selected.name) : "No one selected yet"}</h3>
                  <p>${selected ? esc(selected.party) + " · " + esc(selected.tagline) : "Choose a candidate on the left. Your selection stays local until you sign."}</p>
                  <div class="summary-rows">
                    <div><span>Election</span><strong>${esc(state.election.title)}</strong></div>
                    <div><span>Ballot type</span><strong>One signed choice</strong></div>
                    <div><span>Signing key</span><strong>ECDSA P-256</strong></div>
                    <div><span>On-chain identity</span><strong>${esc(short(app.session.address, 10, 6))}</strong></div>
                  </div>
                  <button class="btn btn-primary btn-wide btn-lg" type="button" data-action="cast-ballot" ${selected ? "" : "disabled"}>${icon("key", 16)} ${selected ? `Sign & cast for ${esc(selected.name.split(" ")[0])}` : "Choose a candidate first"}</button>
                  <p class="fine">${icon("shield", 13)} Signing happens in this tab. Your private key is never sent anywhere or written to storage in plaintext.</p>
                </div>
              </aside>
            </div>`
          : ""
      }
      ${
        !ballot && !canVote
          ? `<div class="gate-card glass gate-single reveal"><span class="modal-glyph">${icon(statusCopy.icon, 22)}</span>${brandKicker(statusCopy.kicker)}<h2>${statusCopy.title}</h2><p>${statusCopy.body}</p><div class="gate-actions"><a class="btn btn-primary" href="#/results">${icon("chart", 15)} ${status === "declared" ? "See the declared result" : "See the count"}</a><a class="btn btn-ghost" href="#/chain">${icon("cube", 15)} Explore the ledger</a></div></div>`
          : ""
      }
      <div class="vote-foot glass reveal"><div><span class="mono-label">VERIFIED ON-CHAIN BALLOTS</span><strong>${tallies.confirmed}</strong><em>across ${state.blocks.length} blocks</em></div><div><span class="mono-label">PENDING</span><strong>${tallies.pending}</strong><em>waiting for a block</em></div><div><span class="mono-label">TURNOUT</span><strong>${getTallies(state).turnout.turnoutPct}%</strong><em>${getTallies(state).turnout.cast} of ${getTallies(state).turnout.eligible} voters</em></div><div><span class="mono-label">CHAIN INTEGRITY</span><strong class="${app.verification?.valid ? "text-lime" : "text-coral"}">${app.verification?.valid ? "Valid" : "Unverified"}</strong><em>${app.verification?.valid ? "all checks pass" : "check the security centre"}</em></div></div>
    </div>
  </div>`;
}

function resultRowHtml(candidate, count, max, pending, index) {
  const pct = max > 0 ? Math.round((count / max) * 100) : 0;
  const share = app.state.candidates.length ? Math.round((count / Math.max(1, getTallies(app.state).confirmed)) * 100) : 0;
  const color = partyColor(candidate, index);
  return `<div class="result-row reveal" style="--accent:${color};--delay:${index * 70}ms">
    <div class="rr-avatar" style="--accent:${color}">${esc(candidate.initials || initials(candidate.name))}</div>
    <div class="rr-main">
      <div class="rr-head"><span class="rr-name">${esc(candidate.name)}<em>${esc(candidate.party)}</em></span><span class="rr-nums"><strong data-count="${count}">0</strong><em>${share}%${pending ? ` · +${pending} pending` : ""}</em></span></div>
      <div class="rr-track"><span class="rr-fill" style="--w:${pct}%;--accent:${color}"></span></div>
    </div>
    ${app.state.election.winnerId === candidate.id ? `<span class="winner-crown" title="Declared winner">${icon("spark", 16)}</span>` : ""}
  </div>`;
}

function resultsView() {
  const state = app.state;
  const tallies = getTallies(state);
  const summary = electionSummary(state);
  const sorted = [...state.candidates]
    .map((candidate, index) => ({ candidate, index, count: tallies.counts[candidate.id] || 0, pending: tallies.pendingCounts[candidate.id] || 0 }))
    .sort((a, b) => b.count - a.count || a.candidate.name.localeCompare(b.candidate.name));
  const max = Math.max(1, ...sorted.map((item) => item.count));
  const leader = tallies.leader;
  const winner = summary.winner;
  const totalConfirmed = tallies.confirmed;
  const status = state.election.status;
  let headline;
  if (status === "declared") headline = winner ? `<em>${esc(winner.name)}</em> is declared.` : "The result is a <em>tie</em>.";
  else if (status === "ended") headline = leader?.count ? `<em>${esc(leader.name)}</em> leads the sealed count.` : "The count is <em>empty.</em>";
  else if (status === "paused") headline = "Voting is <em>paused.</em>";
  else headline = leader?.count ? `<em>${esc(leader.name)}</em> is leading.` : "The first ballot is <em>waiting.</em>";
  const declared = status === "declared";
  return `<div class="view results-view">
    <div class="wrap">
      <div class="view-head reveal">
        <div>${brandKicker("LIVE COUNT")}<h1>${headline}</h1><p>Every number below is recomputed from ECDSA-signed ballots inside sealed blocks. Pending ballots are shown separately and never counted as final.</p></div>
        <div class="view-meta"><span class="pill ${declared ? "pill-cyan" : status === "open" ? "pill-lime" : status === "paused" ? "pill-gold" : "pill-muted"}">${esc(statusLabel(status))}</span><span class="fine">${esc(state.election.title)} · ${esc(formatDate(state.election.updatedAt || state.election.createdAt, { withTime: false }))}</span></div>
      </div>
      ${winner ? `<div class="winner-banner glass reveal" style="--accent:${partyColor(winner)}">
        <div class="wb-crown">${icon("spark", 24)}</div>
        <div><span class="kicker">DECLARED WINNER</span><h2>${esc(winner.name)} <em>· ${esc(winner.party)}</em></h2><p>${esc(winner.tagline)} — declared ${esc(formatDate(state.election.declaredAt))} with ${tallies.counts[winner.id] || 0} confirmed ballots.</p></div>
        <a class="btn btn-ghost" href="#/chain">${icon("cube", 15)} Verify the source</a>
      </div>` : ""}
      <div class="results-grid">
        <div class="results-panel glass reveal">
          <div class="panel-head"><div>${brandKicker("BALLOT COUNT")}<h2>${totalConfirmed} sealed ballot${totalConfirmed === 1 ? "" : "s"}<em>.</em></h2></div><span class="fine">${tallies.pending} pending</span></div>
          <div class="result-list">${sorted.map((item, index) => resultRowHtml(item.candidate, item.count, max, item.pending, index)).join("")}</div>
          <div class="results-note">${icon("info", 13)} Bars are scaled to the leading candidate. Percentages use confirmed ballots only${tallies.pending ? "; pending ballots are excluded until mined" : ""}.</div>
        </div>
        <aside class="results-side">
          <div class="turnout-card glass reveal" style="--delay:80ms">
            <span class="kicker">TURNOUT</span>
            <div class="turnout-ring" style="--p:${summary.turnoutPct}">
              <div class="turnout-in"><strong data-count="${summary.turnoutPct}" data-suffix="%">0</strong><span>cast</span></div>
            </div>
            <div class="turnout-rows">
              <div><span>Eligible voters</span><strong>${summary.eligible}</strong></div>
              <div><span>Ballots cast</span><strong>${summary.cast}</strong></div>
              <div><span>Sealed</span><strong>${summary.confirmed}</strong></div>
              <div><span>Pending</span><strong>${summary.pending}</strong></div>
            </div>
          </div>
          <div class="proof-card glass reveal" style="--delay:140ms">
            <div class="pc-head"><span class="kicker">PROOF, NOT PROMISES</span><span class="verified-chip ${app.verification?.valid ? "ok" : "bad"}"><i></i>${app.verification?.valid ? "Verified" : "Unverified"}</span></div>
            <div class="proof-rows">
              <div><span>${icon("cube", 14)} Blocks</span><strong>${state.blocks.length}</strong></div>
              <div><span>${icon("key", 14)} Signatures</span><strong>${app.verification?.chain?.checks?.signaturesValid ?? "—"}</strong></div>
              <div><span>${icon("hash", 14)} PoW + Merkle</span><strong>${app.verification?.valid ? "Valid" : "—"}</strong></div>
              <div><span>${icon("fingerprint", 14)} Audit chain</span><strong>${app.verification?.audit?.valid ? "Valid" : "—"}</strong></div>
            </div>
            <div class="pc-actions"><a class="btn btn-primary btn-sm" href="#/security">${icon("shield", 14)} Verify yourself</a><button class="btn btn-ghost btn-sm" type="button" data-action="download-ledger">${icon("download", 14)} Public ledger</button></div>
          </div>
        </aside>
      </div>
      ${status === "ended" && tallies.pending > 0 ? `<div class="callout glass"><span>${icon("info", 16)}</span><div><strong>Pending ballots still need a block.</strong><p>The count is sealed for ${totalConfirmed} ballots, but ${tallies.pending} signed ballot${tallies.pending === 1 ? "" : "s"} are still pending. An officer can mine them before declaration.</p></div></div>` : ""}
    </div>
  </div>`;
}

// ─── Ledger view ────────────────────────────────────────────────────────────

function matchesSearch(block, query) {
  if (!query) return true;
  const needle = query.toLowerCase();
  const haystack = [
    `#${block.index}`,
    String(block.index),
    block.hash,
    block.previousHash,
    block.merkleRoot,
    String(block.nonce),
    ...(block.transactions || []).flatMap((tx) => [tx.id, tx.voterAddress, tx.candidateId, tx.publicKey?.x || "", tx.signature]),
  ]
    .join(" ")
    .toLowerCase();
  return haystack.includes(needle);
}

function filteredBlocks() {
  return app.state.blocks.filter((block) => matchesSearch(block, app.chainSearch));
}

function blockCardHtml(block, selected) {
  const isGenesis = block.index === 0;
  const txCount = block.transactions?.length || 0;
  return `<button class="block-card glass ${selected ? "selected" : ""} ${isGenesis ? "genesis" : ""}" type="button" data-action="open-block" data-block="${block.index}" style="--delay:${Math.min(block.index, 8) * 35}ms">
    <span class="bc-top"><span class="bc-index">${isGenesis ? "GENESIS" : `BLOCK #${String(block.index).padStart(3, "0")}`}</span><span class="bc-state">${isGenesis ? "Root" : "Sealed"}</span></span>
    <code class="bc-hash">${short(block.hash, 12, 8)}</code>
    <span class="bc-meta"><span>${txCount} ballot${txCount === 1 ? "" : "s"}</span><span>nonce ${block.nonce}</span><span>0x${"0".repeat(block.difficulty)}…</span></span>
    <span class="bc-link">${isGenesis ? "Origin of the chain" : `← block ${block.index - 1}`}</span>
    <span class="bc-glow"></span>
  </button>`;
}

function chainRailHtml() {
  const blocks = filteredBlocks();
  if (!blocks.length) return `<div class="empty-panel glass">${icon("search", 26)}<strong>No block matches “${esc(app.chainSearch)}”.</strong><p>Try a block number, hash fragment, transaction id, voter address or candidate.</p></div>`;
  const selected = app.selectedBlock ?? app.state.blocks.length - 1;
  return `<div class="chain-rail">${blocks.map((block) => blockCardHtml(block, block.index === selected)).join("")}</div>`;
}

function blockDetailHtml() {
  const blocks = app.state.blocks;
  if (!blocks.length) return "";
  const index = app.selectedBlock ?? blocks.length - 1;
  const block = blocks[index] || blocks[blocks.length - 1];
  const txCount = block.transactions?.length || 0;
  return `<div class="block-detail glass">
    <div class="bd-head">
      <div>${brandKicker(`BLOCK #${String(block.index).padStart(4, "0")}`)}<h2>${block.index === 0 ? "Genesis of the chain" : `${txCount} signed ballot${txCount === 1 ? "" : "s"} inside`}</h2><p>${block.index === 0 ? "The root block. No ballots; the chain's origin." : "Mined locally with SHA-256 proof-of-work. Each ballot's signature is checked against the public key derived from its address."}</p></div>
      <span class="pill pill-lime">${icon("check", 12)} ${block.index === 0 ? "Root" : "Sealed"}</span>
    </div>
    <div class="bd-grid">
      <div><span>Block hash</span><code>${esc(block.hash)}</code><button class="copy-btn" type="button" data-action="copy" data-copy="${esc(block.hash)}" data-label="Block hash copied">${icon("copy", 12)}</button></div>
      <div><span>Previous hash</span><code>${esc(block.previousHash)}</code></div>
      <div><span>Merkle root</span><code>${esc(block.merkleRoot)}</code></div>
      <div><span>Nonce / difficulty</span><code>${block.nonce} · 0x${"0".repeat(block.difficulty)}…</code></div>
      <div><span>Timestamp</span><code>${esc(formatDate(block.timestamp))}</code></div>
      <div><span>Transactions</span><code>${txCount}</code></div>
    </div>
    ${
      block.transactions?.length
        ? `<div class="tx-list">${block.transactions
            .map((tx, txIndex) => {
              const candidate = candidateById(tx.candidateId);
              const proof = merkleProof(block.transactions, txIndex);
              const proofOk = proof ? verifyMerkleProof(proof.leaf, proof.proof, block.merkleRoot) : false;
              return `<div class="tx-card">
                <div class="tx-top"><span class="tx-avatar" style="--accent:${partyColor(candidate, txIndex)}">${esc(candidate?.initials || "?")}</span><span class="tx-who"><strong>${esc(candidate?.name || tx.candidateId)}</strong><em>${esc(candidate?.party || "Unknown")}</em></span><span class="tx-proof ${proofOk ? "ok" : "bad"}">${icon(proofOk ? "check" : "alert", 12)} ${proof ? `${proof.proof.length}-hash inclusion proof` : "No proof"}</span></div>
                <div class="tx-grid"><div><span>Transaction</span><code>${esc(short(tx.id, 16, 10))}</code></div><div><span>Voter address</span><code>${esc(short(tx.voterAddress, 12, 8))}</code></div><div><span>Signature</span><code>${esc(short(tx.signature, 14, 8))}</code></div><div><span>Public key</span><code>${esc(short(tx.publicKey?.x || "", 10, 6))}…</code></div></div>
              </div>`;
            })
            .join("")}</div>`
        : `<div class="tx-empty">${icon("cube", 20)} Genesis block — no ballots. It anchors everything that follows.</div>`
    }
  </div>`;
}

function chainView() {
  const state = app.state;
  const tallies = getTallies(state);
  const summary = electionSummary(state);
  const pending = state.pending || [];
  const canMine = app.session && ["officer", "admin"].includes(app.session.role);
  const blocks = filteredBlocks();
  return `<div class="view chain-view">
    <div class="wrap">
      <div class="view-head reveal">
        <div>${brandKicker("THE LEDGER")}<h1>Every ballot leaves <em>a trail.</em></h1><p>Trace a vote from its signature to its Merkle root to the block hash. Nothing is edited — a new block is appended and linked to the one before it.</p></div>
        <div class="view-meta"><span class="pill ${app.verification?.valid ? "pill-lime" : "pill-coral"}">${icon(app.verification?.valid ? "shield" : "alert", 12)} ${app.verification?.valid ? "Chain verified" : "Chain unverified"}</span><span class="fine">${state.blocks.length} blocks · ${tallies.confirmed} sealed ballots</span></div>
      </div>
      <div class="chain-stats">
        <div class="chain-stat glass"><span class="mono-label">BLOCKS</span><strong data-count="${state.blocks.length}">0</strong><em>${state.blocks.length === 1 ? "genesis only" : "each linked to its parent"}</em></div>
        <div class="chain-stat glass"><span class="mono-label">SEALED BALLOTS</span><strong data-count="${tallies.confirmed}">0</strong><em>${tallies.pending} pending</em></div>
        <div class="chain-stat glass"><span class="mono-label">DIFFICULTY</span><strong>${state.election.difficulty} <small>hex zeros</small></strong><em>SHA-256 proof-of-work</em></div>
        <div class="chain-stat glass"><span class="mono-label">LAST BLOCK HASH</span><code>${short(state.blocks[state.blocks.length - 1]?.hash || "", 14, 8)}</code><em>${esc(timeAgo(state.blocks[state.blocks.length - 1]?.timestamp))}</em></div>
      </div>
      <div class="chain-toolbar glass reveal">
        <label class="search-field"><span class="search-ico">${icon("search", 16)}</span><span class="sr-only">Search the ledger</span><input id="chain-search" type="search" placeholder="Search block, hash, tx, voter or candidate…" value="${esc(app.chainSearch)}" autocomplete="off" /></label>
        <div class="toolbar-actions">
          <button class="btn btn-ghost btn-sm" type="button" data-action="verify-chain">${icon("shield", 14)} Verify chain</button>
          <button class="btn btn-ghost btn-sm" type="button" data-action="download-ledger">${icon("download", 14)} Public ledger</button>
          ${canMine && pending.length ? `<button class="btn btn-primary btn-sm" type="button" data-action="mine-pending">${icon("cube", 14)} Mine ${pending.length} pending</button>` : ""}
        </div>
      </div>
      <div class="chain-count fine reveal">${blocks.length} of ${state.blocks.length} blocks shown${app.chainSearch ? ` for “${esc(app.chainSearch)}”` : ""}</div>
      <div id="chain-results">${chainRailHtml()}</div>
      <div id="block-detail">${blockDetailHtml()}</div>
      <div class="pending-panel glass reveal">
        <div class="panel-head"><div>${brandKicker("PENDING POOL")}<h2>${pending.length ? `${pending.length} signed ballot${pending.length === 1 ? "" : "s"} waiting.` : "Nothing waiting."}</h2></div><span class="fine">${state.election.autoMineThreshold ? `auto-mines at ${state.election.autoMineThreshold} pending` : "manual mining"}</span></div>
        ${
          pending.length
            ? `<div class="pending-list">${pending
                .map((tx) => {
                  const candidate = candidateById(tx.candidateId);
                  return `<div class="pending-row"><span class="tx-avatar sm" style="--accent:${partyColor(candidate)}">${esc(candidate?.initials || "?")}</span><div><strong>${esc(candidate?.name || tx.candidateId)}</strong><em>${esc(short(tx.voterAddress, 12, 8))} · ${esc(short(tx.id, 12, 8))}</em></div><span class="pill pill-gold">Pending</span></div>`;
                })
                .join("")}</div>
              ${canMine ? `<div class="pending-actions"><button class="btn btn-primary btn-sm" type="button" data-action="mine-pending">${icon("cube", 14)} Mine pending ballots</button><span class="fine">Or set auto-mine to seal when the threshold is reached.</span></div>` : `<p class="fine">${icon("info", 13)} An officer or admin can mine the pending pool. Votes stay pending until included in a mined block.</p>`}`
            : `<p class="fine">${icon("info", 13)} Every cast ballot is already in a block. New ballots appear here until mined.</p>`
        }
      </div>
    </div>
  </div>`;
}

// ─── Security view ──────────────────────────────────────────────────────────

function checkRowHtml(label, valid, note) {
  return `<div class="check-row"><span class="check-ico ${valid ? "ok" : "bad"}">${icon(valid ? "check" : "alert", 13)}</span><div><strong>${esc(label)}</strong><em>${esc(note)}</em></div><span class="pill ${valid ? "pill-lime" : "pill-coral"}">${valid ? "Pass" : "Fail"}</span></div>`;
}

function auditRowHtml(entry) {
  return `<div class="audit-row"><span class="audit-ico">${icon(entry.action === "block_mined" ? "cube" : entry.action.includes("vote") ? "vote" : entry.action.includes("login") ? "lock" : entry.action.includes("election") ? "flag" : entry.action.includes("tamper") ? "zap" : "shield", 14)}</span><div class="audit-copy"><strong>${esc(entry.action.replaceAll("_", " "))}<em>${esc(roleLabel(entry.role))}</em></strong><span>${esc(entry.detail)}</span><small>${esc(short(entry.actor, 16, 8))} · ${esc(timeAgo(entry.at))} · ${esc(short(entry.hash, 10, 6))}</small></div></div>`;
}

function securityView() {
  const state = app.state;
  const v = app.verification;
  const chainChecks = v?.chain?.checks || {};
  const audit = v?.audit || { valid: false, count: 0, issues: [] };
  const valid = v?.valid === true;
  const auditEntries = [...state.audit].reverse().slice(0, 16);
  return `<div class="view security-view">
    <div class="wrap">
      <div class="view-head reveal">
        <div>${brandKicker("SECURITY CENTRE")}<h1>Trust, but <em>verify.</em></h1><p>These are not promises on a slide. They are the same checks the app runs before it calls a block valid — re-run them yourself, drill a tamper, or verify an exported ledger.</p></div>
        <div class="view-meta"><span class="pill ${valid ? "pill-lime" : "pill-coral"}">${icon(valid ? "shield" : "alert", 12)} ${valid ? "All checks pass" : "Attention needed"}</span><span class="fine">Last checked ${esc(app.verifiedAt ? formatDate(app.verifiedAt) : "—")}</span></div>
      </div>
      <div class="security-hero glass reveal">
        <div class="sh-status">
          <span class="sh-ring ${valid ? "ok" : "bad"}">${icon(valid ? "shield" : "alert", 34)}</span>
          <div>${brandKicker(valid ? "LIVE VERIFICATION" : "VERIFICATION ISSUE")}<h2>${valid ? "The ledger checks out." : "Something does not add up."}</h2><p>${valid ? `${chainChecks.blocks || 0} blocks, ${chainChecks.signaturesValid || 0} valid signatures, ${audit.count || 0} chained audit entries. Every check below passed.` : "One or more checks failed. Inspect the issues below before trusting any count."}</p></div>
          <button class="btn btn-primary" type="button" data-action="verify-chain">${icon("refresh", 15)} Re-run verification</button>
        </div>
        <div class="check-grid">
          ${checkRowHtml("Block links", (chainChecks.linksInvalid || 0) === 0 && (chainChecks.linksValid || 0) === Math.max(0, (chainChecks.blocks || 0) - 1), `${chainChecks.linksValid || 0} parent links are intact`)}
          ${checkRowHtml("Block hashes", v?.chain?.issues?.every((issue) => issue.code !== "hash-mismatch") ?? false, "Every header matches its recomputed SHA-256")}
          ${checkRowHtml("Proof of work", (chainChecks.powInvalid || 0) === 0, `${chainChecks.powValid || 0} blocks meet their difficulty target`)}
          ${checkRowHtml("Merkle roots", (chainChecks.merkleInvalid || 0) === 0, `${chainChecks.merkleValid || 0} roots commit to their ballots`)}
          ${checkRowHtml("Ballot signatures", (chainChecks.signaturesInvalid || 0) === 0, `${chainChecks.signaturesValid || 0} ECDSA signatures verified`)}
          ${checkRowHtml("One person, one vote", chainChecks.noDoubleVotes !== false, "No voter address appears twice")}
          ${checkRowHtml("Election scope", chainChecks.electionMatches !== false && chainChecks.candidatesValid !== false, "Every ballot belongs to this election and a known candidate")}
          ${checkRowHtml("Tamper-evident audit", audit.valid === true, `${audit.count || 0} audit entries hash-chain into one another`)}
        </div>
      </div>
      <div class="security-grid">
        <div class="tamper-card glass reveal">
          <div class="panel-head"><div>${brandKicker("ADVERSARIAL DRILL")}<h2>Break a ballot.<br/><em>Watch it get caught.</em></h2></div><span class="pill pill-gold">Non-destructive</span></div>
          <p>This clones the chain in memory, silently edits one sealed ballot's candidate and re-runs every check. The real ledger and your storage are untouched. Fragile systems hide; this one shows its work.</p>
          <div class="tamper-actions"><button class="btn btn-primary" type="button" data-action="run-tamper">${icon("zap", 15)} Run tamper drill</button><span class="fine">${app.drill ? "Drill result below — live ledger still valid." : "A copy is mutated; the original stays sealed."}</span></div>
          ${
            app.drill
              ? `<div class="drill-result ${app.drill.detected ? "detected" : "missed"}">
                  <div class="drill-head"><span class="pill ${app.drill.detected ? "pill-coral" : "pill-lime"}">${app.drill.detected ? "Tamper detected" : "Not detected"}</span><span class="fine">Block #${app.drill.blockIndex} · tx ${short(app.drill.txId, 12, 6)}</span></div>
                  <p>The drill changed <strong>${esc(candidateById(app.drill.originalCandidateId)?.name || app.drill.originalCandidateId)}</strong> to <strong>${esc(app.drill.tamperedCandidateId)}</strong>. Verification reported:</p>
                  <ul>${app.drill.report.issues.slice(0, 5).map((issue) => `<li><code>${esc(issue.code)}</code> ${esc(issue.message)}</li>`).join("")}</ul>
                  <p class="fine">${icon("shield", 12)} Original chain still passes verification: ${app.verification?.valid ? "yes" : "check now"}.</p>
                </div>`
              : ""
          }
        </div>
        <div class="verify-file-card glass reveal" style="--delay:100ms">
          <div class="panel-head"><div>${brandKicker("OFFLINE VERIFICATION")}<h2>Check an exported <em>ledger.</em></h2></div><span class="pill pill-cyan">No trust required</span></div>
          <p>Download the public ledger, hand it to anyone, and let them verify it here. It contains only signed ballots and public keys — no identities, emails or private keys. A single edited byte should fail.</p>
          <div class="file-actions"><button class="btn btn-primary" type="button" data-action="pick-ledger">${icon("upload", 15)} Choose a ledger file</button><button class="btn btn-ghost" type="button" data-action="download-ledger">${icon("download", 14)} Download this ledger</button></div>
          <input id="ledger-file" type="file" accept="application/json,.json" hidden />
          ${
            app.fileVerify
              ? `<div class="file-result ${app.fileVerify.valid ? "ok" : "bad"}">
                  <div class="file-head"><span class="pill ${app.fileVerify.valid ? "pill-lime" : "pill-coral"}">${app.fileVerify.valid ? "Ledger verified" : "Ledger rejected"}</span><span class="fine">${app.fileVerify.valid ? `${app.fileVerify.checks?.blocks || 0} blocks · ${app.fileVerify.checks?.signaturesValid || 0} signatures` : "See issues"}</span></div>
                  ${app.fileVerify.error ? `<p>${esc(app.fileVerify.error)}</p>` : ""}
                  ${app.fileVerify.issues?.length ? `<ul>${app.fileVerify.issues.slice(0, 6).map((issue) => `<li><code>${esc(issue.code)}</code> ${esc(issue.message)}</li>`).join("")}</ul>` : `<p>${esc(app.fileVerify.election?.title || "Exported election")} — every link, hash, proof-of-work, Merkle root and signature checked.</p>`}
                </div>`
              : `<p class="fine">${icon("info", 13)} Nothing is uploaded. The file is read and verified in this tab.</p>`
          }
        </div>
      </div>
      <div class="security-grid">
        <div class="audit-card glass reveal">
          <div class="panel-head"><div>${brandKicker("TAMPER-EVIDENT AUDIT")}<h2>Every action leaves <em>a stitch.</em></h2></div><span class="pill ${audit.valid ? "pill-lime" : "pill-coral"}">${audit.valid ? "Chain valid" : "Audit broken"}</span></div>
          <p>Each event hashes its own body plus the previous event's hash. Rewrite one entry and the chain after it stops matching.</p>
          <div class="audit-list">${auditEntries.map(auditRowHtml).join("")}</div>
        </div>
        <div class="arch-card glass reveal" style="--delay:100ms">
          <div class="panel-head"><div>${brandKicker("UNDER THE HOOD")}<h2>What protects <em>your ballot.</em></h2></div></div>
          <div class="arch-list">
            ${[
              ["key", "ECDSA P-256", "Each vote is signed over a canonical payload; the public address is derived from the public key, so a ballot can't be moved or edited."],
              ["hash", "SHA-256 proof-of-work", "Block headers are mined to a difficulty target; changing history means redoing the work for every later block."],
              ["cube", "Merkle commitment", "Transactions are hashed into a root. Any change to a single ballot breaks the root and the block hash."],
              ["lock", "AES-GCM-256", "Voter private keys are encrypted with a PBKDF2-derived key (210,000 iterations) before being stored."],
              ["fingerprint", "One person, one vote", "The address is checked against both minted and pending ballots; duplicates fail verification too."],
              ["server", "No server to trust", "There is no backend, account or database. The ledger lives in localStorage; the code and all checks ship to your browser."],
            ]
              .map(([ic, title, text]) => `<div class="arch-row"><span class="arch-ico">${icon(ic, 17)}</span><div><strong>${title}</strong><p>${text}</p></div></div>`)
              .join("")}
          </div>
        </div>
      </div>
      <div class="trust-callout glass reveal">
        <span class="trust-ico">${icon("info", 20)}</span>
        <div><strong>The honest boundary.</strong><p>This is a browser-local, cryptographically verifiable demonstration — not a production election service. Client-side roles and localStorage can be bypassed by someone with full control of the device; a binding public election needs independent trustees, a server or public chain, an audited voter roll, coercion protections and legal oversight. What this project proves is the chain of custody: signed ballots, proof-of-work, Merkle roots, tamper detection and an audit trail you can re-run.</p></div>
      </div>
    </div>
  </div>`;
}

// ─── Console view ───────────────────────────────────────────────────────────

function timelineStepsHtml(status) {
  const steps = ["draft", "open", "paused", "ended", "declared"];
  const index = steps.indexOf(status);
  return `<div class="status-timeline">${steps
    .map((step, idx) => `<div class="status-step ${idx < index ? "done" : ""} ${idx === index ? "current" : ""}"><span class="step-dot">${idx < index ? icon("check", 12) : idx + 1}</span><span class="step-label">${statusShort(step)}</span></div>`)
    .join("")}</div>`;
}

function consoleView() {
  if (!app.session || !["officer", "admin"].includes(app.session.role)) {
    return accessGateHtml({
      target: "console",
      title: "The control room.<br/><em>Officials only.</em>",
      lede: "Manage the ballot: open or pause voting, mine pending ballots, add candidates and — for the admin — tune difficulty, take a backup and reset the demo.",
      roles: ["officer", "admin"],
      note: "Officer and admin identities are role-gated in the state layer. A voter session can never call a control action.",
    });
  }
  const state = app.state;
  const status = state.election.status;
  const role = app.session.role;
  const isAdmin = role === "admin";
  const pending = state.pending || [];
  const tallies = getTallies(state);
  const summary = electionSummary(state);
  const blocks = filteredBlocks();
  const canAdd = !["ended", "declared"].includes(status);
  return `<div class="view console-view">
    <div class="wrap">
      <div class="view-head reveal">
        <div>${brandKicker("CONTROL ROOM")}<h1>The election, <em>in your hands.</em></h1><p>Signed in as <strong>${esc(app.session.name)}</strong> · ${esc(roleLabel(role))}. Every control action is audited and hash-chained; nothing here touches a server.</p></div>
        <div class="view-meta"><span class="pill ${status === "open" ? "pill-lime" : status === "paused" ? "pill-gold" : status === "declared" ? "pill-cyan" : "pill-muted"}">${esc(statusLabel(status))}</span><span class="fine">${state.election.title} · ${state.blocks.length} blocks · ${tallies.confirmed + tallies.pending} ballots</span></div>
      </div>
      <div class="console-grid">
        <div class="console-card glass reveal">
          <div class="panel-head"><div>${brandKicker("ELECTION CONTROL")}<h2>Set the pace.</h2></div><span class="pill pill-muted">${esc(roleLabel(role))}</span></div>
          ${timelineStepsHtml(status)}
          <p class="console-note">${status === "open" ? "Voting is open. Pause to freeze the box; end to close it; declare only after every pending ballot is mined." : status === "paused" ? "The box is paused. Resume when ready, or end voting to move to declaration." : status === "ended" ? "Voting is closed. Mine any pending ballots, then declare the result." : status === "declared" ? `Result declared${summary.winner ? `: ${esc(summary.winner.name)}` : " (tie or no ballots)"}. The ledger is read-only for this election.` : "The election is a draft. Open voting when the roll and candidates are ready."}</p>
          <div class="control-actions">
            ${status === "draft" ? `<button class="btn btn-primary" type="button" data-action="election-action" data-election="start">${icon("play", 15)} Open voting</button>` : ""}
            ${status === "open" ? `<button class="btn btn-ghost" type="button" data-action="election-action" data-election="pause">${icon("pause", 15)} Pause voting</button><button class="btn btn-ghost" type="button" data-action="election-action" data-election="end">${icon("flag", 15)} End voting</button>` : ""}
            ${status === "paused" ? `<button class="btn btn-primary" type="button" data-action="election-action" data-election="resume">${icon("play", 15)} Resume voting</button><button class="btn btn-ghost" type="button" data-action="election-action" data-election="end">${icon("flag", 15)} End voting</button>` : ""}
            ${status === "ended" ? `<button class="btn btn-primary" type="button" data-action="election-action" data-election="declare" ${pending.length ? "disabled" : ""}>${icon("spark", 15)} Declare the result</button>${pending.length ? `<span class="fine">${icon("info", 12)} Mine ${pending.length} pending ballot${pending.length === 1 ? "" : "s"} first.</span>` : ""}` : ""}
            ${status === "declared" ? `<a class="btn btn-primary" href="#/results">${icon("chart", 15)} View the declared result</a>` : ""}
          </div>
        </div>
        <div class="console-card glass reveal" style="--delay:80ms">
          <div class="panel-head"><div>${brandKicker("PENDING POOL")}<h2>${pending.length ? `${pending.length} waiting for a block.` : "The pool is clear."}</h2></div><span class="pill ${pending.length ? "pill-gold" : "pill-lime"}">${pending.length} pending</span></div>
          <p class="console-note">${state.election.autoMineThreshold ? `Auto-mine seals a block when ${state.election.autoMineThreshold} ballot${state.election.autoMineThreshold === 1 ? "" : "s"} are pending.` : "Auto-mine is off; blocks are only sealed when an official mines them."} Mining runs entirely in this browser using difficulty ${state.election.difficulty}.</p>
          ${
            pending.length
              ? `<div class="pending-list">${pending
                  .map((tx) => {
                    const candidate = candidateById(tx.candidateId);
                    return `<div class="pending-row"><span class="tx-avatar sm" style="--accent:${partyColor(candidate)}">${esc(candidate?.initials || "?")}</span><div><strong>${esc(candidate?.name || tx.candidateId)}</strong><em>${esc(short(tx.voterAddress, 12, 8))} · ${esc(short(tx.id, 12, 8))}</em></div><span class="pill pill-gold">Pending</span></div>`;
                  })
                  .join("")}</div>
                <div class="control-actions"><button class="btn btn-primary" type="button" data-action="mine-pending">${icon("cube", 15)} Mine ${pending.length} ballot${pending.length === 1 ? "" : "s"} into block #${state.blocks.length}</button></div>`
              : `<div class="empty-panel compact">${icon("check", 24)}<strong>No pending ballots.</strong><p>Every signed ballot is already sealed in a block.</p></div>`
          }
        </div>
        <div class="console-card glass reveal" style="--delay:140ms">
          <div class="panel-head"><div>${brandKicker("BALLOT")}<h2>${canAdd ? "Add a candidate." : "The ballot is locked."}</h2></div><span class="pill pill-muted">${state.candidates.length} names</span></div>
          <p class="console-note">${canAdd ? "New names join the ballot immediately and are recorded in the audit trail. Existing blocks are unaffected." : "Candidates cannot be added after voting ends."}</p>
          ${
            canAdd
              ? `<form id="candidate-form" class="console-form" novalidate>
                  <div class="field-row"><label class="field"><span>Full name</span><input name="name" type="text" maxlength="60" placeholder="e.g. Priya Rao" required /></label><label class="field"><span>Party or slate</span><input name="party" type="text" maxlength="60" placeholder="e.g. Open List" required /></label></div>
                  <label class="field"><span>Tagline</span><input name="tagline" type="text" maxlength="120" placeholder="One line on why they're running" required /></label>
                  <label class="field"><span>Accent colour</span><select name="color">${["#5ee7f7", "#a78bfa", "#ff5fd2", "#ffcb6b", "#7bf1a8", "#ff8b6b"].map((color) => `<option value="${color}">${color}</option>`).join("")}</select></label>
                  <button class="btn btn-primary" type="submit">${icon("spark", 14)} Add to ballot</button>
                </form>`
              : ""
          }
          <div class="mini-ballot">${state.candidates.map((candidate, index) => `<span class="mini-candidate" style="--accent:${partyColor(candidate, index)}"><i></i>${esc(candidate.name)}</span>`).join("")}</div>
        </div>
        ${
          isAdmin
            ? `<div class="console-card glass reveal" style="--delay:200ms">
                <div class="panel-head"><div>${brandKicker("ADMIN SETTINGS")}<h2>Tune the machine.</h2></div><span class="pill pill-cyan">Admin only</span></div>
                <p class="console-note">Difficulty affects future blocks only; existing blocks keep the difficulty they were mined at. Higher difficulty takes longer. Auto-mine fires when the pending count reaches the threshold.</p>
                <form id="settings-form" class="console-form">
                  <div class="field-row">
                    <label class="field"><span>Mining difficulty</span><select name="difficulty">${[2, 3, 4].map((value) => `<option value="${value}" ${state.election.difficulty === value ? "selected" : ""}>${value} hex zeros</option>`).join("")}</select></label>
                    <label class="field"><span>Auto-mine threshold</span><select name="autoMineThreshold">${[0, 1, 2, 3, 4, 5].map((value) => `<option value="${value}" ${state.election.autoMineThreshold === value ? "selected" : ""}>${value === 0 ? "Manual" : `${value} pending`}</option>`).join("")}</select></label>
                  </div>
                  <button class="btn btn-primary" type="submit">${icon("check", 14)} Save settings</button>
                </form>
                <div class="admin-actions">
                  <button class="btn btn-ghost btn-sm" type="button" data-action="download-backup">${icon("download", 14)} Download encrypted backup</button>
                  <button class="btn btn-coral btn-sm" type="button" data-action="reset-demo">${icon("refresh", 14)} Reset demo election</button>
                </div>
                <p class="fine">${icon("lock", 13)} Backups include encrypted voter keys and identity data. Keep them offline. Reset re-forges keys, ballots and blocks.</p>
              </div>`
            : ""
        }
        <div class="console-card glass reveal" style="--delay:${isAdmin ? "260ms" : "200ms"}">
          <div class="panel-head"><div>${brandKicker("COUNT SNAPSHOT")}<h2>${tallies.confirmed + tallies.pending} ballot${tallies.confirmed + tallies.pending === 1 ? "" : "s"} so far.</h2></div><span class="pill ${app.verification?.valid ? "pill-lime" : "pill-coral"}">${app.verification?.valid ? "Chain valid" : "Unverified"}</span></div>
          <div class="count-snapshot">${[...state.candidates]
            .map((candidate, index) => ({ candidate, index, count: tallies.counts[candidate.id] || 0, pending: tallies.pendingCounts[candidate.id] || 0 }))
            .sort((a, b) => b.count - a.count || a.candidate.name.localeCompare(b.candidate.name))
            .map((item) => `<div class="snapshot-row"><span class="snap-dot" style="--accent:${partyColor(item.candidate, item.index)}"></span><span class="snap-name">${esc(item.candidate.name)}</span><strong>${item.count}</strong>${item.pending ? `<em>+${item.pending} pending</em>` : ""}</div>`)
            .join("")}</div>
          <div class="snapshot-foot"><span>${icon("vote", 13)} ${summary.cast} of ${summary.eligible} voters · ${summary.turnoutPct}% turnout</span><a class="text-link" href="#/security">Audit trail ${icon("arrowUpRight", 12)}</a></div>
        </div>
      </div>
    </div>
  </div>`;
}

// ─── View rendering ─────────────────────────────────────────────────────────

function viewHtml() {
  if (!app.state) {
    return app.bootError
      ? `<div class="boot error"><strong>The ledger could not start.</strong><p>${esc(app.bootError)}</p><button class="btn btn-primary" type="button" data-action="retry-boot">${icon("refresh", 15)} Try again</button></div>`
      : `<div class="boot"><div class="boot-orbit"><span></span><span></span><span></span></div><strong>Forging the demo ledger…</strong><p>Generating voter keys, signing ballots and mining the first blocks in your browser.</p></div>`;
  }
  switch (app.view) {
    case "vote":
      return voteView();
    case "results":
      return resultsView();
    case "chain":
      return chainView();
    case "security":
      return securityView();
    case "console":
      return consoleView();
    default:
      return homeView();
  }
}

function renderView({ scroll = false } = {}) {
  stopHeroCanvas();
  closeMining();
  const view = currentHashView();
  app.view = view;
  viewRoot.innerHTML = viewHtml();
  viewRoot.classList.remove("view-enter");
  if (scroll) window.scrollTo({ top: 0, behavior: "instant" });
  requestAnimationFrame(() => {
    viewRoot.classList.add("view-enter");
    animateCounters(viewRoot);
    if (app.view === "home") initHeroCanvas(document.getElementById("hero-canvas"));
    if (app.view === "results") {
      const declaredAt = app.state?.election?.declaredAt;
      if (app.state?.election?.status === "declared" && declaredAt && app.celebratingAt !== declaredAt) {
        app.celebratingAt = declaredAt;
        confetti({ count: 170, duration: 3000 });
      }
    }
  });
  syncTopbar();
  if (scroll) {
    try {
      viewRoot.focus({ preventScroll: true });
    } catch {
      // focus is best-effort
    }
  }
}

// ─── Target handlers ────────────────────────────────────────────────────────

async function handleDemoLogin(role) {
  const account = DEMO_ACCOUNTS[role];
  if (!account) return;
  app.authTarget = role === "voter" ? "vote" : "console";
  app.authTab = "signin";
  if (!authDialog.open) {
    renderAuth();
    if (typeof authDialog.showModal === "function") authDialog.showModal();
  }
  const email = document.getElementById("signin-email");
  const password = document.getElementById("signin-password");
  if (email) email.value = account.email;
  if (password) password.value = account.password;
  await doLogin(account.email, account.password, { target: app.authTarget });
}

async function castBallot() {
  if (app.busy || !app.session || app.session.role !== "voter") return;
  if (!app.selectedCandidate) {
    toast("Select a candidate first.", "info");
    return;
  }
  app.busy = true;
  let miningOpened = false;
  let lastUpdate = null;
  const onProgress = (update) => {
    if (!miningOpened) {
      miningOpened = true;
      openMining();
    }
    lastUpdate = update;
    updateMining(update);
  };
  try {
    const result = await castVote(app.state, { session: app.session, candidateId: app.selectedCandidate, now: Date.now(), onProgress });
    persist();
    await refreshVerification();
    app.selectedCandidate = null;
    if (miningOpened) {
      if (lastUpdate) updateMining({ ...lastUpdate, done: true });
      await new Promise((resolve) => setTimeout(resolve, 950));
      closeMining();
    }
    app.busy = false;
    confetti({ count: 150, duration: 2600 });
    renderView({ scroll: false });
    toast(
      result.mined
        ? `Ballot signed and sealed in block #${String(result.block.index).padStart(4, "0")}.`
        : "Ballot signed and queued. It seals when an officer mines the pending pool.",
      "success",
    );
  } catch (error) {
    app.busy = false;
    if (miningOpened) closeMining();
    handleError(error);
    if (error?.code === "already-voted") renderView({ scroll: false });
  }
}

async function mineBallots() {
  if (app.busy || !app.session || !["officer", "admin"].includes(app.session.role)) return;
  app.busy = true;
  let lastUpdate = null;
  openMining();
  try {
    const block = await minePending(app.state, {
      session: app.session,
      now: Date.now(),
      onProgress: (update) => {
        lastUpdate = update;
        updateMining(update);
      },
    });
    if (lastUpdate) updateMining({ ...lastUpdate, done: true });
    persist();
    await refreshVerification();
    await new Promise((resolve) => setTimeout(resolve, 950));
    closeMining();
    app.busy = false;
    confetti({ count: 150, duration: 2400 });
    renderView({ scroll: false });
    toast(`Block #${String(block.index).padStart(4, "0")} sealed with ${block.transactions.length} ballot${block.transactions.length === 1 ? "" : "s"}.`, "success");
  } catch (error) {
    app.busy = false;
    closeMining();
    handleError(error);
  }
}

async function runElectionAction(action) {
  if (!app.session || app.busy) return;
  if (["end", "declare"].includes(action)) {
    const label = action === "end" ? "End voting" : "Declare the result";
    if (!window.confirm(`${label}? This is recorded in the audit trail.`)) return;
  }
  app.busy = true;
  try {
    await setElectionStatus(app.state, { session: app.session, action, now: Date.now() });
    persist();
    await refreshVerification();
    app.busy = false;
    syncTopbar();
    if (action === "declare") {
      confetti({ count: 200, duration: 3200 });
      navigate("results");
      toast("The result is declared and sealed in the ledger.", "success");
    } else {
      renderView({ scroll: false });
      toast(action === "pause" ? "Voting paused. The box is frozen." : action === "resume" ? "Voting resumed. The ballot is open." : action === "end" ? "Voting closed. Pending ballots still need a block before declaration." : "Voting is open.", "success");
    }
  } catch (error) {
    app.busy = false;
    handleError(error);
    renderView({ scroll: false });
  }
}

async function submitCandidateForm(form) {
  if (!app.session) return;
  try {
    const fields = form.elements;
    const candidate = await addCandidate(app.state, {
      session: app.session,
      candidate: {
        name: fields.name.value,
        party: fields.party.value,
        tagline: fields.tagline.value,
        color: fields.color.value,
      },
      now: Date.now(),
    });
    persist();
    await refreshVerification();
    renderView({ scroll: false });
    toast(`${candidate.name} added to the ballot.`, "success");
  } catch (error) {
    handleError(error);
  }
}

async function submitSettingsForm(form) {
  if (!app.session || app.session.role !== "admin") return;
  const fields = form.elements;
  const difficulty = Number(fields.difficulty.value);
  const autoMineThreshold = Number(fields.autoMineThreshold.value);
  try {
    let changed = false;
    if (difficulty !== app.state.election.difficulty) {
      await updateElectionSetting(app.state, { session: app.session, key: "difficulty", value: difficulty, now: Date.now() });
      changed = true;
    }
    if (autoMineThreshold !== app.state.election.autoMineThreshold) {
      await updateElectionSetting(app.state, { session: app.session, key: "autoMineThreshold", value: autoMineThreshold, now: Date.now() });
      changed = true;
    }
    if (!changed) {
      toast("Settings are already up to date.", "info");
      return;
    }
    persist();
    await refreshVerification();
    renderView({ scroll: false });
    toast("Settings saved for future ballots.", "success");
  } catch (error) {
    handleError(error);
  }
}

async function doTamperDrill() {
  if (app.busy) return;
  app.busy = true;
  try {
    const report = await tamperDrill(app.state);
    if (!report) {
      toast("There is no sealed ballot to tamper with yet.", "info");
      app.busy = false;
      return;
    }
    appendAudit(app.state, {
      actor: app.session ? (app.session.role === "voter" ? app.session.address : app.session.email) : "public",
      role: app.session?.role || "public",
      action: "tamper_drill",
      detail: `Non-destructive drill on block #${report.blockIndex}: ${report.detected ? "tamper detected" : "tamper missed"}.`,
    }, Date.now());
    persist();
    await refreshVerification();
    app.drill = report;
    app.busy = false;
    if (app.view !== "security") navigate("security");
    else renderView({ scroll: false });
    toast(report.detected ? "Tamper caught: signature and Merkle root checks rejected the edited ballot." : "The drill was not detected — investigate.", report.detected ? "success" : "error");
  } catch (error) {
    app.busy = false;
    handleError(error);
  }
}

async function verifyLedgerFile(file) {
  if (!file) return;
  if (file.size > 8 * 1024 * 1024) {
    toast("That ledger file is over 8 MB.", "error");
    return;
  }
  try {
    const text = await file.text();
    let data;
    try {
      data = JSON.parse(text);
    } catch {
      app.fileVerify = { valid: false, error: "That file is not valid JSON.", issues: [] };
      renderView({ scroll: false });
      toast("That file is not valid JSON.", "error");
      return;
    }
    app.fileVerify = await verifyPublicLedger(data);
    app.fileVerify.fileName = file.name;
    renderView({ scroll: false });
    toast(app.fileVerify.valid ? "Ledger verified: every signature and link holds." : "Ledger rejected — a check failed.", app.fileVerify.valid ? "success" : "error");
  } catch (error) {
    toast("Could not read that file.", "error");
  }
}

// ─── Sub-renders (preserve search focus / block selection) ──────────────────

function updateChainResults() {
  const host = document.getElementById("chain-results");
  if (!host) return;
  host.innerHTML = chainRailHtml();
  const count = document.querySelector(".chain-count");
  if (count) count.textContent = `${filteredBlocks().length} of ${app.state.blocks.length} blocks shown${app.chainSearch ? ` for “${app.chainSearch}”` : ""}`;
  const detail = document.getElementById("block-detail");
  if (detail) detail.innerHTML = blockDetailHtml();
}

function selectBlock(index) {
  app.selectedBlock = Number(index);
  document.querySelectorAll("[data-block]").forEach((card) => card.classList.toggle("selected", Number(card.dataset.block) === app.selectedBlock));
  const detail = document.getElementById("block-detail");
  if (detail) {
    detail.innerHTML = blockDetailHtml();
    detail.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
}

// ─── Boot ───────────────────────────────────────────────────────────────────

async function boot() {
  stopHeroCanvas();
  app.bootError = null;
  viewRoot.innerHTML = viewHtml();
  try {
    let state = loadState();
    let fresh = false;
    if (!state) {
      state = await seedDemoState({ now: Date.now() });
      fresh = true;
    }
    app.state = state;
    if (fresh) {
      app.session = null;
      if (!saveState(state)) toast("Storage is blocked; this demo will reset when you reload.", "error");
    }
    await refreshVerification();
    app.selectedBlock = null;
    app.selectedCandidate = null;
    app.view = currentHashView();
    syncTopbar();
    renderView({ scroll: true });
  } catch (error) {
    app.state = null;
    app.bootError = error?.message || "The browser could not generate the demo keys. Web Crypto requires HTTPS or localhost.";
    viewRoot.innerHTML = viewHtml();
    syncTopbar();
  }
}

// ─── Event wiring ───────────────────────────────────────────────────────────

document.addEventListener("click", async (event) => {
  const target = event.target instanceof Element ? event.target.closest("[data-action]") : null;
  if (!target) return;
  const action = target.dataset.action;
  if (action === "toggle-menu") {
    event.preventDefault();
    setMenu(!app.menuOpen);
    return;
  }
  if (action === "open-auth") {
    event.preventDefault();
    closeAuth();
    openAuth(target.dataset.target || "home", target.dataset.tab === "register" ? "register" : "signin");
    return;
  }
  if (action === "close-auth") {
    event.preventDefault();
    closeAuth();
    app.menuOpen = false;
    syncTopbar();
    return;
  }
  if (action === "auth-tab") {
    event.preventDefault();
    app.authTab = target.dataset.tab === "register" ? "register" : "signin";
    renderAuth();
    window.setTimeout(() => document.getElementById(app.authTab === "register" ? "reg-name" : "signin-email")?.focus(), 40);
    return;
  }
  if (action === "demo-login") {
    event.preventDefault();
    await handleDemoLogin(target.dataset.role);
    return;
  }
  if (action === "logout") {
    event.preventDefault();
    app.menuOpen = false;
    logout();
    return;
  }
  if (action === "select-candidate") {
    event.preventDefault();
    app.selectedCandidate = target.dataset.candidate || null;
    renderView({ scroll: false });
    return;
  }
  if (action === "cast-ballot") {
    event.preventDefault();
    await castBallot();
    return;
  }
  if (action === "download-receipt") {
    event.preventDefault();
    if (!app.session) return;
    const ballot = getVoterBallot(app.state, app.session);
    if (ballot) {
      downloadFile(`ballotchain-receipt-${ballot.txId.slice(2, 12)}.json`, JSON.stringify({ format: "ballotchain-receipt", exportedAt: new Date().toISOString(), election: app.state.election.title, ...ballot }, null, 2));
      toast("Receipt downloaded.", "success");
    }
    return;
  }
  if (action === "mine-pending") {
    event.preventDefault();
    await mineBallots();
    return;
  }
  if (action === "election-action") {
    event.preventDefault();
    await runElectionAction(target.dataset.election);
    return;
  }
  if (action === "verify-chain") {
    event.preventDefault();
    await refreshVerification();
    renderView({ scroll: false });
    toast(app.verification?.valid ? "Chain verified: links, hashes, PoW, Merkle roots, signatures and audit trail all hold." : "Verification found an issue. Check the security centre.", app.verification?.valid ? "success" : "error");
    return;
  }
  if (action === "run-tamper") {
    event.preventDefault();
    await doTamperDrill();
    return;
  }
  if (action === "download-ledger") {
    event.preventDefault();
    const ledger = exportPublic(app.state, { actor: app.session || null });
    persist();
    await refreshVerification();
    downloadFile("ballotchain-public-ledger.json", JSON.stringify(ledger, null, 2));
    toast("Public ledger downloaded — no identities or private keys inside.", "success");
    if (app.view === "security" || app.view === "chain") renderView({ scroll: false });
    return;
  }
  if (action === "download-backup") {
    event.preventDefault();
    if (!app.session || app.session.role !== "admin") {
      toast("Backups are admin-only.", "error");
      return;
    }
    try {
      const backup = createBackup(app.state, { session: app.session, now: Date.now() });
      persist();
      await refreshVerification();
      downloadFile("ballotchain-encrypted-backup.json", JSON.stringify(backup, null, 2));
      toast("Encrypted backup downloaded. Keep it offline.", "success");
      renderView({ scroll: false });
    } catch (error) {
      handleError(error);
    }
    return;
  }
  if (action === "reset-demo") {
    event.preventDefault();
    if (!app.session || app.session.role !== "admin") {
      toast("Only the admin can reset the demo.", "error");
      return;
    }
    if (!window.confirm("Reset the demo election? This replaces the current ledger, identities, ballots and audit trail with a freshly forged demo.")) return;
    app.busy = true;
    try {
      const state = await seedDemoState({ now: Date.now() });
      app.state = state;
      app.session = null;
      app.selectedCandidate = null;
      app.selectedBlock = null;
      app.chainSearch = "";
      app.drill = null;
      app.fileVerify = null;
      app.celebratingAt = null;
      app.menuOpen = false;
      saveState(state);
      await refreshVerification();
      app.busy = false;
      syncTopbar();
      closeAuth();
      closeMining();
      navigate("home");
      toast("Fresh demo forged: new keys, new ballots, new blocks.", "success");
    } catch (error) {
      app.busy = false;
      handleError(error);
    }
    return;
  }
  if (action === "pick-ledger") {
    event.preventDefault();
    document.getElementById("ledger-file")?.click();
    return;
  }
  if (action === "copy") {
    event.preventDefault();
    await copyText(target.dataset.copy || "", target.dataset.label || "Copied");
    return;
  }
  if (action === "open-block") {
    event.preventDefault();
    selectBlock(target.dataset.block);
    return;
  }
  if (action === "retry-boot") {
    event.preventDefault();
    boot();
    return;
  }
});

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement)) return;
  if (form.id === "signin-form") {
    event.preventDefault();
    await doLogin(form.elements.email.value, form.elements.password.value, { target: app.authTarget });
    return;
  }
  if (form.id === "register-form") {
    event.preventDefault();
    await doRegister(form);
    return;
  }
  if (form.id === "candidate-form") {
    event.preventDefault();
    await submitCandidateForm(form);
    return;
  }
  if (form.id === "settings-form") {
    event.preventDefault();
    await submitSettingsForm(form);
  }
});

document.addEventListener("input", (event) => {
  if (event.target?.id === "chain-search") {
    app.chainSearch = event.target.value;
    updateChainResults();
  }
});

document.addEventListener("change", (event) => {
  if (event.target?.id === "ledger-file") {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) verifyLedgerFile(file);
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    if (app.menuOpen) setMenu(false);
  }
});

authDialog.addEventListener("click", (event) => {
  if (event.target === authDialog) closeAuth();
});
authDialog.addEventListener("cancel", () => {
  app.authError = "";
});
miningDialog.addEventListener("cancel", (event) => {
  event.preventDefault();
});
miningDialog.addEventListener("click", (event) => {
  if (event.target === miningDialog) event.preventDefault();
});

window.addEventListener("hashchange", () => {
  app.menuOpen = false;
  closeAuth();
  closeMining();
  renderView({ scroll: true });
});

window.addEventListener("resize", () => {
  if (app.menuOpen) syncTopbar();
});

window.setInterval(() => {
  if (app.session && !sessionValid(app.session, Date.now())) {
    expireSession("Your session timed out after 30 minutes. Sign in again to continue.");
  }
}, 20_000);

boot();
