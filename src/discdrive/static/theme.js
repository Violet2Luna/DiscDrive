(function () {
  "use strict";

  var KEY = "discdrive-theme";
  var media = window.matchMedia("(prefers-color-scheme: dark)");

  function stored() {
    try {
      return localStorage.getItem(KEY);
    } catch (error) {
      return null;
    }
  }

  function apply(mode) {
    var dark = mode === "dark" || (mode !== "light" && media.matches);
    document.body.classList.toggle("dark", dark);
    document.body.classList.toggle("light", !dark);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
      meta.setAttribute("content", dark ? "#131314" : "#f8fafd");
    }
  }

  function onChange() {
    if (!stored()) {
      apply("auto");
    }
  }

  if (media.addEventListener) {
    media.addEventListener("change", onChange);
  } else if (media.addListener) {
    media.addListener(onChange);
  }

  apply(stored() || "auto");

  window.DiscDriveTheme = {
    get: function () {
      return stored() || "auto";
    },
    set: function (mode) {
      try {
        if (mode === "auto") {
          localStorage.removeItem(KEY);
        } else {
          localStorage.setItem(KEY, mode);
        }
      } catch (error) {
        /* storage may be unavailable in private mode */
      }
      apply(mode);
    },
    toggle: function () {
      this.set(document.body.classList.contains("dark") ? "light" : "dark");
    },
    isDark: function () {
      return document.body.classList.contains("dark");
    },
  };
})();
