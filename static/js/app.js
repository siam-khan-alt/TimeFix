"use strict";

(function () {
  const root = document.documentElement;
  const THEME_KEY = "timefix-theme";

  function applyTheme(theme) {
    root.dataset.theme = theme;
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch (error) {
      /* storage may be disabled; in-memory theme still works */
    }
  }

  function storedTheme() {
    try {
      return localStorage.getItem(THEME_KEY);
    } catch (error) {
      return null;
    }
  }

  document.addEventListener("click", (event) => {
    const toggle = event.target.closest("[data-theme-toggle]");
    if (!toggle) {
      return;
    }
    applyTheme(root.dataset.theme === "dark" ? "light" : "dark");
  });

  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-demo-login]");
    if (!button) {
      return;
    }
    event.preventDefault();
    const form = document.getElementById("login-form");
    if (!form) {
      return;
    }
    const fill = (selector, value) => {
      const field = form.querySelector(selector);
      if (!field) {
        return;
      }
      field.value = value || "";
      field.dispatchEvent(new Event("input", { bubbles: true }));
      field.dispatchEvent(new Event("change", { bubbles: true }));
    };
    fill("#id_username", button.dataset.demoPhone);
    fill("#id_password", button.dataset.demoPassword);
    const status = document.querySelector("[data-demo-status]");
    if (status) {
      status.textContent = button.dataset.demoFilled || "";
    }
    const submit = form.querySelector('button[type="submit"]');
    if (submit) {
      submit.focus();
    }
  });

  const media = window.matchMedia("(prefers-color-scheme: dark)");
  const onSystemChange = (event) => {
    if (!storedTheme()) {
      root.dataset.theme = event.matches ? "dark" : "light";
    }
  };
  if (typeof media.addEventListener === "function") {
    media.addEventListener("change", onSystemChange);
  }

  let swRegistration = null;

  function registerServiceWorker() {
    if (!("serviceWorker" in navigator) || !window.isSecureContext) {
      return;
    }
    navigator.serviceWorker
      .register("/sw.js", { scope: "/" })
      .then((registration) => {
        swRegistration = registration;
        registration.addEventListener("updatefound", () => {
          const worker = registration.installing;
          if (!worker) {
            return;
          }
          worker.addEventListener("statechange", () => {
            if (worker.state === "installed" && navigator.serviceWorker.controller) {
              document.dispatchEvent(new CustomEvent("timefix:update-ready"));
            }
          });
        });
      })
      .catch(() => {
        /* installability is a progressive enhancement */
      });
  }

  if (document.readyState === "complete") {
    registerServiceWorker();
  } else {
    window.addEventListener("load", registerServiceWorker, { once: true });
  }

  let deferredPrompt = null;

  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredPrompt = event;
    document.querySelectorAll("[data-install-app]").forEach((button) => {
      button.removeAttribute("hidden");
    });
  });

  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-install-app]");
    if (!button || !deferredPrompt) {
      return;
    }
    deferredPrompt.prompt();
    deferredPrompt.userChoice.finally(() => {
      deferredPrompt = null;
    });
  });

  document.addEventListener("timefix:update-ready", () => {
    const banner = document.querySelector("[data-update-banner]");
    if (banner) {
      banner.removeAttribute("hidden");
    }
  });

  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-update-reload]");
    if (!button) {
      return;
    }
    if (swRegistration && swRegistration.waiting) {
      navigator.serviceWorker.addEventListener(
        "controllerchange",
        () => window.location.reload(),
        { once: true }
      );
      swRegistration.waiting.postMessage("SKIP_WAITING");
      return;
    }
    window.location.reload();
  });

  // Fall back to a full page when an htmx request fails so the server-rendered
  // error page (or the offline page) is shown instead of a silent no-op.
  document.addEventListener("htmx:responseError", (event) => {
    const status = event.detail && event.detail.xhr ? event.detail.xhr.status : 0;
    if (status >= 400) {
      window.location.reload();
    }
  });

  document.addEventListener("htmx:sendError", () => {
    if (!navigator.onLine) {
      window.location.assign("/offline/");
    }
  });
})();
