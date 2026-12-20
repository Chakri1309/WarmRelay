/* WarmRelay — Frontend application logic */
// setToken is defined in api.js (loaded before this file)

// Escape user-provided text before putting it into innerHTML.
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

const app = {
  user: null,
  map: null,
  markers: [],
  googleProviders: null,
  _googleContext: "login",

  log(...args) {
    console.log("[WarmRelay]", ...args);
  },

  init() {
    try {
      this.log("Initializing WarmRelay...");
      this.bindForms();
      this.log("Forms bound");
      this.bindNav();
      this.log("Nav bound");
      this.updateAuthUI();
      this.log("Auth UI updated");
      this.initMap();
      this.log("Map initialized");
      this.showPage("home");
      this.log("Home page shown");

      // Load stats (may fail if not logged in — that's OK)
      this.loadStats().catch(() => {});
      this.loadDonationsList().catch(() => {});

      // "Continue with Google": close modal on Escape
      this.bindGoogleModal();

      // If we just came back from Google's OAuth redirect, handle the token.
      // Otherwise restore a saved session (token in localStorage) so a page
      // refresh keeps the user signed in.
      const hash = window.location.hash || "";
      if (hash.includes("id_token=") || hash.includes("error=")) {
        this.handleGoogleRedirect().catch((e) => console.error("Google redirect handling failed:", e));
      } else {
        this.restoreSession().catch((e) => console.error("Session restore failed:", e));
      }
    } catch (e) {
      console.error("WarmRelay init failed:", e);
      alert("App initialization failed. Press F12 → Console to see errors.");
    }
  },

  async restoreSession() {
    let hasToken = false;
    try { hasToken = !!localStorage.getItem("wr_token"); } catch (e) { /* ignore */ }
    if (!hasToken) return;
    try {
      const r = await api.me();
      this.user = r.user;
      this.updateAuthUI();
      this.log("Session restored:", this.user.email);
      this.loadStats().catch(() => {});
      this.loadDonationsMap().catch(() => {});
    } catch (err) {
      if (err.status === 401 || err.status === 404) {
        this.log("Stored session is no longer valid — signed out");
        setToken("");
        this.user = null;
        this.updateAuthUI();
      } else {
        console.warn("Could not restore session:", err.message || err);
      }
    }
  },

  bindNav() {
    document.querySelectorAll(".nav-links a").forEach((a) => {
      a.addEventListener("click", (e) => {
        e.preventDefault();
        const onclick = a.getAttribute("onclick");
        if (!onclick) return;
        const match = onclick.match(/showPage\('([^']+)'\)/);
        if (!match) return;
        this.log("Nav click:", match[1]);
        this.showPage(match[1]);
      });
    });
  },

  bindForms() {
    // Signup
    const signup = document.getElementById("signupForm");
    if (signup) {
      this.log("Found signup form");
      signup.onsubmit = async (e) => {
        e.preventDefault();
        const btn = signup.querySelector('button[type="submit"]');
        const fd = new FormData(signup);
        const body = {
          name: (fd.get("name") || "").trim(),
          email: (fd.get("email") || "").trim(),
          password: fd.get("password") || "",
          role: fd.get("role"),
          city: (fd.get("city") || "").trim(),
          // Optional - donors may leave these blank
          phone: (fd.get("phone") || "").trim(),
          address: (fd.get("address") || "").trim(),
        };
        this.log("Signup body:", { ...body, password: "***" });
        if (btn) btn.disabled = true;
        try {
          const r = await api.register(body);
          this.log("Signup response:", r);
          if (r.needs_confirmation) {
            this.pendingSignup = { ...body, email: r.email || body.email };
            const panel = document.getElementById("signupOtpPanel");
            const emailEl = document.getElementById("signupOtpEmail");
            const result = document.getElementById("signupOtpResult");
            if (emailEl) emailEl.textContent = this.pendingSignup.email;
            if (result) { result.textContent = r.message || "Verification code sent to your email."; result.className = "result"; result.style.display = "block"; }
            if (panel) panel.classList.remove("hidden");
            signup.querySelectorAll("input, select, button").forEach((el) => { el.disabled = true; });
            const codeInput = document.getElementById("signupOtpCode");
            if (codeInput) { codeInput.disabled = false; codeInput.value = ""; codeInput.focus(); }
            const confirmBtn = document.getElementById("confirmSignupBtn");
            if (confirmBtn) confirmBtn.disabled = false;
            return;
          }
          setToken(r.token);
          this.user = r.user;
          this.updateAuthUI();
          signup.reset();
          this.showPage("home");
        } catch (err) {
          console.error("Signup error:", err);
          alert(this.apiErrorMessage(err));
        } finally {
          if (btn) btn.disabled = false;
        }
      };
    } else {
      this.log("WARNING: signupForm not found!");
    }

    // Login
    const login = document.getElementById("loginForm");
    if (login) {
      this.log("Found login form");
      login.onsubmit = async (e) => {
        e.preventDefault();
        const btn = login.querySelector('button[type="submit"]');
        const fd = new FormData(login);
        if (btn) btn.disabled = true;
        try {
          const r = await api.login({ email: fd.get("email"), password: fd.get("password") });
          this.log("Login response:", r);
          setToken(r.token);
          this.user = r.user;
          this.updateAuthUI();
          this.showPage("home");
        } catch (err) {
          console.error("Login error:", err);
          alert(this.apiErrorMessage(err));
        } finally {
          if (btn) btn.disabled = false;
        }
      };
    } else {
      this.log("WARNING: loginForm not found!");
    }

    // Donate
    const donate = document.getElementById("donateForm");
    if (donate) {
      const locBtn = document.getElementById("useLocationBtn");
      if (locBtn) locBtn.onclick = () => this.useCurrentLocation();
      const donateItemSel = donate.querySelector('select[name="item"]');
      const donateOtherInput = document.getElementById("donateOtherItem");
      if (donateItemSel && donateOtherInput) {
        const toggleDonateOther = () => {
          const isOther = donateItemSel.value === "other";
          donateOtherInput.style.display = isOther ? "" : "none";
          if (!isOther) donateOtherInput.value = "";
        };
        donateItemSel.addEventListener("change", toggleDonateOther);
        toggleDonateOther();
      }

      donate.onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(donate);
        let item = fd.get("item") || "";
        if (item === "other") {
          item = (fd.get("otherItem") || "").trim();
        }
        if (!item) {
          const el = document.getElementById("donateResult");
          if (el) { el.textContent = "Please enter the item name (the Other option needs a text value)."; el.className = "result error"; }
          return;
        }
        const lat = donate.dataset.lat ? parseFloat(donate.dataset.lat) : null;
        const lng = donate.dataset.lng ? parseFloat(donate.dataset.lng) : null;
        try {
          await api.createDonation({
            item: item,
            quantity: parseInt(fd.get("quantity")) || 0,
            city: fd.get("city"),
            pincode: fd.get("pincode"),
            address: fd.get("address"),
            lat,
            lng,
          });
          const el = document.getElementById("donateResult");
          if (el) {
            el.textContent = "Donation registered successfully!";
            el.className = "result";
          }
          donate.reset();
          delete donate.dataset.lat;
          delete donate.dataset.lng;
          const status = document.getElementById("locationStatus");
          if (status) status.textContent = "";
          this.loadStats();
          this.loadDonationsMap();
          this.loadDonationsList().catch(() => {});
        } catch (err) {
          const el = document.getElementById("donateResult");
          if (el) {
            el.textContent = err.data?.error || "Failed to register donation";
            el.className = "result error";
          }
        }
      };
    }

    // Request
    const reqForm = document.getElementById("requestForm");
    if (reqForm) {
      const reqItemSel = reqForm.querySelector('select[name="item"]');
      const reqOtherInput = document.getElementById("requestOtherItem");
      if (reqItemSel && reqOtherInput) {
        const toggleReqOther = () => {
          const isOther = reqItemSel.value === "other";
          reqOtherInput.style.display = isOther ? "" : "none";
          if (!isOther) reqOtherInput.value = "";
        };
        reqItemSel.addEventListener("change", toggleReqOther);
        toggleReqOther();
      }
      const reqLocBtn = document.getElementById("reqUseLocationBtn");
      if (reqLocBtn) reqLocBtn.onclick = () => this.useCurrentLocationForRequest();
      reqForm.onsubmit = async (e) => {
        e.preventDefault();
        const fd = new FormData(reqForm);
        let item = fd.get("item") || "";
        if (item === "other") {
          item = (fd.get("otherItem") || "").trim();
        }
        if (!item) {
          const el = document.getElementById("requestResult");
          if (el) { el.textContent = "Please enter the item name (the Other option needs a text value)."; el.className = "result error"; }
          return;
        }
        const lat = reqForm.dataset.lat ? parseFloat(reqForm.dataset.lat) : null;
        const lng = reqForm.dataset.lng ? parseFloat(reqForm.dataset.lng) : null;
        try {
          await api.createRequest({
            item: item,
            quantity: parseInt(fd.get("quantity")) || 0,
            urgency: fd.get("urgency"),
            city: fd.get("city"),
            pincode: fd.get("pincode") || "",
            address: fd.get("address"),
            lat,
            lng,
          });
          const el = document.getElementById("requestResult");
          if (el) {
            el.textContent = "Request submitted successfully!";
            el.className = "result";
          }
          reqForm.reset();
          delete reqForm.dataset.lat;
          delete reqForm.dataset.lng;
          const st = document.getElementById("reqLocationStatus");
          if (st) st.textContent = "";
          this.loadRequests();
        } catch (err) {
          const el = document.getElementById("requestResult");
          if (el) {
            el.textContent = err.data?.error || "Failed to submit request";
            el.className = "result error";
          }
        }
      };
    }

    // Profile (optional mobile / address / city / pincode / organisation)
    const profileForm = document.getElementById("profileForm");
    if (profileForm) {
      profileForm.onsubmit = async (e) => {
        e.preventDefault();
        const btn = profileForm.querySelector('button[type="submit"]');
        const result = document.getElementById("profileResult");
        const fd = new FormData(profileForm);
        const body = {
          name: (fd.get("name") || "").trim(),
          phone: (fd.get("phone") || "").trim(),
          address: (fd.get("address") || "").trim(),
          city: (fd.get("city") || "").trim(),
          pincode: (fd.get("pincode") || "").trim(),
          organization: (fd.get("organization") || "").trim(),
        };
        if (btn) btn.disabled = true;
        if (result) { result.textContent = ""; result.className = "result"; }
        try {
          const r = await api.updateProfile(body);
          this.user = r.user;
          this.updateAuthUI();
          this.fillProfileForm();
          this.renderProfileSummary();
          if (result) { result.textContent = "Profile saved."; result.className = "result"; }
          this.log("Profile updated:", this.user.email);
        } catch (err) {
          console.error("Profile update failed:", err);
          if (result) {
            result.textContent = this.apiErrorMessage(err);
            result.className = "result error";
          }
        } finally {
          if (btn) btn.disabled = false;
        }
      };
    }
  },

  // -------- Navigation --------
  showPage(id) {
    if (id === "signup") {
      const panel = document.getElementById("signupOtpPanel");
      const result = document.getElementById("signupOtpResult");
      const signup = document.getElementById("signupForm");
      if (panel) panel.classList.add("hidden");
      if (result) { result.textContent = ""; result.className = "result"; result.style.display = "none"; }
      if (signup) signup.querySelectorAll("input, select, button").forEach((el) => { el.disabled = false; });
    }
    this.log("showPage:", id);
    document.querySelectorAll(".page").forEach((p) => p.classList.add("hidden"));
    const page = document.getElementById(id + "Page") || document.getElementById(id);
    if (page) {
      page.classList.remove("hidden");
      this.log("Page shown:", id);
    } else {
      this.log("WARNING: Page not found:", id);
    }

    // Highlight nav
    document.querySelectorAll(".nav-links a").forEach((a) => {
      const onclick = a.getAttribute("onclick");
      a.style.fontWeight = (onclick && onclick.includes(id)) ? "800" : "500";
    });

    switch (id) {
      case "home":
        if (this.map) this.map.invalidateSize();
        this.loadStats().catch(() => {});
        this.loadDonationsList().catch(() => {});
        this.loadDonationsMap().catch(() => {});
        break;
      case "donate":
        break;
      case "requests":
        this.loadRequests().catch(() => {});
        break;
      case "newRequest":
        break;
      case "deliveries":
        this.loadDeliveries().catch(() => {});
        break;
      case "dashboard":
        this.loadDashboard().catch(() => {});
        break;
      case "profile":
        this.loadProfile().catch(() => {});
        break;
      case "login":
      case "signup":
        break;
    }
  },

  refreshPage() {
    const active = [...document.querySelectorAll(".page")].find((p) => !p.classList.contains("hidden"));
    if (active && active.id === "deliveriesPage") this.loadDeliveries().catch(() => {});
    if (active && active.id === "dashboardPage") this.loadDashboard().catch(() => {});
  },

  updateAuthUI() {
    const actions = document.getElementById("navActions");
    const profileLink = document.getElementById("navProfileLink");
    if (profileLink) profileLink.classList.toggle("hidden", !this.user);
    if (!actions) return;
    if (this.user) {
      actions.innerHTML = `
        <span class="nav-user" onclick="app.showPage('profile')" title="View your profile">${esc(this.user.name)} (${esc(this.user.role)})</span>
        <button class="btn btn-outline" onclick="app.logout()">Sign out</button>
      `;
    } else {
      actions.innerHTML = `<button class="btn btn-outline" onclick="app.showPage('login')">Sign in</button>`;
    }
  },

  toggleResetPanel() {
    const panel = document.getElementById("resetPanel");
    if (panel) panel.classList.toggle("hidden");
  },

  async sendResetCode() {
    const email = (document.getElementById("resetEmail")?.value || "").trim();
    const result = document.getElementById("resetResult");
    if (!email) {
      if (result) { result.textContent = "Enter your email address first."; result.className = "result error"; result.style.display = "block"; }
      return;
    }
    try {
      const r = await api.forgotPassword({ email });
      if (result) { result.textContent = r.message || "If this email is registered, a reset code was sent."; result.className = "result"; result.style.display = "block"; }
    } catch (err) {
      if (result) { result.textContent = this.apiErrorMessage(err); result.className = "result error"; result.style.display = "block"; }
    }
  },

  async submitResetPassword() {
    const email = (document.getElementById("resetEmail")?.value || "").trim();
    const code = (document.getElementById("resetCode")?.value || "").trim();
    const newPassword = document.getElementById("resetNewPassword")?.value || "";
    const result = document.getElementById("resetResult");
    if (!email || !code || !newPassword) {
      if (result) { result.textContent = "Email, reset code, and new password are required."; result.className = "result error"; result.style.display = "block"; }
      return;
    }
    try {
      const r = await api.resetPassword({ email, code, new_password: newPassword });
      if (result) { result.textContent = r.message || "Password reset successful. You can now sign in."; result.className = "result"; result.style.display = "block"; }
      const login = document.getElementById("loginForm");
      if (login) {
        const emailInput = login.querySelector('input[name="email"]');
        const passInput = login.querySelector('input[name="password"]');
        if (emailInput) emailInput.value = email;
        if (passInput) passInput.value = "";
      }
    } catch (err) {
      if (result) { result.textContent = this.apiErrorMessage(err); result.className = "result error"; result.style.display = "block"; }
    }
  },

  async confirmSignupOtp() {
    const pending = this.pendingSignup;
    const codeEl = document.getElementById("signupOtpCode");
    const result = document.getElementById("signupOtpResult");
    const btn = document.getElementById("confirmSignupBtn");
    const code = (codeEl?.value || "").trim();
    if (!pending || !pending.email) {
      if (result) { result.textContent = "Please sign up again."; result.className = "result error"; result.style.display = "block"; }
      return;
    }
    if (!code) {
      if (result) { result.textContent = "Enter the verification code from your email."; result.className = "result error"; result.style.display = "block"; }
      return;
    }
    if (btn) btn.disabled = true;
    try {
      const r = await api.confirmSignup({ ...pending, code });
      setToken(r.token);
      this.user = r.user;
      this.pendingSignup = null;
      const signup = document.getElementById("signupForm");
      if (signup) {
        signup.reset();
        signup.querySelectorAll("input, select, button").forEach((el) => { el.disabled = false; });
      }
      const panel = document.getElementById("signupOtpPanel");
      if (panel) panel.classList.add("hidden");
      if (result) { result.textContent = ""; result.className = "result"; result.style.display = "none"; }
      this.updateAuthUI();
      this.showPage("home");
    } catch (err) {
      if (result) { result.textContent = this.apiErrorMessage(err); result.className = "result error"; result.style.display = "block"; }
    } finally {
      if (btn) btn.disabled = false;
    }
  },

  async resendSignupOtp() {
    const pending = this.pendingSignup;
    const result = document.getElementById("signupOtpResult");
    if (!pending || !pending.email) {
      if (result) { result.textContent = "Please sign up again."; result.className = "result error"; result.style.display = "block"; }
      return;
    }
    try {
      const r = await api.resendConfirmation({ email: pending.email });
      if (result) { result.textContent = r.message || "A new code was sent."; result.className = "result"; result.style.display = "block"; }
    } catch (err) {
      if (result) { result.textContent = this.apiErrorMessage(err); result.className = "result error"; result.style.display = "block"; }
    }
  },

  async logout() {
    try { await api.logout(); } catch (e) { /* ignore */ }
    setToken("");
    this.user = null;
    this.updateAuthUI();
    this.showPage("home");
  },

  // -------- Profile --------
  fillProfileForm() {
    const form = document.getElementById("profileForm");
    if (!form || !this.user) return;
    const set = (name, value) => {
      const el = form.elements[name];
      if (el) el.value = value || "";
    };
    set("name", this.user.name);
    set("phone", this.user.phone);
    set("address", this.user.address);
    set("city", this.user.city);
    set("pincode", this.user.pincode);
    set("organization", this.user.organization);
  },

  renderProfileSummary() {
    const summary = document.getElementById("profileSummary");
    if (!summary) return;
    const u = this.user;
    if (!u) { summary.innerHTML = ""; return; }
    const provider = (u.auth_provider === "google" || u.auth_provider === "google_demo") ? "Google" : "Email";
    const since = u.created_at ? String(u.created_at).slice(0, 10) : "";
    summary.innerHTML = `
      <p><b>${esc(u.name)}</b> · ${esc(u.email)}</p>
      <p class="note">Signed in with ${esc(provider)} · Role: ${esc(u.role)}${since ? " · Member since " + esc(since) : ""}</p>
    `;
  },

  async loadProfile() {
    const form = document.getElementById("profileForm");
    const signedOut = document.getElementById("profileSignedOut");
    const result = document.getElementById("profileResult");
    if (result) { result.textContent = ""; result.className = "result"; }

    if (!this.user) {
      this.renderProfileSummary();
      if (form) form.classList.add("hidden");
      if (signedOut) signedOut.classList.remove("hidden");
      return;
    }

    this.renderProfileSummary();
    this.fillProfileForm();
    if (form) form.classList.remove("hidden");
    if (signedOut) signedOut.classList.add("hidden");

    // Refresh the latest profile from the server (also validates the token)
    try {
      const r = await api.me();
      this.user = r.user;
      this.updateAuthUI();
      this.fillProfileForm();
      this.renderProfileSummary();
    } catch (err) {
      if (err.status === 401 || err.status === 404) {
        setToken("");
        this.user = null;
        this.updateAuthUI();
        this.renderProfileSummary();
        if (form) form.classList.add("hidden");
        if (signedOut) signedOut.classList.remove("hidden");
      }
    }
  },

  // -------- Continue with Google --------
  bindGoogleModal() {
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") this.closeGoogleModal();
    });
  },

  async continueWithGoogle(context = "login") {
    this._googleContext = context;
    try {
      if (!this.googleProviders) this.googleProviders = await api.authProviders();
    } catch (e) {
      this.googleProviders = { google: { enabled: false, demo: true } };
    }
    const g = (this.googleProviders && this.googleProviders.google) || {};
    if (g.enabled && g.client_id) {
      this.log("Continue with Google: real OAuth redirect");
      this.startGoogleOAuth(g.client_id);
    } else if (g.demo) {
      this.log("Continue with Google: local demo account chooser");
      this.openGoogleModal(context);
    } else {
      this.log("Continue with Google: not configured on this server");
      alert("Google sign-in is not configured on this server. Please sign in with email and password.");
    }
  },

  startGoogleOAuth(clientId) {
    const nonce = this.randomString(24);
    const state = this.randomString(24);
    try {
      sessionStorage.setItem("wr_google_state", state);
      sessionStorage.setItem("wr_google_nonce", nonce);
      sessionStorage.setItem("wr_google_context", this._googleContext || "login");
      // Carry over any optional profile fields the user typed on the Sign up
      // form (never required). They are only saved if actually filled in.
      if (this._googleContext === "signup") {
        const sf = document.getElementById("signupForm");
        const optionalProfile = {};
      if (sf) {
        for (const field of ["phone", "address", "city"]) {
          const v = (sf.querySelector(`[name="${field}"]`)?.value || "").trim();
          if (v) optionalProfile[field] = v;
        }
        const roleEl = sf.querySelector('[name="role"]');
        if (roleEl && roleEl.value) optionalProfile.role = roleEl.value;
      }
        sessionStorage.setItem("wr_google_profile", JSON.stringify(optionalProfile));
      } else {
        sessionStorage.removeItem("wr_google_profile");
      }
    } catch (e) { /* sessionStorage unavailable */ }
    const params = new URLSearchParams({
      client_id: clientId,
      redirect_uri: window.location.origin + "/",
      response_type: "id_token",
      scope: "openid email profile",
      nonce,
      state,
      prompt: "select_account",
    });
    window.location.href = "https://accounts.google.com/o/oauth2/v2/auth?" + params.toString();
  },

  async handleGoogleRedirect() {
    const hash = window.location.hash || "";
    if (!hash || hash.length < 2) return;
    const params = new URLSearchParams(hash.slice(1));
    const idToken = params.get("id_token");
    const oauthError = params.get("error");
    if (!idToken && !oauthError) return;

    // Clean the token out of the URL immediately.
    try { history.replaceState(null, "", window.location.pathname + window.location.search); } catch (e) {}

    if (oauthError) {
      this.log("Google sign-in cancelled/denied:", oauthError);
      return;
    }

    let savedState = "";
    let nonce = "";
    let optionalProfile = {};
    try {
      savedState = sessionStorage.getItem("wr_google_state") || "";
      nonce = sessionStorage.getItem("wr_google_nonce") || "";
      const rawProfile = sessionStorage.getItem("wr_google_profile") || "";
      if (rawProfile) optionalProfile = JSON.parse(rawProfile) || {};
      sessionStorage.removeItem("wr_google_state");
      sessionStorage.removeItem("wr_google_nonce");
      sessionStorage.removeItem("wr_google_profile");
    } catch (e) { /* ignore */ }
    const state = params.get("state") || "";
    if (savedState && state !== savedState) {
      alert("Google sign-in could not be verified (state mismatch). Please try again.");
      return;
    }
    try {
      const r = await api.googleAuth({ credential: idToken, nonce, ...optionalProfile });
      this.finishGoogleLogin(r);
    } catch (err) {
      console.error("Google sign-in failed:", err);
      alert(this.apiErrorMessage(err));
    }
  },

  // Friendly error text for any failed API call (includes HTTP status).
  apiErrorMessage(err) {
    const msg = (err && err.data && err.data.error) || (err && err.message) || "Something went wrong";
    return err && err.status ? `${msg} (HTTP ${err.status})` : msg;
  },

  openGoogleModal(context) {
    const modal = document.getElementById("googleModal");
    if (!modal) return;
    this._googleContext = context || "login";
    // Prefill role/city from the signup form when continuing from Sign up
    if (this._googleContext === "signup") {
      const sf = document.getElementById("signupForm");
      if (sf) {
        const roleVal = sf.querySelector('[name="role"]')?.value;
        const cityVal = sf.querySelector('[name="city"]')?.value;
        const roleEl = document.getElementById("googleDemoRole");
        const cityEl = document.getElementById("googleDemoCity");
        if (roleEl && roleVal) roleEl.value = roleVal;
        if (cityEl && cityVal !== undefined) cityEl.value = cityVal.trim();
      }
    } else {
      // Never carry over a city from an earlier signup attempt into login.
      const cityEl = document.getElementById("googleDemoCity");
      if (cityEl) cityEl.value = "";
    }
    modal.classList.remove("hidden");
  },

  closeGoogleModal() {
    const modal = document.getElementById("googleModal");
    if (modal) modal.classList.add("hidden");
  },

  async useCurrentLocationForRequest() {
    const status = document.getElementById("reqLocationStatus");
    const form = document.getElementById("requestForm");
    const btn = document.getElementById("reqUseLocationBtn");
    const setStatus = (msg, isError) => {
      if (!status) return;
      status.textContent = msg;
      status.className = isError ? "note error-text" : "note";
    };

    if (!navigator.geolocation) {
      setStatus("Location is not supported by this browser. Please type the address.", true);
      return;
    }

    if (btn) btn.disabled = true;
    setStatus("Getting your location...");

    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const lat = pos.coords.latitude;
        const lng = pos.coords.longitude;
        if (form) {
          form.dataset.lat = lat;
          form.dataset.lng = lng;
        }
        const latEl = document.getElementById("reqLat");
        const lngEl = document.getElementById("reqLng");
        if (latEl) latEl.value = lat;
        if (lngEl) lngEl.value = lng;

        let filled = false;
        try {
          const url = `https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=${lat}&lon=${lng}&addressdetails=1&accept-language=en`;
          const resp = await fetch(url, { headers: { Accept: "application/json" } });
          if (resp.ok) {
            const g = await resp.json();
            const a = g.address || {};
            const city = a.city || a.town || a.village || a.municipality || a.suburb || a.state_district || a.state || "";
            const pincode = a.postcode || "";
            const road = [a.house_number, a.road].filter(Boolean).join(" ");
            const area = a.suburb || a.neighbourhood || a.city_district || "";
            const address = [road, area].filter(Boolean).join(", ")
              || (g.display_name || "").split(",").slice(0, 3).join(",").trim();
            if (form) {
              const set = (name, val) => {
                const el = form.elements[name];
                if (el && val) { el.value = val; filled = true; }
              };
              set("city", city);
              set("pincode", pincode);
              set("address", address);
            }
          }
        } catch (e) {
          // geocoder failed, but coords are still saved
        }
        setStatus(
          filled
            ? "Location added from your device. Please check the details before submitting."
            : "Coordinates captured, but the address lookup failed. Please type city, pincode and address.",
          !filled
        );
        if (btn) btn.disabled = false;
      },
      (err) => {
        const msg = err.code === 1
          ? "Location permission denied. Allow it in the browser or type the address manually."
          : "Could not get your location: " + (err.message || "unknown error");
        setStatus(msg, true);
        if (btn) btn.disabled = false;
      },
      { enableHighAccuracy: false, timeout: 15000, maximumAge: 60000 }
    );
  },

  async demoGoogleLogin(email, name) {
    // The Google dialog asks which role the user is joining as
    // (the "I am joining as" select in the demo modal).
    let role = (document.getElementById("googleDemoRole")?.value) || "donor";
    let city = "";
    let phone = "";
    let address = "";
    if (this._googleContext === "signup") {
      // Only pass optional fields that the user actually filled in.
      const sf = document.getElementById("signupForm");
      if (sf) {
        city = (sf.querySelector('[name="city"]')?.value || "").trim();
        phone = (sf.querySelector('[name="phone"]')?.value || "").trim();
        address = (sf.querySelector('[name="address"]')?.value || "").trim();
      }
    } else {
      const cityEl = document.getElementById("googleDemoCity");
      city = ((cityEl && cityEl.value) || "").trim();
    }
    await this.submitGoogleDemo({ email, name, role, city, phone, address });
  },

  async demoGoogleLoginCustom() {
    const emailEl = document.getElementById("googleDemoEmail");
    const nameEl = document.getElementById("googleDemoName");
    const cityEl = document.getElementById("googleDemoCity");
    const email = (emailEl?.value || "").trim().toLowerCase();
    const name = (nameEl?.value || "").trim();
    if (!email || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
      alert("Enter a valid Google email address (e.g. you@gmail.com)");
      return;
    }
    const roleEl = document.getElementById("googleDemoRole");
    const role = (roleEl && roleEl.value) || "donor";
    const body = {
      email,
      name: name || email.split("@")[0].replace(/[._-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
      role,
      city: (cityEl?.value || "").trim(),
    };
    // No invented fields: only send optional data the user explicitly typed.
    if (this._googleContext === "signup") {
      const sf = document.getElementById("signupForm");
      if (sf) {
        body.phone = (sf.querySelector('[name="phone"]')?.value || "").trim();
        body.address = (sf.querySelector('[name="address"]')?.value || "").trim();
      }
    }
    await this.submitGoogleDemo(body);
  },

  async submitGoogleDemo(body) {
    try {
      this.log("Google demo sign-in:", body.email);
      const r = await api.googleAuth({ demo: true, ...body });
      this.closeGoogleModal();
      this.finishGoogleLogin(r);
    } catch (err) {
      console.error("Google sign-in failed:", err);
      alert(this.apiErrorMessage(err));
    }
  },

  finishGoogleLogin(r) {
    setToken(r.token);
    this.user = r.user;
    this.updateAuthUI();
    this.showPage("home");
    this.log(
      "Signed in with Google:",
      r.user.email,
      r.created ? "(new account)" : "(existing account)"
    );
  },

  randomString(len = 24) {
    const bytes = new Uint8Array(len);
    if (window.crypto && window.crypto.getRandomValues) {
      window.crypto.getRandomValues(bytes);
    } else {
      for (let i = 0; i < len; i++) bytes[i] = Math.floor(Math.random() * 256);
    }
    return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("").slice(0, len);
  },

  // -------- Data loading --------
  async loadStats() {
    try {
      const r = await api.stats();
      const set = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
      set("statDonated", r.total_donated ?? "-");
      set("statDelivered", r.total_delivered ?? "-");
      set("statRequests", r.fulfilled_requests ?? "-");
      set("dTotalDonated", r.total_donated ?? "-");
      set("dTotalDelivered", r.total_delivered ?? "-");
      set("dRequests", r.requests_count ?? "-");
      set("dFulfilled", r.fulfilled_requests ?? "-");
      set("dPending", r.pending_deliveries ?? "-");
      set("dUrgent", r.urgent_requests ?? "-");
    } catch (e) {
      // stats requires auth — ignore silently if not logged in
    }
  },

  async loadDonationsList() {
    try {
      const r = await api.listDonations({ available: "true" });
      const list = document.getElementById("donationsList");
      if (!list) return;
      list.innerHTML = "";
      const items = r.donations || [];
      if (items.length === 0) {
        list.innerHTML = "<p class='note'>No available donations yet.</p>";
        return;
      }
      const role = this.user?.role || "";
      items.forEach((d) => {
        const el = document.createElement("div");
        el.className = "item-card";
        const canMatch = role === "ngo" || role === "volunteer" || (role === "donor" && d.donor_id === this.user?.user_id);
        const canDelete = role === "donor" && d.donor_id === this.user?.user_id;
        let actions = "";
        if (canMatch) actions += `<button class="btn btn-outline" onclick="app.recommendForDonation('${esc(d.donation_id)}', this)">Find matches</button> `;
        if (canDelete) actions += `<button class="btn btn-outline" onclick="app.deleteDonation('${esc(d.donation_id)}')">Delete</button>`;
        el.innerHTML = `
          <div class="meta">
            <h4>${esc(d.item)}</h4>
            <p><b>${esc(d.quantity)}</b> available <b>|</b> ${esc(d.city)}</p>
            <p>Donor: ${esc(d.donor_name || "Unknown")}</p>
            <div id="matches-${esc(d.donation_id)}" class="note" style="margin-top:.5rem;"></div>
          </div>
          ${actions ? `<div class="actions">${actions}</div>` : ""}
        `;
        list.appendChild(el);
      });
    } catch (e) {
      const list = document.getElementById("donationsList");
      if (list) {
        if (e && e.status === 401) {
          list.innerHTML = "<p class='note'>Sign in to see available donations and match them to requests.</p>";
        } else {
          list.innerHTML = "<p class='note'>Could not load donations. " + esc(this.apiErrorMessage(e)) + "</p>";
        }
      }
      console.error("donations list failed", e);
    }
  },

  async deleteDonation(id) {
    if (!confirm("Delete this donation?")) return;
    try {
      await api.deleteDonation(id);
      this.loadDonationsList();
      this.loadDonationsMap();
      this.loadStats().catch(() => {});
    } catch (err) {
      alert(this.apiErrorMessage(err));
    }
  },

  async recommendForDonation(donationId, btn) {
    const box = document.getElementById("matches-" + donationId);
    if (box) box.textContent = "Finding best matching requests...";
    if (btn) btn.disabled = true;
    try {
      const r = await api.recommend({ donation_id: donationId });
      const recs = r.recommendations || [];
      if (!box) return;
      if (recs.length === 0) {
        box.innerHTML = "<span class='note'>No matching open requests found for this item/city.</span>";
        return;
      }
      box.innerHTML = `<div style="margin-top:.5rem"><b>Recommended requests (by urgency/distance/need):</b></div>` +
        recs.map((rec) => `
          <div class="item-card" style="margin-top:.5rem">
            <div class="meta">
              <p><b>${esc(rec.ngo_name || "NGO")}</b> — needs ${esc(rec.item)} (${esc(rec.urgency)})</p>
              <p>Needed: ${esc(rec.needed)} | Fulfils: ${esc(rec.recommended_quantity)} | Left after: ${esc(rec.shortage_after)}</p>
              <p>Distance: ${esc(rec.distance_km)} km | Score: ${esc(rec.score)}</p>
            </div>
            <div class="actions">
              <button class="btn btn-primary" onclick="app.allocateDonation('${esc(donationId)}','${esc(rec.request_id)}', this)">Allocate</button>
            </div>
          </div>
        `).join("");
    } catch (err) {
      if (box) box.textContent = this.apiErrorMessage(err);
    } finally {
      if (btn) btn.disabled = false;
    }
  },

  async allocateDonation(donationId, requestId, btn) {
    const qtyStr = prompt("Quantity to allocate (leave blank for max possible):", "");
    if (qtyStr === null) return;
    const body = { donation_id: donationId, request_id: requestId };
    if (qtyStr.trim() !== "") {
      const q = parseInt(qtyStr, 10);
      if (!Number.isFinite(q) || q <= 0) { alert("Enter a valid quantity."); return; }
      body.quantity = q;
    }
    if (btn) btn.disabled = true;
    try {
      const r = await api.createAllocation(body);
      alert("Allocated. Delivery created (code: " + (r.delivery?.delivery_code || "see Deliveries page") + ").");
      this.loadDonationsList();
      this.loadDonationsMap();
      this.loadRequests().catch(() => {});
      this.loadDeliveries().catch(() => {});
      this.loadStats().catch(() => {});
    } catch (err) {
      alert(this.apiErrorMessage(err));
    } finally {
      if (btn) btn.disabled = false;
    }
  },

  async loadDashboard() {
    try {
      const r = await api.stats();
      const set = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
      set("dTotalDonated", r.total_donated ?? "-");
      set("dTotalDelivered", r.total_delivered ?? "-");
      set("dRequests", r.requests_count ?? "-");
      set("dFulfilled", r.fulfilled_requests ?? "-");
      set("dPending", r.pending_deliveries ?? "-");
      set("dUrgent", r.urgent_requests ?? "-");

      const shortage = await api.shortage();
      const list = document.getElementById("shortageList");
      if (!list) return;
      list.innerHTML = "";
      if (!shortage.shortages || shortage.shortages.length === 0) {
        list.innerHTML = "<p class='note'>No unmet needs right now. Excellent!</p>";
        return;
      }
      shortage.shortages.forEach((s) => {
        const el = document.createElement("div");
        el.className = "item-card";
        el.innerHTML = `
          <div class="meta">
            <h4>${esc(s.ngo_name)} — ${esc(s.item)}</h4>
            <p><b>Shortage:</b> ${esc(s.shortage)} <b>|</b> Fulfilled: ${esc(s.fulfilled)} / ${esc(s.total_required)}</p>
            <p><b>Urgency:</b> ${esc(s.urgency)} <b>|</b> City: ${esc(s.city)}</p>
          </div>
          <span class="badge badge-${esc(s.urgency)}">${esc(s.urgency)}</span>
        `;
        list.appendChild(el);
      });
    } catch (e) {
      console.error("dashboard load failed", e);
    }
  },

  async loadRequests() {
    try {
      const r = await api.listRequests();
      const list = document.getElementById("requestsList");
      if (!list) return;
      list.innerHTML = "";
      const items = r.requests || [];
      if (items.length === 0) {
        list.innerHTML = "<p class='note'>No requests yet.</p>";
        return;
      }
      items.forEach((req) => {
        const el = document.createElement("div");
        el.className = "item-card";
        const isOwner = !!(this.user && req.ngo_id === this.user.user_id);
        let actions = "";
        if (isOwner) {
          if (req.status === "open" || req.status === "partially_fulfilled") {
            actions += `<button class="btn btn-outline" onclick="app.completeRequest('${esc(req.request_id)}')">Mark completed</button> `;
          }
          actions += `<button class="btn btn-outline" onclick="app.deleteRequest('${esc(req.request_id)}')">Delete</button>`;
        }
        el.innerHTML = `
          <div class="meta">
            <h4>${esc(req.ngo_name)}</h4>
            <p><b>${esc(req.item)}</b> x ${esc(req.quantity)} <b>|</b> ${esc(req.city)}</p>
            <p>Status: ${esc(req.status)} <b>|</b> Remaining: ${Math.max(0, (Number(req.quantity) || 0) - (Number(req.fulfilled_quantity) || 0))}</p>
          </div>
          ${actions ? `<div class="actions">${actions}</div>` : ""}
          <span class="badge badge-${esc(req.urgency)}">${esc(req.urgency)}</span>
        `;
        list.appendChild(el);
      });
    } catch (e) {
      console.error("load requests failed", e);
      const list = document.getElementById("requestsList");
      if (list) {
        list.innerHTML = "<p class='note'>" + (e && e.status === 401
          ? "Sign in to view supply requests."
          : "Could not load requests. " + esc(this.apiErrorMessage(e))) + "</p>";
      }
    }
  },

  async loadDeliveries() {
    try {
      const r = await api.listDeliveries();
      const list = document.getElementById("deliveriesList");
      if (!list) return;
      list.innerHTML = "";
      const items = r.deliveries || [];
      if (items.length === 0) {
        list.innerHTML = "<p class='note'>No deliveries assigned yet.</p>";
        return;
      }
      items.forEach((d) => {
        const el = document.createElement("div");
        el.className = "item-card";
        const isVolunteer = this.user?.role === "volunteer";
        const isMine = d.volunteer_id && d.volunteer_id === (this.user?.user_id || "");
        let actions = "";
        if (isVolunteer && (d.status === "pending_volunteer" || (d.status === "assigned" && !d.volunteer_id))) {
          actions += `<button class="btn btn-primary" onclick="app.claimDelivery('${d.delivery_id}')">Claim</button>`;
        }
        if (isVolunteer && d.status === "assigned" && isMine) {
          actions += `<button class="btn btn-outline" onclick="app.pickupDelivery('${d.delivery_id}')">Mark Picked Up</button>`;
        }
        if (isVolunteer && d.status === "picked_up" && isMine) {
          actions += `<button class="btn btn-outline" onclick="app.confirmDelivery('${d.delivery_id}')">Confirm Delivered</button>`;
        }
        const statusLabel = d.status === "pending_volunteer" ? "Waiting for volunteer" : d.status;
        el.innerHTML = `
          <div class="meta">
            <h4>Delivery #${esc(String(d.delivery_id || "").slice(-6))}</h4>
            <p><b>Verification code:</b> <code>${esc(d.delivery_code)}</code> <b>|</b> ${esc(statusLabel)}</p>
            <p>Volunteer: ${esc(d.volunteer_name || "Unassigned")} <b>|</b> Allocation: ${esc(String(d.allocation_id || "").slice(-6))}</p>
            ${d.status !== "delivered" ? "<p class='note'>Share this code with the volunteer only after items are received.</p>" : "<p class='note'>Delivery confirmed.</p>"}
          </div>
          ${actions ? `<div class="actions">${actions}</div>` : ""}
        `;
        list.appendChild(el);
      });
    } catch (e) {
      console.error("load deliveries failed", e);
      const list = document.getElementById("deliveriesList");
      if (list) {
        list.innerHTML = "<p class='note'>" + (e && e.status === 401
          ? "Sign in to view deliveries and verification codes."
          : "Could not load deliveries. " + esc(this.apiErrorMessage(e))) + "</p>";
      }
    }
  },

  async loadDonationsMap() {
    try {
      const r = await api.listDonations({ available: "true" });
      const donations = r.donations || [];
      if (!this.map) return;
      this.markers.forEach((m) => this.map.removeLayer(m));
      this.markers = [];
      const cityCoords = { hyderabad: [17.385, 78.4867], delhi: [28.6139, 77.2090], mumbai: [19.076, 72.8777], bangalore: [12.9716, 77.5946], chennai: [13.0827, 80.2707] };
      donations.forEach((d) => {
        const base = cityCoords[(d.city || "").toLowerCase()] || [17.385, 78.4867];
        // Real coordinates (from "use my current location") when available,
        // otherwise an approximate spot near the city centre.
        const hasCoords = Number.isFinite(Number(d.lat)) && Number.isFinite(Number(d.lng))
          && (Number(d.lat) !== 0 || Number(d.lng) !== 0);
        const lat = hasCoords ? Number(d.lat) : base[0] + (Math.random() - 0.5) * 0.04;
        const lng = hasCoords ? Number(d.lng) : base[1] + (Math.random() - 0.5) * 0.04;
        const m = L.marker([lat, lng]).addTo(this.map).bindPopup(`<b>${esc(d.item)}</b> x ${esc(d.quantity)}<br>${esc(d.city)}<br>Donor: ${esc(d.donor_name)}`);
        this.markers.push(m);
      });
    } catch (e) {
      console.error("map load failed", e);
    }
  },

  // -------- Actions --------
  async claimDelivery(id) {
    try {
      await api.claimDelivery(id);
      this.loadDeliveries();
    } catch (err) {
      alert(err.data?.error || "Could not claim delivery");
    }
  },
  async pickupDelivery(id) {
    try {
      await api.pickupDelivery(id);
      this.loadDeliveries();
    } catch (err) {
      alert(err.data?.error || "Could not mark picked up");
    }
  },
  async confirmDelivery(id) {
    const code = prompt("Enter the delivery verification code shown to the shelter:");
    if (!code) return;
    try {
      await api.deliverDelivery(id, code);
      this.loadDeliveries();
      this.loadStats().catch(() => {});
      alert("Delivery confirmed! Thank you.");
    } catch (err) {
      alert(this.apiErrorMessage(err));
    }
  },

  async verifyDeliveryCode() {
    const input = document.getElementById("verifyCodeInput");
    const result = document.getElementById("verifyResult");
    const code = (input?.value || "").trim();
    if (!code) {
      if (result) { result.textContent = "Enter a delivery code to verify."; result.className = "result error"; }
      return;
    }
    try {
      const r = await api.verifyCode(code);
      if (result) {
        if (r.valid) {
          result.textContent = `Valid: delivery ${r.delivery_id} is ${r.status} (volunteer: ${r.volunteer_name || "assigned"}).`;
          result.className = "result";
        } else {
          result.textContent = r.error || "Invalid or unknown delivery code.";
          result.className = "result error";
        }
      }
    } catch (err) {
      if (result) { result.textContent = this.apiErrorMessage(err); result.className = "result error"; }
    }
  },

  // -------- Current location (donation form) --------
  async useCurrentLocation() {
    const status = document.getElementById("locationStatus");
    const form = document.getElementById("donateForm");
    const btn = document.getElementById("useLocationBtn");
    const setStatus = (msg, isError) => {
      if (!status) return;
      status.textContent = msg;
      status.className = isError ? "note error-text" : "note";
    };

    if (!navigator.geolocation) {
      setStatus("Location is not supported by this browser. Please type the address.", true);
      return;
    }

    if (btn) btn.disabled = true;
    setStatus("Getting your location…");

    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const lat = pos.coords.latitude;
        const lng = pos.coords.longitude;
        if (form) {
          form.dataset.lat = lat;
          form.dataset.lng = lng;
        }
        let filled = false;
        try {
          // Free reverse geocoding (OpenStreetMap Nominatim)
          const url = `https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=${lat}&lon=${lng}&addressdetails=1&accept-language=en`;
          const resp = await fetch(url, { headers: { Accept: "application/json" } });
          if (resp.ok) {
            const g = await resp.json();
            const a = g.address || {};
            const city = a.city || a.town || a.village || a.municipality || a.suburb || a.state_district || a.state || "";
            const pincode = a.postcode || "";
            const road = [a.house_number, a.road].filter(Boolean).join(" ");
            const area = a.suburb || a.neighbourhood || a.city_district || "";
            const address = [road, area].filter(Boolean).join(", ")
              || (g.display_name || "").split(",").slice(0, 3).join(",").trim();
            if (form) {
              const set = (name, val) => {
                const el = form.elements[name];
                if (el && val) { el.value = val; filled = true; }
              };
              set("city", city);
              set("pincode", pincode);
              set("address", address);
            }
          }
        } catch (e) {
          // Offline or geocoder blocked: coordinates are still kept.
        }
        setStatus(
          filled
            ? "Location added from your device. Please check the details before donating."
            : "Coordinates captured, but the address lookup failed. Please type city, pincode and address.",
          !filled
        );
        if (btn) btn.disabled = false;
      },
      (err) => {
        const msg = err.code === 1
          ? "Location permission denied. Allow it in the browser or type the address manually."
          : "Could not get your location: " + (err.message || "unknown error");
        setStatus(msg, true);
        if (btn) btn.disabled = false;
      },
      { enableHighAccuracy: false, timeout: 15000, maximumAge: 60000 }
    );
  },

  async deleteRequest(id) {
    if (!confirm("Delete this request permanently?")) return;
    try {
      await api.deleteRequest(id);
      this.loadRequests();
    } catch (err) {
      alert(this.apiErrorMessage(err));
    }
  },
  async completeRequest(id) {
    try {
      await api.setRequestStatus(id, "completed");
      this.loadRequests();
    } catch (err) {
      alert(this.apiErrorMessage(err));
    }
  },

  // -------- Map --------
  initMap() {
    // Leaflet is optional: if the CDN is blocked, the rest of the app still works.
    if (typeof L === "undefined") {
      this.log("Leaflet not loaded yet — map skipped");
      return;
    }
    if (this.map) return; // already initialised
    try {
      this.map = L.map("map", { zoomControl: false }).setView([17.385, 78.4867], 12);
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution: "© OpenStreetMap contributors",
      }).addTo(this.map);
      this.log("Map initialized");
    } catch (e) {
      console.warn("Map init failed", e);
    }
  },
};

// Called by the async Leaflet script tag once it finishes loading.
// NOTE: `app` is declared with const, so it is NOT a property of window.
// Reference the binding directly instead of window.app.
window.__leafletReady = () => {
  app.initMap();
  app.loadDonationsMap().catch(() => {});
};

// Expose for debugging / inline handlers in other scripts.
window.app = app;

// Global error handler for unhandled promise rejections
window.addEventListener("unhandledrejection", (e) => {
  console.warn("Unhandled promise rejection:", e.reason);
});

document.addEventListener("DOMContentLoaded", () => {
  console.log("DOM loaded, initializing WarmRelay...");
  app.init();
});
