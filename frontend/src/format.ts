const dateFmt = new Intl.DateTimeFormat("ko-KR", {
  dateStyle: "long",
  timeStyle: "short",
  timeZone: "Asia/Seoul",
});
const priceFmt = new Intl.NumberFormat("ko-KR");

export const formatDate = (iso: string) => dateFmt.format(new Date(iso));
export const formatPrice = (won: number) => `${priceFmt.format(won)}원`;
export const seatLabel = (zone: string, row: number, no: number) => `${zone}구역 ${row}열 ${no}번`;
