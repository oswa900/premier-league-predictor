// Se ejecuta antes de mostrar la página, para que no aparezca primero el tema incorrecto.
(function () {
  var theme = null;
  try { theme = localStorage.getItem("theme"); } catch (e) { /* El navegador no permite guardar preferencias. */ }
  if (theme !== "light" && theme !== "dark") {
    theme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  document.documentElement.dataset.theme = theme;
})();
