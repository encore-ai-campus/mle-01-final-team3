import { useMemo } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { createDataProvider } from "./api/providerFactory";
import { createCheckProvider } from "./api/checkProvider";
import { createFixtureWorkflowStore } from "./api/fixtureWorkflowStore";
import { AuthProvider } from "./auth/AuthContext";
import { useAuth } from "./auth/useAuth";
import { isArtifactScenarioId } from "./fixtures/artifactScenarios";
import { AppShell } from "./components/layout/AppShell";
import { Icon } from "./components/ui/Icon";
import { useReviewToast } from "./components/ui/reviewToastContext";
import { AccountPage } from "./pages/AccountPage";
import { DashboardPage } from "./pages/DashboardPage";
import { NotificationsPage } from "./pages/NotificationsPage";
import { ReviewDetailPage } from "./pages/ReviewDetailPage";
import { ReviewsPage } from "./pages/ReviewsPage";
import { CheckFormPage } from "./pages/CheckFormPage";
import { CheckResultPage } from "./pages/CheckResultPage";
import { TracePreviewPage } from "./pages/TracePreviewPage";
import { ChatPreviewPage } from "./pages/ChatPreviewPage";
import { ProgressPage } from "./pages/ProgressPage";
import { EmployeesPage } from "./pages/EmployeesPage";
import { EmployeeFormPage } from "./pages/EmployeeFormPage";
import { EmployeeDetailPage } from "./pages/EmployeeDetailPage";
import { AdminEmployeesPage, AdminEmployeeFormPage, AdminEmployeeDetailPage } from "./pages/AdminEmployeePages";
import { ReviewReportPage } from "./pages/ReviewReportPage";
import { LoginPage } from "./pages/LoginPage";
import { PrivacyPolicyPage } from "./pages/PrivacyPolicyPage";
import { LegalSubmissionsPage } from "./pages/LegalSubmissionsPage";
import { LibraryPage } from "./pages/LibraryPage";
import { LibraryBundlePage } from "./pages/LibraryBundlePage";
import type { ReviewWorkflowRole } from "./types/domain";

function AppRoutes() {
  const location = useLocation();
  const navigate = useNavigate();
  const { isAuthenticated, isLoading: authLoading, department: workDepartment, user, logout } = useAuth();
  const [searchParams] = useSearchParams();
  const { showToast } = useReviewToast();
  const scenarioValue = searchParams.get("scenario");
  const scenario = isArtifactScenarioId(scenarioValue) ? scenarioValue : "LG-1";
  const useFixtures = import.meta.env.VITE_USE_FIXTURES !== "false" || searchParams.get("demo") === "true";
  const roleGatingEnabled = import.meta.env.VITE_ROLE_GATING === "true";
  const isAdmin = useFixtures ? (!roleGatingEnabled || searchParams.get("role") === "admin") : user?.role === "admin";
  const workflowRole: ReviewWorkflowRole = useFixtures ? roleGatingEnabled && searchParams.get("team") === "marketing" ? "marketing" : "legal" : workDepartment ?? "unknown";
  const workflowStore = useMemo(() => createFixtureWorkflowStore(), [scenario]);
  const provider = useMemo(() => createDataProvider(scenario, useFixtures, workflowStore), [scenario, useFixtures, workflowStore]);
  const checkProvider = useMemo(() => createCheckProvider(scenario, useFixtures, workflowStore), [scenario, useFixtures, workflowStore]);

  if (authLoading) return <main className="session-check" role="status" aria-live="polite"><span className="session-check__brand" aria-hidden="true"><Icon name="check" size={20} /></span><span className="session-check__spinner" aria-hidden="true" /><p>로그인 상태를 확인하는 중…</p></main>;
  if (!isAuthenticated) {
    const from = `${location.pathname}${location.search}${location.hash}`;
    return <Routes><Route path="/login" element={<LoginPage />} /><Route path="/login/admin" element={<LoginPage />} /><Route path="*" element={<Navigate to="/login" replace state={{ from }} />} /></Routes>;
  }
  if (location.pathname === "/login" || location.pathname === "/login/admin") return <Navigate to="/" replace />;

  const department = isAdmin ? "관리자" : workflowRole === "legal" ? "법무팀" : workflowRole === "marketing" ? "마케팅팀" : "소속 확인 필요";
  const shellRole = useFixtures ? (isAdmin ? "admin" : "reviewer") : user?.role;
  const canUseMarketingRoutes = useFixtures || workflowRole === "marketing";
  const canUseLegalSubmissions = useFixtures ? isAdmin || workflowRole === "legal" : workflowRole === "legal";
  const accessDenied = <AccessDeniedPage apiMode={!useFixtures} />;
  return <AppShell currentPath={location.pathname} currentSearch={location.search}
    user={{ name: user?.name ?? (isAdmin ? "관리자" : "로그인 사용자"), department, role: shellRole, email: user?.email }}
    onNavigate={(path) => navigate(path)} onLogout={() => { void logout().then(() => showToast("success", "로그아웃되었습니다.")); }}
    provider={provider} workDepartment={workDepartment ?? undefined} apiMode={!useFixtures}>
    <Routes>
      <Route path="/" element={!useFixtures && isAdmin ? <Navigate to="/employees" replace /> : <DashboardPage provider={provider} />} />
      <Route path="/checks/new" element={canUseMarketingRoutes ? <CheckFormPage provider={checkProvider} /> : accessDenied} />
      <Route path="/checks/:checkId" element={canUseMarketingRoutes ? <CheckResultPage provider={checkProvider} /> : accessDenied} />
      <Route path="/progress" element={canUseMarketingRoutes ? <ProgressPage provider={checkProvider} /> : accessDenied} />
      <Route path="/progress/:checkId" element={canUseMarketingRoutes ? <ProgressPage provider={checkProvider} /> : accessDenied} />
      <Route path="/reviews" element={canUseMarketingRoutes ? <ReviewsPage provider={provider} /> : accessDenied} />
      <Route path="/reviews/:reviewId" element={canUseMarketingRoutes ? <ReviewDetailPage provider={provider} workflowRole={workflowRole} /> : accessDenied} />
      <Route path="/reviews/:reviewId/reports/:reportStage" element={canUseMarketingRoutes ? <ReviewReportPage provider={provider} /> : accessDenied} />
      <Route path="/legal-submissions" element={canUseLegalSubmissions ? <LegalSubmissionsPage provider={provider} /> : accessDenied} />
      <Route path="/legal-submissions/:submissionId" element={canUseLegalSubmissions ? <LegalSubmissionsPage provider={provider} /> : accessDenied} />
      <Route path="/library" element={canUseLegalSubmissions ? <Navigate to={`/library/laws${location.search}`} replace /> : accessDenied} />
      <Route path="/library/:tab" element={canUseLegalSubmissions && provider.library ? <LibraryPage api={provider.library} /> : accessDenied} />
      <Route path="/library/bundles/:bundleId" element={canUseLegalSubmissions && provider.library ? <LibraryBundlePage api={provider.library} /> : accessDenied} />
      <Route path="/library/rules/:bundleId" element={canUseLegalSubmissions && provider.library ? <LibraryBundlePage api={provider.library} /> : accessDenied} />
      <Route path="/employees" element={isAdmin ? provider.adminUsers ? <AdminEmployeesPage api={provider.adminUsers} /> : <EmployeesPage provider={provider} /> : accessDenied} />
      <Route path="/employees/new" element={isAdmin ? provider.adminUsers ? <AdminEmployeeFormPage api={provider.adminUsers} /> : <EmployeeFormPage provider={provider} /> : accessDenied} />
      <Route path="/employees/:employeeId" element={isAdmin ? provider.adminUsers ? <AdminEmployeeDetailPage api={provider.adminUsers} /> : <EmployeeDetailPage provider={provider} canDelete /> : accessDenied} />
      <Route path="/account" element={<AccountPage provider={provider} />} />
      <Route path="/privacy-policy" element={<PrivacyPolicyPage />} />
      <Route path="/notifications" element={<NotificationsPage provider={provider} />} />
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  </AppShell>;
}

function AccessDeniedPage({ apiMode = false }: { apiMode?: boolean }) {
  if (apiMode) return <section className="state-panel"><span className="eyebrow">403</span><h1>이 화면을 사용할 권한이 없습니다</h1><p>계정의 업무 권한을 확인해 주세요.</p></section>;
  return <section className="state-panel"><span className="eyebrow">ADMIN</span><h1>관리자 권한이 필요합니다</h1><p>직원 관리는 관리자 계정으로 확인할 수 있습니다.</p></section>;
}
function NotFoundPage() { return <section className="state-panel"><span className="eyebrow">404</span><h1>페이지를 찾을 수 없습니다</h1><p>요청한 화면이 존재하지 않습니다.</p></section>; }
function AppEntry() {
  const { pathname } = useLocation();
  if (import.meta.env.DEV && pathname === "/chat-preview") return <ChatPreviewPage />;
  return import.meta.env.DEV && pathname === "/trace-preview" ? <TracePreviewPage /> : <AuthProvider><AppRoutes /></AuthProvider>;
}
export default function App() { return <BrowserRouter><AppEntry /></BrowserRouter>; }
