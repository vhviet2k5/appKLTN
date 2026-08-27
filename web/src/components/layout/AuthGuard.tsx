import { Navigate, Outlet, useLocation } from "react-router-dom";
import { Spinner } from "../ui";
import { useAuth } from "../../context/AuthContext";

export function AuthGuard() {
  const { session, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner label="Checking session..." />
      </div>
    );
  }
  if (!session) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return <Outlet />;
}
