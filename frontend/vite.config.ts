import { svelte } from "@sveltejs/vite-plugin-svelte";
import { resolve } from "node:path";
import { defineConfig } from "vite";

// The build is part of the Python package: pyx2cscope/app/static (served by pyx2cscope/app/server.py).
// `npm run dev` serves the frontend with hot reload and forwards the API to a backend on port 5000
// (start it with: pyx2cscope --app -w).
const backend = process.env.PYX2CSCOPE_BACKEND ?? "http://localhost:5000";

export default defineConfig({
  plugins: [svelte()],
  base: "/",
  build: {
    outDir: resolve(import.meta.dirname, "../pyx2cscope/app/static"),
    emptyOutDir: true,
    chunkSizeWarningLimit: 1000,
    rollupOptions: {
      input: {
        index: resolve(import.meta.dirname, "index.html"),
        dashboard: resolve(import.meta.dirname, "dashboard.html"),
      },
    },
  },
  server: {
    proxy: {
      "/api": backend,
      "/docs": backend,
      "/openapi.json": backend,
      "/ws": { target: backend.replace(/^http/, "ws"), ws: true },
    },
  },
  test: {
    environment: "node",
  },
});
