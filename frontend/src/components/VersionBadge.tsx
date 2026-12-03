import { useQuery } from "@tanstack/react-query";
import { useLocation } from "react-router";
import { api } from "../api";
import { getUserId } from "../user";

const FRONTEND_VERSION = import.meta.env.VITE_FRONTEND_VERSION ?? "dev";

// 앱 버전과 응답한 node를 작게 표시 → 화면을 옮길 때마다 다시 물어 LB 분산을 화면에서도 확인 (앱 지시서 4절)
export default function VersionBadge() {
  const location = useLocation();
  const { data, isError } = useQuery({
    queryKey: ["version", location.pathname],
    queryFn: api.version,
    staleTime: 0,
  });
  return (
    <footer className="version">
      <span>front {FRONTEND_VERSION}</span>
      <span>{isError ? "app 응답 없음" : data ? `app ${data.version} · node ${data.node}` : "app …"}</span>
      {data?.flags && (
        <span>
          lock {data.flags.lock_mode} · cache {data.flags.cache_enabled ? "on" : "off"}
        </span>
      )}
      <span title={getUserId()}>user {getUserId().slice(0, 8)}</span>
    </footer>
  );
}
