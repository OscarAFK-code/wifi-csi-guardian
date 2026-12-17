import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";

// 開發時（npm run dev）：/api 轉給 Python 伺服器（python app/dashboard.py，預設 8765）
// Python 端會檢查 Host 和 Origin（擋 CSRF／DNS rebinding）。轉送時只有「從這個開發伺服器自己的頁面送出」
// 的請求，才把 Origin 換成 Python 認得的值；別的網站送來的 Origin 原封不動轉過去，讓 Python 照樣擋掉
const API = process.env.GUARDIAN_API || "http://127.0.0.1:8765";
const DEV_PORT = 5173;
const DEV_ORIGINS = new Set([`http://127.0.0.1:${DEV_PORT}`, `http://localhost:${DEV_PORT}`]);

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
    host: "127.0.0.1",          // 只開在本機，區網其他電腦連不到
    port: DEV_PORT,
    strictPort: true,           // 5173 被占用就直接失敗，不要換埠（換了 DEV_ORIGINS 就對不上）
    cors: false,                // 頁面和 /api 同一個來源，不需要 CORS
    proxy: {
      "/api": {
        target: API,
        changeOrigin: true,
        configure: (proxy) => proxy.on("proxyReq", (req) => {
          const origin = req.getHeader("origin");
          if (typeof origin === "string" && DEV_ORIGINS.has(origin)) req.setHeader("origin", API);
        }),
      },
    },
  },
});
