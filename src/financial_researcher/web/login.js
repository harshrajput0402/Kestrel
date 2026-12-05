(() => {
  const f = document.getElementById("login"), msg = document.getElementById("msg"), btn = document.getElementById("btn");
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    btn.disabled = true; btn.textContent = "Signing in…"; msg.hidden = true;
    try {
      const r = await fetch("/api/login", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: f.username.value, password: f.password.value }),
      });
      if (r.ok) { location.href = "/"; return; }
      let d = "Sign in failed."; try { d = (await r.json()).detail || d; } catch (_) {}
      msg.textContent = d; msg.hidden = false;
    } catch (_) { msg.textContent = "Cannot reach the server."; msg.hidden = false; }
    btn.disabled = false; btn.textContent = "Sign in";
  });
})();
