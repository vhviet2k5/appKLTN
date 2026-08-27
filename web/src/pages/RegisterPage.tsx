import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Plane } from "lucide-react";
import { Button, Input } from "../components/ui";
import { supabase } from "../lib/supabase";

export function RegisterPage() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password.length < 6) {
      setError("Password must be at least 6 characters.");
      return;
    }
    if (password !== confirm) {
      setError("Passwords do not match.");
      return;
    }
    setLoading(true);
    const { error: authError, data } = await supabase.auth.signUp({ email, password });
    setLoading(false);
    if (authError) {
      setError(authError.message);
      return;
    }
    // Email confirmation disabled -> session exists immediately.
    if (data.session) {
      navigate("/", { replace: true });
    } else {
      setError("Check your email to confirm your account, then sign in.");
    }
  };

  return (
    <div className="flex h-full flex-col justify-center px-6">
      <div className="mx-auto w-full max-w-sm">
        <div className="mb-8 text-center">
          <span className="mx-auto mb-3 flex size-14 items-center justify-center rounded-2xl bg-primary text-white">
            <Plane className="size-7" />
          </span>
          <h1 className="text-xl font-bold text-primary-dark">Create your account</h1>
          <p className="mt-1 text-sm text-gray-500">Free forever - your plans, your data</p>
        </div>
        <form onSubmit={submit} className="space-y-4">
          <Input
            label="Email"
            type="email"
            name="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@example.com"
          />
          <Input
            label="Password"
            type="password"
            name="new-password"
            autoComplete="new-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="At least 6 characters"
          />
          <Input
            label="Confirm password"
            type="password"
            name="confirm-password"
            autoComplete="new-password"
            required
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            placeholder="Repeat password"
          />
          {error && <p className="text-xs text-red-600">{error}</p>}
          <Button type="submit" fullWidth size="lg" loading={loading}>
            Create account
          </Button>
        </form>
        <p className="mt-6 text-center text-sm text-gray-500">
          Already registered?{" "}
          <Link to="/login" className="font-medium text-primary hover:underline">
            Sign in
          </Link>
        </p>
      </div>
    </div>
  );
}
