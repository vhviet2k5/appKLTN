import { useEffect, useState } from "react";
import { CloudOff, RefreshCcw } from "lucide-react";
import { flushOutbox, loadOutbox } from "../../lib/offline";

/** Fixed banner: shows offline state / pending offline mutations. */
export function SyncIndicator({ onChanged }: { onChanged?: () => void }) {
  const [online, setOnline] = useState(navigator.onLine);
  const [pending, setPending] = useState(loadOutbox().length);

  useEffect(() => {
    const goOnline = () => {
      setOnline(true);
      void flushOutbox().then((left) => {
        setPending(left);
        if (left < pending) onChanged?.();
      });
    };
    const goOffline = () => setOnline(false);
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", goOffline);
    const timer = window.setInterval(() => setPending(loadOutbox().length), 2000);
    return () => {
      window.removeEventListener("online", goOnline);
      window.removeEventListener("offline", goOffline);
      window.clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const retry = async () => {
    const left = await flushOutbox();
    setPending(left);
    if (left < pending) onChanged?.();
  };

  if (online && !pending) return null;
  return (
    <div
      className={`flex items-center justify-center gap-2 px-3 py-1 text-xs font-medium ${
        online ? "bg-amber-50 text-amber-700" : "bg-blue-50 text-primary"
      }`}
    >
      {online ? (
        <>
          {pending} change(s) waiting to sync
          <button aria-label="Retry sync now" onClick={() => void retry()} className="rounded-full p-0.5 hover:bg-amber-100">
            <RefreshCcw className="size-3" />
          </button>
        </>
      ) : (
        <>
          <CloudOff className="size-3" /> Offline mode{pending ? ` - ${pending} change(s) queued` : ""}
        </>
      )}
    </div>
  );
}
