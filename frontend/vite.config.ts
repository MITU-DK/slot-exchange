import tailwindcss from "@tailwindcss/vite"
import { defineConfig } from "vite"

export default defineConfig({
  plugins: [tailwindcss()],
  build: { cssTarget: "safari14" },
  server: {
    fs: { allow: [".", "../examples"] },
    proxy: {
      "/preview": "http://127.0.0.1:8000",
      "/api/": { ws: true, target: "http://127.0.0.1:8000", rewrite: path => path.slice(4) },
    },
  },
})
