import { useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthGuard } from "./components/layout/AuthGuard";
import { SyncIndicator } from "./components/layout/SyncIndicator";
import { AuthProvider } from "./context/AuthContext";
import { ChatPage } from "./pages/ChatPage";
import { CreatePlanPage } from "./pages/CreatePlanPage";
import { HomePage } from "./pages/HomePage";
import { RegisterPage } from "./pages/RegisterPage";
import { LoginPage } from "./pages/LoginPage";
import { PlannerPage } from "./pages/PlannerPage";
import { TripDetailPage } from "./pages/TripDetailPage";
import { TripsPage } from "./pages/TripsPage";
import { initOutbox } from "./lib/offline";

export default function App() {
  useEffect(() => {
    initOutbox();
  }, []);

  return (
    <AuthProvider>
      <div className="relative mx-auto h-full max-w-md bg-white shadow-xl sm:max-w-lg md:max-w-2xl">
        <SyncIndicator />
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/register" element={<RegisterPage />} />
            <Route element={<AuthGuard />}>
              <Route path="/" element={<HomePage />} />
              <Route path="/trips" element={<TripsPage />} />
              <Route path="/trips/:tripId" element={<TripDetailPage />} />
              <Route path="/create" element={<CreatePlanPage />} />
              <Route path="/planner/:tripId?" element={<PlannerPage />} />
              <Route path="/chat/:tripId?" element={<ChatPage />} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </div>
    </AuthProvider>
  );
}
