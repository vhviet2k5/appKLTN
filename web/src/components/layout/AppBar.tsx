import { LogOut, MessageCircle, Plane } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { Tooltip } from "../ui";
import { useAuth } from "../../context/AuthContext";

export function AppBar({ title }: { title?: string }) {
  const { session, signOut } = useAuth();
  const navigate = useNavigate();

  const handleSignOut = async () => {
    await signOut();
    navigate("/login");
  };

  const email = session?.user.email ?? "";

  return (
    <header className="flex items-center justify-between border-b border-blue-100 bg-white px-4 py-3">
      <div className="flex items-center gap-2">
        <span className="flex size-8 items-center justify-center rounded-xl bg-primary text-white">
          <Plane className="size-4" />
        </span>
        <h1 className="text-base font-bold text-primary-dark">{title ?? "VietTravel"}</h1>
      </div>
      <div className="flex items-center gap-1">
        <Tooltip label="Trò chuyện với trợ lý">
          <button
            onClick={() => navigate("/chat")}
            aria-label="Trò chuyện với trợ lý"
            className="rounded-full p-2 text-gray-400 hover:bg-blue-50 hover:text-primary"
          >
            <MessageCircle className="size-5" />
          </button>
        </Tooltip>
        {email && (
          <Tooltip label={email}>
            <button
              onClick={handleSignOut}
              aria-label={`Sign out ${email}`}
              className="rounded-full p-2 text-gray-400 hover:bg-blue-50 hover:text-primary"
            >
              <LogOut className="size-5" />
            </button>
          </Tooltip>
        )}
      </div>
    </header>
  );
}

