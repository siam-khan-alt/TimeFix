/* Apply the saved theme before first paint to avoid a colour flash. */
"use strict";

(function () {
  const key = "timefix-theme";
  let stored = null;
  try {
    stored = localStorage.getItem(key);
  } catch (error) {
    stored = null;
  }
  const server = document.documentElement.dataset.theme;
  let theme = stored;
  if (theme !== "light" && theme !== "dark") {
    if (server === "light" || server === "dark") {
      theme = server;
    } else {
      theme = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }
  }
  document.documentElement.dataset.theme = theme;
})();
