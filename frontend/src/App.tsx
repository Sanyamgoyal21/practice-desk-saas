import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import type { ReactNode } from "react";
import { Layout } from "./components/Layout";
import { Spinner } from "./components/ui";
import { useAuth } from "./lib/auth";
import { ProfilePage, SettingsPage, TeamPage } from "./pages/AccountPages";
import { DashboardPage } from "./pages/DashboardPage";
import { ActivityPage, AppearancePage, AssistantPage, DocumentsPage, HelpPage, JobsPage, ReportsPage } from "./pages/HubPages";
import { LoginPage, OnboardingPage, RegisterPage } from "./pages/AuthPages";
import { LandingPage } from "./pages/LandingPage";
import { ChatPage, CitationPage } from "./pages/ChatPages";
import { ExtractionPage, LibraryPage, ProcessingPage, UploadPage, ViewerPage } from "./pages/DocumentPages";
import { ClientMembersPage, ClientOverviewPage, ClientsPage } from "./pages/WorkspacePages";

function RequireAuth({ children }: { children: ReactNode }) {
  const { ready, user, firm } = useAuth();
  const loc = useLocation();
  if (!ready) return <Spinner label="Restoring session" />;
  // Logged-out visitors at the root see the public landing page; deep links go to sign-in.
  if (!user) return loc.pathname === "/" ? <Navigate to="/welcome" replace /> : <Navigate to="/login" state={{ from: loc }} replace />;
  if (!firm && loc.pathname !== "/onboarding") return <Navigate to="/onboarding" replace />;
  return <>{children}</>;
}

export default function App() {
  const { ready, user } = useAuth();
  return (
    <Routes>
      <Route path="/login" element={ready && user ? <Navigate to="/" replace /> : <LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/welcome" element={<LandingPage />} />
      <Route path="/onboarding" element={<RequireAuth><OnboardingPage /></RequireAuth>} />
      <Route element={<RequireAuth><Layout /></RequireAuth>}>
        <Route index element={<DashboardPage />} />
        <Route path="clients" element={<ClientsPage />} />
        <Route path="clients/:id" element={<ClientOverviewPage />} />
        <Route path="clients/:id/members" element={<ClientMembersPage />} />
        <Route path="clients/:id/upload" element={<UploadPage />} />
        <Route path="clients/:id/processing" element={<ProcessingPage />} />
        <Route path="clients/:id/documents" element={<LibraryPage />} />
        <Route path="clients/:id/chat" element={<ChatPage />} />
        <Route path="documents/:docId" element={<ViewerPage />} />
        <Route path="documents/:docId/extraction" element={<ExtractionPage />} />
        <Route path="citations/:citationId" element={<CitationPage />} />
        <Route path="documents" element={<DocumentsPage />} />
        <Route path="assistant" element={<AssistantPage />} />
        <Route path="jobs" element={<JobsPage />} />
        <Route path="team" element={<TeamPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="activity" element={<ActivityPage />} />
        <Route path="help" element={<HelpPage />} />
        <Route path="appearance" element={<AppearancePage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="profile" element={<ProfilePage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
