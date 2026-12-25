/* استوديو FLUX : صفحة الدخول */
(function () {
  "use strict";

  var form = document.getElementById("loginForm");
  var input = document.getElementById("password");
  var button = document.getElementById("loginBtn");
  var errorBox = document.getElementById("loginError");
  var errorText = document.getElementById("loginErrorText");

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    try { localStorage.setItem("flux-theme", theme); } catch (e) {}
  }

  function initTheme() {
    var saved = null;
    try { saved = localStorage.getItem("flux-theme"); } catch (e) {}
    if (!saved) {
      saved = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "dark" : "light";
    }
    applyTheme(saved);
  }

  function showError(message) {
    errorText.textContent = message;
    errorBox.classList.remove("hidden");
  }

  function clearError() {
    errorBox.classList.add("hidden");
    errorText.textContent = "";
  }

  function setBusy(on) {
    button.classList.toggle("busy", on);
    button.disabled = on;
    input.disabled = on;
  }

  document.getElementById("themeBtn").addEventListener("click", function () {
    applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark");
  });

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    clearError();
    var password = input.value;
    if (!password) {
      showError("اكتب كلمة السر الأول.");
      input.focus();
      return;
    }
    setBusy(true);
    fetch("/api/login", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: password })
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (response.ok) {
          window.location.href = "/";
          return;
        }
        var message = (data.error && data.error.message) || "حصل خطأ غير متوقع. جرّب تاني.";
        showError(message);
        setBusy(false);
        input.select();
      });
    }).catch(function () {
      showError("مفيش اتصال بالسيرفر. اتأكد إن البرنامج شغال على الجهاز.");
      setBusy(false);
    });
  });

  initTheme();
  input.focus();
})();
