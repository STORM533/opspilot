import { useState } from "react";
import { LockKeyhole, History } from "lucide-react";
import { read, timestamp } from "./workspace";

export interface Session {
  token: string;
  actor: string;
}
export function SignIn({ enter }: { enter: (session: Session) => void }) {
  const [value, setValue] = useState("");
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  return (
    <main className="signin">
      <form
        className="card"
        onSubmit={async (e) => {
          e.preventDefault();
          const token = value.trim();
          if (!token || pending) return;
          setPending(true);
          setMessage("");
          try {
            const { actor } = await read<{ actor: string }>("/session", token);
            enter({ token, actor });
          } catch (error) {
            setMessage(
              error instanceof Error
                ? error.message
                : "Could not reach OpsPilot.",
            );
            setValue("");
          } finally {
            setPending(false);
          }
        }}
      >
        <span className="tile">
          <LockKeyhole size={20} />
        </span>
        <h1>Sign in to OpsPilot</h1>
        <p>Use your operator token to access this workspace.</p>
        <label>
          Operator token
          <input
            type="password"
            required
            autoComplete="off"
            autoFocus
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
        </label>
        {message && (
          <div role="alert" className="error">
            {message}
          </div>
        )}
        <button className="primary" disabled={pending || !value.trim()}>
          {pending ? "Checking…" : "Sign in"}
        </button>
        <small>Reloading this page signs you out.</small>
      </form>
    </main>
  );
}
interface Event {
  id: number;
  actor: string;
  action: string;
  status: number;
  occurred_at: string;
  target: string | null;
}
export function Audit({ token }: { token: string }) {
  const [events, setEvents] = useState<Event[]>([]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function load() {
    setBusy(true);
    try {
      const entries = await read<Event[]>("/audit?limit=25", token);
      setEvents(entries);
      setMessage(entries.length ? "" : "No events recorded.");
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Unavailable");
    } finally {
      setBusy(false);
    }
  }
  return (
    <article className="card audit">
      <div className="row">
        <h2>
          <History />
          Operator activity
        </h2>
        <button disabled={busy} onClick={load}>
          {busy ? "Loading…" : events.length ? "Refresh" : "View activity"}
        </button>
      </div>
      <p>Latest 25 access and action records.</p>
      <span role="status">{message}</span>
      {events.map((event) => (
        <div className="kv" key={event.id}>
          <span>
            <b>{event.actor}</b> · {event.action}
            {event.target && <small>{event.target}</small>}
            <small>{timestamp(event.occurred_at)}</small>
          </span>
          <span>{event.status}</span>
        </div>
      ))}
    </article>
  );
}
