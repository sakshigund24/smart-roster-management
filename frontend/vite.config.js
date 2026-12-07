import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development `/api` is proxied to the FastAPI server, so no CORS or env setup is needed.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": process.env.VITE_PROXY_TARGET || "http://localhost:8000" } },
});
