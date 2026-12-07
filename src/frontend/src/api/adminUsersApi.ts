import { createApiError } from "./errors";
import type { RestClient } from "./restClient";

export type AdminRole = "ADMIN" | "MARKETING" | "LEGAL";
export type AdminStatus = "ACTIVE" | "INACTIVE";
export interface AdminUser {
  userId: string;
  name: string;
  email: string;
  role: AdminRole;
  status: AdminStatus;
  lastLoginAt: string | null;
}
export interface AdminUserList { items: AdminUser[]; nextCursor: string | null }
export interface CreateAdminUser { name: string; email: string; role: AdminRole; temporaryPassword: string }
export interface UpdateAdminUser { role?: AdminRole; status?: AdminStatus }
export interface AdminUserQuery { q?: string; role?: AdminRole; status?: AdminStatus; cursor?: string; limit?: number }
export interface AdminActivity { activityId: string; operation: string; targetLabel: string | null; occurredAt: string }
export interface AdminActivityList { user: AdminUser; items: AdminActivity[]; nextCursor: string | null }
export interface AdminActivityQuery { operation?: string; from?: string; to?: string; cursor?: string; limit?: number }

export interface AdminUsersApi {
  list(query?: AdminUserQuery): Promise<AdminUserList>;
  create(input: CreateAdminUser): Promise<AdminUser>;
  update(userId: string, input: UpdateAdminUser): Promise<AdminUser>;
  activity(userId: string, query?: AdminActivityQuery): Promise<AdminActivityList>;
  handover(userId: string, toUserId?: string, idempotencyKey?: string): Promise<{ handedOverReviews: number; releasedSubmissions: number }>;
  delete(userId: string): Promise<void>;
}

export class RestAdminUsersApi implements AdminUsersApi {
  constructor(private readonly client: RestClient) {}

  async list(query: AdminUserQuery = {}): Promise<AdminUserList> {
    const params = new URLSearchParams();
    if (query.q) params.set("q", query.q);
    if (query.role) params.set("role", query.role);
    if (query.status) params.set("status", query.status);
    if (query.cursor) params.set("cursor", query.cursor);
    if (query.limit) params.set("limit", String(query.limit));
    const suffix = params.size ? `?${params}` : "";
    const payload = (await this.client.request<unknown>(`admin/users${suffix}`)).data;
    const record = asRecord(payload);
    if (!Array.isArray(record.items) || !(record.nextCursor === null || typeof record.nextCursor === "string")) throw invalid(payload);
    return { items: record.items.map(parseAdminUser), nextCursor: record.nextCursor };
  }

  async create(input: CreateAdminUser): Promise<AdminUser> {
    return parseAdminUser((await this.client.request<unknown>("admin/users", { method: "POST", body: { ...input } })).data);
  }

  async update(userId: string, input: UpdateAdminUser): Promise<AdminUser> {
    return parseAdminUser((await this.client.request<unknown>(`admin/users/${encodeURIComponent(userId)}`, { method: "PATCH", body: { ...input } })).data);
  }

  async activity(userId: string, query: AdminActivityQuery = {}): Promise<AdminActivityList> {
    const params = new URLSearchParams();
    if (query.operation) params.set("operation", query.operation);
    if (query.from) params.set("from", query.from);
    if (query.to) params.set("to", query.to);
    if (query.cursor) params.set("cursor", query.cursor);
    if (query.limit) params.set("limit", String(query.limit));
    const payload = (await this.client.request<unknown>(`admin/users/${encodeURIComponent(userId)}/activity${params.size ? `?${params}` : ""}`)).data;
    const record = asRecord(payload);
    if (!Array.isArray(record.items) || !(record.nextCursor === null || typeof record.nextCursor === "string")) throw invalid(payload);
    const items = record.items.map((item) => {
      const entry = asRecord(item);
      if (typeof entry.activityId !== "string" || typeof entry.operation !== "string" ||
        !(entry.targetLabel === null || typeof entry.targetLabel === "string") || typeof entry.occurredAt !== "string") throw invalid(item);
      return { activityId: entry.activityId, operation: entry.operation, targetLabel: entry.targetLabel, occurredAt: entry.occurredAt };
    });
    return { user: parseAdminUser(record.user), items, nextCursor: record.nextCursor };
  }

  async handover(userId: string, toUserId?: string, idempotencyKey: string = crypto.randomUUID()): Promise<{ handedOverReviews: number; releasedSubmissions: number }> {
    const payload = (await this.client.request<unknown>(`admin/users/${encodeURIComponent(userId)}/handover`, {
      method: "POST", body: { toUserId: toUserId || null }, headers: { "Idempotency-Key": idempotencyKey },
    })).data;
    const record = asRecord(payload);
    if (typeof record.handedOverReviews !== "number" || typeof record.releasedSubmissions !== "number") throw invalid(payload);
    return { handedOverReviews: record.handedOverReviews, releasedSubmissions: record.releasedSubmissions };
  }

  async delete(userId: string): Promise<void> {
    await this.client.request<unknown>(`admin/users/${encodeURIComponent(userId)}`, { method: "DELETE" });
  }
}

function parseAdminUser(value: unknown): AdminUser {
  const row = asRecord(value);
  if (typeof row.userId !== "string" || typeof row.name !== "string" || typeof row.email !== "string" ||
      (row.role !== "ADMIN" && row.role !== "MARKETING" && row.role !== "LEGAL") ||
      (row.status !== "ACTIVE" && row.status !== "INACTIVE") ||
      !(row.lastLoginAt === null || typeof row.lastLoginAt === "string")) throw invalid(value);
  return { userId: row.userId, name: row.name, email: row.email, role: row.role, status: row.status, lastLoginAt: row.lastLoginAt };
}

function asRecord(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw invalid(value);
  return value as Record<string, unknown>;
}
function invalid(value: unknown) { return createApiError("invalid-payload", "관리자 사용자 응답 형식이 올바르지 않습니다.", value); }
