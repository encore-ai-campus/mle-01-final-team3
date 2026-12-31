/**
 * [알림 비우기] (12/31): 비운 알림 id를 이 브라우저에 사용자별로 저장해 목록에서 숨긴다.
 * 서버에는 알림 삭제 API가 없어서 화면에서만 숨긴다. 다른 브라우저·기기에서는 다시 보인다.
 */
const PREFIX = "cosafy.clearedNotifications.";
const MAX_IDS = 500; // 오래된 id부터 버린다 (저장 공간이 끝없이 늘지 않게)

export function loadClearedNotifications(userKey: string | undefined): Set<string> {
  if (!userKey) return new Set();
  try {
    const parsed: unknown = JSON.parse(window.localStorage.getItem(PREFIX + userKey) ?? "[]");
    return new Set(Array.isArray(parsed) ? parsed.filter((id): id is string => typeof id === "string") : []);
  } catch {
    return new Set();
  }
}

export function saveClearedNotifications(userKey: string | undefined, ids: Set<string>): void {
  if (!userKey) return;
  try {
    window.localStorage.setItem(PREFIX + userKey, JSON.stringify([...ids].slice(-MAX_IDS)));
  } catch {
    // 저장이 막힌 브라우저(사생활 보호 모드 등)에서는 이번 화면에서만 숨긴다
  }
}
