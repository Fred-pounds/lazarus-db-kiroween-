import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

const target = "http://localhost:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "../backend/static",
    emptyOutDir: true,
    chunkSizeWarningLimit: 5000,
  },
  server: {
    proxy: {
      "/health": target,
      "/config": target,
      "/jobs": target,
      "/samples": target,
    },
  },
});
