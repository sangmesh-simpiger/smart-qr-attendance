document.querySelectorAll(".bar-fill[data-width]").forEach(function (el) {
  el.style.width = Math.max(0, Math.min(100, Number(el.dataset.width))) + "%";
});
