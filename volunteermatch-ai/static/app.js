// Small progressive enhancements; the site works fully without JS.
document.querySelectorAll(".flash").forEach(function (el) {
  setTimeout(function () { el.style.opacity = "0.85"; }, 4000);
});
