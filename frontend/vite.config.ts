import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 로컬 개발: /api는 앱으로 넘긴다 (지시서 5절). 운영에서는 HAProxy가 /api/*·/healthz → 앱, 그 외 → 프론트(nginx)
const apiTarget = process.env.VITE_API_PROXY ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { "/api": { target: apiTarget, changeOrigin: false } },
    // 개발 서버 전용: Compose 네트워크 안 브라우저 검증(호스트 이름 frontend) 허용. 운영(nginx)과 무관
    allowedHosts: process.env.VITE_ALLOWED_HOSTS ? process.env.VITE_ALLOWED_HOSTS.split(",") : undefined,
    // Windows 바인드 마운트에서는 파일 변경 알림이 오지 않아 폴링으로 감시한다
    watch: process.env.VITE_POLL ? { usePolling: true, interval: 500 } : undefined,
  },
  build: { sourcemap: false },
});
