(function () {
  "use strict";

  var KEY = "discdrive-theme";
  var media = window.matchMedia("(prefers-color-scheme: dark)");
  var themeColors = { light: "#faf8ff", dark: "#121318" };

  function stored() {
    try {
      return localStorage.getItem(KEY);
    } catch (error) {
      return null;
    }
  }

  function resolve(mode) {
    return mode === "dark" || (mode !== "light" && media.matches) ? "dark" : "light";
  }

  function apply(mode) {
    var root = document.documentElement;
    if (mode === "auto") {
      delete root.dataset.theme;
    } else {
      root.dataset.theme = mode;
    }
    var dark = resolve(mode) === "dark";
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
      meta.setAttribute("content", themeColors[dark ? "dark" : "light"]);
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
      this.set(resolve(stored() || "auto") === "dark" ? "light" : "dark");
    },
    isDark: function () {
      return resolve(stored() || "auto") === "dark";
    },
  };
})();
