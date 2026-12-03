// 사용자 식별: 로그인 없이 처음 접속 때 UUID를 만들어 localStorage에 둔다 (앱 지시서 3-3·4절)
const KEY = "ticketing.userId";

// crypto.randomUUID는 보안 컨텍스트(HTTPS·localhost)에서만 있다. VPN으로 LB IP에 http로 접속하면 없으므로
// 어디서나 되는 getRandomValues로 UUID v4를 만든다.
function uuidv4(): string {
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

let cached: string | null = null;

export function getUserId(): string {
  if (cached) return cached;
  let id = localStorage.getItem(KEY);
  if (!id || !/^[0-9a-f-]{36}$/.test(id)) {
    id = uuidv4();
    localStorage.setItem(KEY, id);
  }
  cached = id;
  return id;
}
