(() => {
  "use strict";
  const form = document.querySelector("#login-form");
  const username = document.querySelector("#login-username");
  const password = document.querySelector("#login-password");
  const error = document.querySelector("#login-error");
  const submit = form.querySelector('button[type="submit"]');
  const submitLabel = submit.querySelector(".auth-submit-label");
  const togglePassword = document.querySelector("#password-toggle");
  const params = new URLSearchParams(location.search);
  const role = params.get("role");
  const view = params.get("view");

  if (role === "resident" || role === "technician") {
    username.value = role;
    password.value = role === "resident" ? "resident123" : "tech123";
  }

  if (togglePassword) {
    togglePassword.addEventListener("click", () => {
      const showing = password.type === "text";
      password.type = showing ? "password" : "text";
      togglePassword.textContent = showing ? "Show" : "Hide";
      togglePassword.setAttribute("aria-label", showing ? "Show password" : "Hide password");
      togglePassword.setAttribute("aria-pressed", String(!showing));
    });
  }

  document.querySelectorAll("[data-fill-user]").forEach(btn => btn.addEventListener("click", () => {
    username.value = btn.dataset.fillUser;
    password.value = btn.dataset.fillPass;
    form.requestSubmit();
  }));

  form.addEventListener("submit", async e => {
    e.preventDefault();
    error.classList.add("hidden");
    submit.disabled = true;
    if (submitLabel) submitLabel.textContent = "Signing in…";
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: username.value, password: password.value })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Sign-in failed.");
      location.replace(view ? `/login?view=${encodeURIComponent(view)}` : "/login");
    } catch (err) {
      error.textContent = err.message;
      error.classList.remove("hidden");
    } finally {
      submit.disabled = false;
      if (submitLabel) submitLabel.textContent = "Sign in";
    }
  });
})();
