import { describe, expect, it, vi } from "vitest";
import { RestClient } from "./restClient";
import { RestAdminUsersApi } from "./adminUsersApi";

const row = { userId: "usr_1", name: "담당자", email: "user@example.com", role: "MARKETING", status: "ACTIVE", lastLoginAt: null };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("admin users API", () => {
  it("lists, creates, and updates users with backend fields", async () => {
    const fetchImpl = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(json({ items: [row], nextCursor: null }))
      .mockResolvedValueOnce(json(row, 201))
      .mockResolvedValueOnce(json({ ...row, status: "INACTIVE" }));
    const api = new RestAdminUsersApi(new RestClient({ baseUrl: "http://backend.test/api/v1", fetchImpl }));

    await expect(api.list({ q: "담당자" })).resolves.toEqual({ items: [row], nextCursor: null });
    await expect(api.create({ name: "담당자", email: "user@example.com", role: "MARKETING", temporaryPassword: "Abcd1234!" })).resolves.toEqual(row);
    await expect(api.update("usr_1", { status: "INACTIVE" })).resolves.toMatchObject({ status: "INACTIVE" });
    expect(fetchImpl.mock.calls[0]?.[0]).toBe("http://backend.test/api/v1/admin/users?q=%EB%8B%B4%EB%8B%B9%EC%9E%90");
    expect(fetchImpl.mock.calls[1]?.[1]).toMatchObject({ method: "POST", body: JSON.stringify({ name: "담당자", email: "user@example.com", role: "MARKETING", temporaryPassword: "Abcd1234!" }) });
    expect(fetchImpl.mock.calls[2]?.[1]).toMatchObject({ method: "PATCH", body: JSON.stringify({ status: "INACTIVE" }) });
  });

  it("rejects malformed user rows", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(json({ items: [{ ...row, role: "UNKNOWN" }], nextCursor: null }));
    const api = new RestAdminUsersApi(new RestClient({ baseUrl: "http://backend.test/api/v1", fetchImpl }));
    await expect(api.list()).rejects.toMatchObject({ kind: "invalid-payload" });
  });

  it("loads a user via activity and supports handover and deletion", async () => {
    const fetchImpl = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(json({ user: row, items: [], nextCursor: null }))
      .mockResolvedValueOnce(json({ handedOverReviews: 1, releasedSubmissions: 0 }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    const api = new RestAdminUsersApi(new RestClient({ baseUrl: "http://backend.test/api/v1", fetchImpl }));
    await expect(api.activity("usr_1")).resolves.toEqual({ user: row, items: [], nextCursor: null });
    await expect(api.handover("usr_1", "usr_2", "handover-key")).resolves.toEqual({ handedOverReviews: 1, releasedSubmissions: 0 });
    await expect(api.delete("usr_1")).resolves.toBeUndefined();
    expect(fetchImpl.mock.calls[0]?.[0]).toBe("http://backend.test/api/v1/admin/users/usr_1/activity");
    expect(fetchImpl.mock.calls[1]?.[1]).toMatchObject({ method: "POST", body: JSON.stringify({ toUserId: "usr_2" }), headers: expect.objectContaining({ "Idempotency-Key": "handover-key" }) });
    expect(fetchImpl.mock.calls[2]?.[1]).toMatchObject({ method: "DELETE" });
  });

  it("passes activity filters and the pagination cursor to the backend", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(json({ user: row, items: [], nextCursor: null }));
    const api = new RestAdminUsersApi(new RestClient({ baseUrl: "http://backend.test/api/v1", fetchImpl }));
    await api.activity("usr_1", { operation: "LOGIN,LOGOUT", from: "2026-11-07T00:00:00Z", cursor: "next", limit: 20 });
    expect(fetchImpl.mock.calls[0]?.[0]).toBe("http://backend.test/api/v1/admin/users/usr_1/activity?operation=LOGIN%2CLOGOUT&from=2026-11-07T00%3A00%3A00Z&cursor=next&limit=20");
  });
});
