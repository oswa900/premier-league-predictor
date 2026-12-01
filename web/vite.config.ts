import { defineConfig } from "vite";

// La política de seguridad solo permite archivos propios: nada se incrusta en el HTML ni en el CSS.
export default defineConfig({
  build: { target: "es2022", assetsInlineLimit: 0, modulePreload: { polyfill: false }, sourcemap: false },
});
