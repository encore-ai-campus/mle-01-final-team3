/** 주소의 ?version=1 (이전 버전 보고서). 1 이상 정수가 아니면 null */
export function readVersion(search: string): number | null {
  const value = Number(new URLSearchParams(search).get("version"));
  return Number.isInteger(value) && value > 0 ? value : null;
}

/** version만 뺀 나머지 주소 조건 ("?demo=true" 또는 "") */
export function withoutVersion(search: string): string {
  const params = new URLSearchParams(search);
  params.delete("version");
  const query = params.toString();
  return query ? `?${query}` : "";
}
