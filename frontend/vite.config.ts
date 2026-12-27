import { defineConfig } from "vite";
import react from "@vitejs/plugin-react-swc";
import path from "path";
import { componentTagger } from "lovable-tagger";

const backendTarget = process.env.VITE_PROXY_TARGET ?? "http://127.0.0.1:8002";

/** API path prefixes registered on FastAPI (local dev proxy). */
const proxyPaths = [
  "/api",
  "/health",
  "/docs",
  "/redoc",
  "/openapi.json",
];

// https://vitejs.dev/config/
export default defineConfig(({ mode }) => ({
  server: {
    host: "::",
    port: 8080,
    allowedHosts: ['.ngrok-free.dev'],
    hmr: {
      overlay: true,
    },
    proxy: Object.fromEntries(
      proxyPaths.map((p) => [
        p,
        { target: backendTarget, changeOrigin: true },
      ]),
    ),
  },
  plugins: [react(), mode === "development" && componentTagger()].filter(Boolean),
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          "react-vendor": ["react", "react-dom", "react-router-dom", "@tanstack/react-query"],
          "radix-ui": [
            "@radix-ui/react-dialog",
            "@radix-ui/react-dropdown-menu",
            "@radix-ui/react-popover",
            "@radix-ui/react-select",
            "@radix-ui/react-tabs",
            "@radix-ui/react-tooltip",
          ],
          charts: ["recharts"],
          lottie: ["lottie-web"],
          icons: ["lucide-react"],
        },
      },
    },
  },
}));
