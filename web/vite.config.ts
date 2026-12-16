import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";

// 開發時（npm run dev）：/api 轉給 Python 伺服器（python app/dashboard.py，預設 8765）
// Python 端會檢查 Host 和 Origin（擋 CSRF／DNS rebinding），所以轉送時改成它認得的值
const API = process.env.GUARDIAN_API || "http://127.0.0.1:8765";

// 開發時讓 /app 也能打開儀表板（正式版由 Python 伺服器處理）
const appRoute: Plugin = {
  name: "guardian-app-route",
  configureServer(server) {
    server.middlewares.use((req, _res, next) => {
      if (req.url === "/app" || req.url === "/app/" || req.url?.startsWith("/app?")) req.url = "/app.html" + (req.url.split("?")[1] ? "?" + req.url.split("?")[1] : "");
      next();
    });
  },
};

export default defineConfig({
  plugins: [react(), appRoute],
  build: {
    // 打包結果放進 app/web/ 並一起 commit：展場電腦只要 Python，不需要 Node
    outDir: resolve(__dirname, "../app/web"),
    emptyOutDir: true,
    assetsDir: "assets",
    rollupOptions: { input: { index: resolve(__dirname, "index.html"), app: resolve(__dirname, "app.html") } },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: API,
        changeOrigin: true,
        configure: (proxy) => proxy.on("proxyReq", (req) => { if (req.getHeader("origin")) req.setHeader("origin", API); }),
      },
    },
  },
});
