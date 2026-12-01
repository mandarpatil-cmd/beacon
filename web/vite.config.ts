import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// `npm run dev` proxies the API like nginx does in compose, so the dashboard always talks
// to its own origin.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/v1": "http://localhost:8000", "/beacon.js": "http://localhost:8000" },
  },
});
