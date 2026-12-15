/* Shared script for every page. */
(function () {
  // Footer year updates itself
  document.querySelectorAll(".js-year").forEach(function (el) { el.textContent = new Date().getFullYear(); });

  // Programs menu, only on pages that don't already have their own script for it
  if (typeof window.togglePrograms === "function") return;
  window.togglePrograms = function (btn) {
    btn.classList.toggle("open");
    var sub = document.getElementById("mobileProgramsSub");
    sub.classList.toggle("open");
    btn.setAttribute("aria-expanded", sub.classList.contains("open"));
  };
  var dd = document.querySelector(".nav-dropdown");
  if (!dd) return;
  dd.querySelector("a").addEventListener("click", function (e) { e.preventDefault(); dd.classList.toggle("open"); });
  document.addEventListener("click", function (e) { if (!dd.contains(e.target)) dd.classList.remove("open"); });
})();
