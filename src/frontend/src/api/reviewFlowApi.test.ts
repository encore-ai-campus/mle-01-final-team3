import { describe, expect, it, vi } from "vitest";
import { RestClient } from "./restClient";
import { RestReviewFlowApi } from "./reviewFlowApi";

const accepted = { reviewId: "revw_001", runId: "run_001", stage: "AI_SCREENING", runStatus: "QUEUED" };

describe("backend review flow contract", () => {
  it("downloads an attached file through the session-authenticated API", async () => {
    const bytes = new Uint8Array([1, 2, 3]);
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(new Response(bytes, { headers: { "Content-Type": "application/pdf" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    const file = await api.downloadAttachment("att_001");

    expect(file).toMatchObject({ size: bytes.length, type: "application/pdf" });
    expect(fetchImpl).toHaveBeenCalledWith("http://localhost:8000/api/v1/attachments/att_001", expect.objectContaining({ credentials: "include" }));
  });

  it("downloads the report PDF with the authenticated API client", async () => {
    const bytes = new Uint8Array([37, 80, 68, 70]);
    const fetchImpl = vi.fn<typeof fetch>().mockImplementation(async () => new Response(bytes, { headers: { "Content-Type": "application/pdf" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    const report = await api.downloadReport("revw_001");
    expect(report).toMatchObject({ size: bytes.length, type: "application/pdf" });
    expect(fetchImpl).toHaveBeenCalledWith("http://localhost:8000/api/v1/reviews/revw_001/report.pdf", expect.objectContaining({ credentials: "include" }));
    await api.downloadReport("revw_001", "sub_001");
    expect(fetchImpl).toHaveBeenLastCalledWith("http://localhost:8000/api/v1/legal-submissions/sub_001/report.pdf", expect.objectContaining({ credentials: "include" }));
  });

  it("uploads one attachment as multipart without overriding Content-Type", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify({ attachmentId: "att_001", filename: "광고.pdf", size: 12 }), {
        status: 201,
        headers: { "Content-Type": "application/json" },
      }),
    );
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));
    const file = new File(["pdf"], "광고.pdf", { type: "application/pdf" });

    await expect(api.uploadAttachment(file)).resolves.toEqual({ attachmentId: "att_001", filename: "광고.pdf", size: 12 });
    const [, init] = fetchImpl.mock.calls[0];
    expect(init?.method).toBe("POST");
    expect(init?.headers).toEqual({ Accept: "application/json" });
    expect(init?.body).toBeInstanceOf(FormData);
    expect((init?.body as FormData).get("file")).toBeInstanceOf(File);
    expect((init?.body as FormData).get("purpose")).toBe("AD_COPY");
  });

  it("creates a review with the exact backend body, idempotency key, and Location", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify(accepted), {
        status: 202,
        headers: { "Content-Type": "application/json", Location: "/api/v1/review-runs/run_001" },
      }),
    );
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await expect(api.createReview({
      title: "광고 문구",
      productCategory: "GENERAL_FOOD",
      text: "검토할 문구",
      channel: "DETAIL_PAGE",
      attachmentIds: ["att_001"],
    }, "idem-create")).resolves.toMatchObject({ ...accepted, location: "/api/v1/review-runs/run_001" });
    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8000/api/v1/reviews",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ title: "광고 문구", productCategory: "GENERAL_FOOD", text: "검토할 문구", channel: "DETAIL_PAGE", mainIngredients: [], attachmentIds: ["att_001"] }),
        headers: expect.objectContaining({ "Idempotency-Key": "idem-create" }),
      }),
    );
  });

  it("serializes main ingredients as a string array when provided", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify(accepted), {
        status: 202,
        headers: { "Content-Type": "application/json" },
      }),
    );
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await api.createReview({
      title: "원료 광고",
      productCategory: "HEALTH_FUNCTIONAL_FOOD",
      text: "주요 원료 문구",
      channel: "SNS",
      mainIngredients: ["홍삼", "비타민C"],
    }, "idem-ingredients");

    expect(fetchImpl).toHaveBeenCalledWith(
      "http://localhost:8000/api/v1/reviews",
      expect.objectContaining({
        body: JSON.stringify({
          title: "원료 광고",
          productCategory: "HEALTH_FUNCTIONAL_FOOD",
          text: "주요 원료 문구",
          channel: "SNS",
          mainIngredients: ["홍삼", "비타민C"],
          attachmentIds: [],
        }),
      }),
    );
  });

  it("includes the functional ingredient recognition number in review creation", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify(accepted), { status: 202, headers: { "Content-Type": "application/json" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await api.createReview({ title: "광고", productCategory: "HEALTH_FUNCTIONAL_FOOD", recognitionNo: "제2023-40호", text: "문구", channel: "SNS" });

    const body = JSON.parse(fetchImpl.mock.calls[0][1]?.body as string);
    expect(body.recognitionNo).toBe("제2023-40호");
  });

  it("sends net weight and shelf life only when they are filled in", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockImplementation(async () => new Response(JSON.stringify(accepted), { status: 202, headers: { "Content-Type": "application/json" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await api.createReview({ title: "두부", productCategory: "GENERAL_FOOD", netWeight: " 400g ", shelfLife: "제조일로부터 6개월", text: "문구", channel: "SNS" });
    const filled = JSON.parse(fetchImpl.mock.calls[0][1]?.body as string);
    expect(filled.netWeight).toBe("400g");
    expect(filled.shelfLife).toBe("제조일로부터 6개월");

    await api.createReview({ title: "두부", productCategory: "GENERAL_FOOD", netWeight: "", shelfLife: " ", text: "문구", channel: "SNS" });
    const blank = JSON.parse(fetchImpl.mock.calls[1][1]?.body as string);
    expect(blank).not.toHaveProperty("netWeight");
    expect(blank).not.toHaveProperty("shelfLife");
  });

  it("uses the run endpoints and keeps uppercase statuses and structured errors", async () => {
    const run = {
      reviewId: "revw_001",
      runId: "run_001",
      stage: "AI_SCREENING",
      runStatus: "FAILED",
      attempt: 2,
      updatedAt: "2026-11-27T10:00:01+09:00",
      startedAt: "2026-11-27T10:00:01+09:00",
      finishedAt: "2026-11-27T10:03:01+09:00",
      error: { code: "AGENT_UNAVAILABLE", message: "Agent를 사용할 수 없습니다.", retryable: true },
    };
    const fetchImpl = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(JSON.stringify(run), { status: 200, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify(accepted), { status: 202, headers: { "Content-Type": "application/json" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await expect(api.getRun("run_001")).resolves.toEqual(run);
    await expect(api.retryRun("run_001", "idem-retry")).resolves.toMatchObject(accepted);
    expect(fetchImpl).toHaveBeenNthCalledWith(2, "http://localhost:8000/api/v1/review-runs/run_001/retry", expect.objectContaining({
      method: "POST",
      headers: expect.objectContaining({ "Idempotency-Key": "idem-retry" }),
    }));
  });

  it("calls recommendation, recheck, and dismiss with the documented paths", async () => {
    const detail = {
      reviewId: "revw_001", title: "광고 문구", productCategory: "GENERAL_FOOD", channel: "DETAIL_PAGE", mainIngredients: [], text: "광고 문구",
      author: { userId: "usr_001", name: "작성자" }, createdAt: "2026-11-30T10:12:03+09:00", runStatus: "SUCCEEDED", latestRunId: "run_001",
      report: null, previousReport: null, suggestion: null, legal: null, closeType: null, closedAt: null, allowedActions: [],
    };
    const fetchImpl = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(JSON.stringify(accepted), { status: 202, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify(accepted), { status: 202, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify(detail), { status: 200, headers: { "Content-Type": "application/json" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await api.requestRecommendation("revw_001", "idem-ra");
    await api.recheckSuggestion("revw_001", "run_ra", "idem-recheck");
    await api.dismissSuggestion("revw_001", "run_ra");

    expect(fetchImpl).toHaveBeenNthCalledWith(1, "http://localhost:8000/api/v1/reviews/revw_001/ra-runs", expect.objectContaining({ method: "POST" }));
    expect(fetchImpl).toHaveBeenNthCalledWith(2, "http://localhost:8000/api/v1/reviews/revw_001/ra-runs/run_ra/recheck", expect.objectContaining({ method: "POST" }));
    expect(fetchImpl).toHaveBeenNthCalledWith(3, "http://localhost:8000/api/v1/reviews/revw_001/ra-runs/run_ra/dismiss", expect.objectContaining({ method: "POST" }));
    expect(fetchImpl.mock.calls[0][1]).toMatchObject({ headers: expect.objectContaining({ "Idempotency-Key": "idem-ra" }) });
    expect(fetchImpl.mock.calls[1][1]).toMatchObject({ headers: expect.objectContaining({ "Idempotency-Key": "idem-recheck" }) });
    expect(fetchImpl.mock.calls[2][1]).not.toMatchObject({ headers: expect.objectContaining({ "Idempotency-Key": expect.anything() }) });
  });

  it("sends skipped info in the suggestion body so the Agent does not stop for missing info", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValueOnce(new Response(JSON.stringify(accepted), { status: 202, headers: { "Content-Type": "application/json" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));
    await api.requestSuggestion("revw_001", { emphasisPoints: ["섭취 편의"], baseCopy: null, additionalProductInfo: {}, skippedInfo: ["MAIN_INGREDIENT", "INTAKE_METHOD"] }, "idem-suggest");
    expect(JSON.parse(String(fetchImpl.mock.calls[0][1]?.body))).toEqual({ emphasisPoints: ["섭취 편의"], baseCopy: null, additionalProductInfo: {}, skippedInfo: ["MAIN_INGREDIENT", "INTAKE_METHOD"] });
  });

  it("rejects a v5.3 review detail with an unsupported allowed action", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify({
        reviewId: "revw_001",
        title: "면역력 홍삼 스틱",
        productCategory: "GENERAL_FOOD",
        channel: "DETAIL_PAGE",
        mainIngredients: ["홍삼"],
        text: "광고 문구",
        author: { userId: "usr_002", name: "마케팅 담당자" },
        createdAt: "2026-11-30T10:12:03+09:00",
        runStatus: "SUCCEEDED",
        latestRunId: "run_002",
        report: null,
        previousReport: null,
        suggestion: null,
        legal: null,
        closeType: null,
        closedAt: null,
        allowedActions: ["UNKNOWN_ACTION"],
      }), { status: 200, headers: { "Content-Type": "application/json" } }),
    );
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await expect(api.getReview("revw_001")).rejects.toMatchObject({ kind: "invalid-payload" });
  });

  it("exposes the v5.3 list and legal workflow endpoints", () => {
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl: vi.fn<typeof fetch>() }));

    expect(api).toEqual(expect.objectContaining({
      listReviews: expect.any(Function),
      listLegalSubmissions: expect.any(Function),
      getLegalSubmission: expect.any(Function),
      startLegalReview: expect.any(Function),
      sendLegalOpinion: expect.any(Function),
      closeReview: expect.any(Function),
    }));
  });

  it("loads notifications with cursor metadata and backend read timestamps", async () => {
    const payload = {
      items: [{ notificationId: "ntf_001", type: "SUBMISSION_RECEIVED", message: "새 검토 요청", target: "sub_001", createdAt: "2026-12-01T10:00:00+09:00", readAt: null }],
      nextCursor: "cursor-2",
    };
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await expect(api.listNotifications()).resolves.toEqual(payload);
    expect(fetchImpl).toHaveBeenCalledWith("http://localhost:8000/api/v1/notifications?limit=100", expect.objectContaining({ credentials: "include" }));
  });

  it("requests the next notification cursor through the backend query", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ items: [], nextCursor: null }), { headers: { "Content-Type": "application/json" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));
    await api.listNotifications({ cursor: "page+2" });
    expect(fetchImpl).toHaveBeenCalledWith("http://localhost:8000/api/v1/notifications?limit=100&cursor=page%2B2", expect.objectContaining({ credentials: "include" }));
  });

  it("marks all notifications read through the backend endpoint", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ unreadCount: 0 }), { status: 200, headers: { "Content-Type": "application/json" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await expect(api.markNotificationsRead()).resolves.toBeUndefined();
    expect(fetchImpl).toHaveBeenCalledWith("http://localhost:8000/api/v1/notifications/read-all", expect.objectContaining({ method: "POST" }));
  });

  it("loads notification counts and clears the inbox menu badge", async () => {
    const first = { unreadCount: 3, menuBadges: { inbox: true, sentList: false } };
    const second = { unreadCount: 3, menuBadges: { inbox: false, sentList: false } };
    const fetchImpl = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(JSON.stringify(first), { headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify(second), { headers: { "Content-Type": "application/json" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await expect(api.getNotificationSummary()).resolves.toEqual(first);
    await expect(api.markMenuSeen("INBOX")).resolves.toEqual(second);
    expect(fetchImpl).toHaveBeenNthCalledWith(1, "http://localhost:8000/api/v1/notifications/summary", expect.objectContaining({ credentials: "include" }));
    expect(fetchImpl).toHaveBeenNthCalledWith(2, "http://localhost:8000/api/v1/notifications/menu-seen", expect.objectContaining({ method: "POST", body: JSON.stringify({ menu: "INBOX" }) }));
  });

  it("shares one in-flight notification summary request and asks again afterwards", async () => {
    const summary = { unreadCount: 1, menuBadges: { inbox: true, sentList: false } };
    const fetchImpl = vi.fn<typeof fetch>().mockImplementation(async () => new Response(JSON.stringify(summary), { headers: { "Content-Type": "application/json" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await expect(Promise.all([api.getNotificationSummary(), api.getNotificationSummary()])).resolves.toEqual([summary, summary]);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    await api.getNotificationSummary();
    expect(fetchImpl).toHaveBeenCalledTimes(2);
  });

  it("rejects malformed notification payloads", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ items: [{ notificationId: "ntf_001", type: "SUBMISSION_RECEIVED" }], nextCursor: null }), { status: 200, headers: { "Content-Type": "application/json" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await expect(api.listNotifications()).rejects.toMatchObject({ kind: "invalid-payload" });
  });

  it("closes a review with the backend close contract", async () => {
    const request = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ reviewId: "rev_001", closeType: "PUBLISHED", closedAt: "2026-11-30T10:00:00Z" }), { status: 200, headers: { "Content-Type": "application/json" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://backend.test", fetchImpl: request }));

    await expect(api.closeReview("rev_001", "PUBLISHED", "idem-close", "게시 원문")).resolves.toEqual({ reviewId: "rev_001", closeType: "PUBLISHED", closedAt: "2026-11-30T10:00:00Z" });
    expect(request).toHaveBeenCalledWith("http://backend.test/reviews/rev_001/close", expect.objectContaining({ method: "POST", body: JSON.stringify({ closeType: "PUBLISHED", publishedText: "게시 원문" }) }));
  });

  it("encodes v5.3 list filters and sends a legal opinion body", async () => {
    const list = { items: [], nextCursor: "cursor-2" };
    const opinion = { submissionId: "sub_001", legalStatus: "OPINION_SENT", reviewer: { userId: "legal_1", name: "법무 담당자" }, decidedAt: "2026-11-30T12:00:00+09:00", reason: "검토 의견", allowedActions: [] };
    const fetchImpl = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(JSON.stringify(list), { status: 200, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify(opinion), { status: 200, headers: { "Content-Type": "application/json" } }));
    const api = new RestReviewFlowApi(new RestClient({ baseUrl: "http://localhost:8000/api/v1", fetchImpl }));

    await expect(api.listReviews({ q: "홍삼", action: "RUN_RA", cursor: "cursor-1", limit: 20 })).resolves.toEqual(list);
    await expect(api.sendLegalOpinion("sub_001", "검토 의견", "idem-opinion")).resolves.toEqual(opinion);
    expect(fetchImpl.mock.calls[0]?.[0]).toBe("http://localhost:8000/api/v1/reviews?q=%ED%99%8D%EC%82%BC&action=RUN_RA&cursor=cursor-1&limit=20");
    expect(fetchImpl).toHaveBeenNthCalledWith(2, "http://localhost:8000/api/v1/legal-submissions/sub_001/opinion", expect.objectContaining({ method: "POST", body: JSON.stringify({ reason: "검토 의견" }), headers: expect.objectContaining({ "Idempotency-Key": "idem-opinion" }) }));
  });
});
