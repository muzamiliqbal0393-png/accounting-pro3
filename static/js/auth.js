/* Auth screens: show / hide password + tiny client-side niceties. */
(function () {
  document.querySelectorAll("[data-toggle-password]").forEach(function (btn) {
    var input = document.getElementById(btn.getAttribute("data-toggle-password"));
    if (!input) return;
    btn.addEventListener("click", function () {
      var show = input.type === "password";
      input.type = show ? "text" : "password";
      btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
      btn.classList.toggle("is-on", show);
    });
  });
})();

/* ---- one-click demo account cards on the login page ------------------- */
document.querySelectorAll("[data-demo-email]").forEach(function (card) {
  card.addEventListener("click", function () {
    var form = card.closest("form") || document.querySelector("form[method=post]");
    var email = document.querySelector("#email");
    var pass = document.querySelector("#password");
    if (!form || !email || !pass) return;
    email.value = card.dataset.demoEmail;
    pass.value = card.dataset.demoPass;
    email.dispatchEvent(new Event("input", { bubbles: true }));
    pass.dispatchEvent(new Event("input", { bubbles: true }));
    if (form.requestSubmit) form.requestSubmit(); else form.submit();
  });
});
