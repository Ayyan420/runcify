import { Suspense, lazy, useEffect } from "react";
import { LabelLinker } from "./components/LabelLinker";
import { BrowserRouter, Route, Routes, useLocation } from "react-router-dom";
import { BrandingProvider, PageSeo } from "./context/BrandingContext";
import { ThemeProvider } from "./context/ThemeContext";
import { ToastProvider } from "./context/ToastContext";
import { Layout } from "./components/Layout";
import { CommandPalette } from "./components/CommandPalette";
import { MotionEffects } from "./components/Motion";
import { AddressSplit, VisitorStatistics } from "./components/PublicSite";
import { RequireAuth } from "./components/RequireAuth";
const SignupPage = lazy(() => import("./pages/SignupPage").then((m) => ({ default: m.SignupPage })));
const InvitePage = lazy(() => import("./pages/InvitePage").then((m) => ({ default: m.InvitePage })));
const LoginPage = lazy(() => import("./pages/LoginPage").then((m) => ({ default: m.LoginPage })));
const ResetPasswordPage = lazy(() => import("./pages/ResetPasswordPage").then((m) => ({ default: m.ResetPasswordPage })));
const ImpersonatePage = lazy(() => import("./pages/ImpersonatePage").then((m) => ({ default: m.ImpersonatePage })));
const HomePage = lazy(() => import("./pages/HomePage").then((m) => ({ default: m.HomePage })));
const DashboardPage = lazy(() => import("./pages/DashboardPage").then((m) => ({ default: m.DashboardPage })));
const CreateProjectPage = lazy(() => import("./pages/CreateProjectPage").then((m) => ({ default: m.CreateProjectPage })));
const ProjectDetailPage = lazy(() => import("./pages/ProjectDetailPage").then((m) => ({ default: m.ProjectDetailPage })));
const SettingsPage = lazy(() => import("./pages/SettingsPage").then((m) => ({ default: m.SettingsPage })));
const GithubLoginCallbackPage = lazy(() => import("./pages/GithubLoginCallbackPage").then((m) => ({ default: m.GithubLoginCallbackPage })));
const OperatorPage = lazy(() => import("./pages/OperatorPage").then((m) => ({ default: m.OperatorPage })));
const BillingPage = lazy(() => import("./pages/BillingPage").then((m) => ({ default: m.BillingPage })));
const InvoicesPage = lazy(() => import("./pages/InvoicesPage").then((m) => ({ default: m.InvoicesPage })));
const InboxPage = lazy(() => import("./pages/InboxPage").then((m) => ({ default: m.InboxPage })));
const SupportPage = lazy(() => import("./pages/SupportPage").then((m) => ({ default: m.SupportPage })));
const HelpPage = lazy(() => import("./pages/HelpPage").then((m) => ({ default: m.HelpPage })));
const LegalPage = lazy(() => import("./pages/LegalPage").then((m) => ({ default: m.LegalPage })));

function ScrollToTop() {
  const { pathname } = useLocation();

  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);

  return null;
}

export default function App() {
  return (
    <ThemeProvider>
      <BrandingProvider>
        <ToastProvider>
          <BrowserRouter>
            <PageSeo />
            <AddressSplit />
            <VisitorStatistics />
            <LabelLinker />
            <ScrollToTop />
            <MotionEffects />
            <CommandPalette />
            <Layout>
              <Suspense fallback={<div className="page muted" style={{ padding: 40 }}>Loading…</div>}>
              <Routes>
                <Route path="/signup" element={<SignupPage />} />
                <Route path="/login" element={<LoginPage />} />
                <Route path="/invite" element={<InvitePage />} />
                <Route path="/auth/github/callback" element={<GithubLoginCallbackPage />} />
                <Route path="/reset-password" element={<ResetPasswordPage />} />
                <Route path="/impersonate/:code" element={<ImpersonatePage />} />
                <Route path="/" element={<HomePage />} />
                <Route path="/help" element={<HelpPage />} />
                <Route path="/terms" element={<LegalPage kind="terms" />} />
                <Route path="/privacy" element={<LegalPage kind="privacy" />} />
                <Route
                  path="/dashboard"
                  element={
                    <RequireAuth>
                      <DashboardPage />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/projects"
                  element={
                    <RequireAuth>
                      <DashboardPage />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/projects/new"
                  element={
                    <RequireAuth>
                      <CreateProjectPage />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/projects/:id"
                  element={
                    <RequireAuth>
                      <ProjectDetailPage />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/operator"
                  element={
                    <RequireAuth>
                      <OperatorPage />
                    </RequireAuth>
                  }
                />
                <Route path="/billing" element={<RequireAuth><BillingPage /></RequireAuth>} />
                <Route path="/invoices" element={<RequireAuth><InvoicesPage /></RequireAuth>} />
                <Route
                  path="/inbox"
                  element={
                    <RequireAuth>
                      <InboxPage />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/support"
                  element={
                    <RequireAuth>
                      <SupportPage />
                    </RequireAuth>
                  }
                />
                <Route
                  path="/settings"
                  element={
                    <RequireAuth>
                      <SettingsPage />
                    </RequireAuth>
                  }
                />
              </Routes>
              </Suspense>
            </Layout>
          </BrowserRouter>
        </ToastProvider>
      </BrandingProvider>
    </ThemeProvider>
  );
}
