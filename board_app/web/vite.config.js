import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run build` writes into board_app/static/, which board_app/server.py serves on :8502.
// `npm run dev` serves on :5173 with hot reload and proxies /api to the Python server, so the page and the API
// stay on one origin (server.py deliberately sends no CORS headers).
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../static", emptyOutDir: true },
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8502" },
  },
});
