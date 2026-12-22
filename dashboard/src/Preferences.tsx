import { Audit } from "./Access";
import { Bot, Radio, Waypoints } from "lucide-react";
import { useState } from "react";
import { Settings } from "./workspace";
export function Preferences({
  config,
  token,
  save,
}: {
  config: Settings;
  token: string;
  save: (id: string) => Promise<void>;
}) {
  const [choice, setChoice] = useState(config.selected);
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");
  const target = config.target;
  return (
    <div className="prefs">
      <article className="card">
        <h2>
          <Bot />
          Investigation model
        </h2>
        <p>
          Choose the profile for new investigations. Running jobs keep their
          current model.
        </p>
        {Object.entries(config.profiles).map(([id, p]) => (
          <label
            className={"option " + (choice === id ? "checked" : "")}
            key={id}
          >
            <input
              type="radio"
              name="profile"
              checked={choice === id}
              onChange={() => {
                setChoice(id);
                setNotice("");
              }}
            />
            <span>
              <strong>
                {p.provider === "replay"
                  ? "Deterministic replay"
                  : p.model || "Missing model ID"}
              </strong>
              <small>
                {p.provider === "replay"
                  ? "Local · No API usage"
                  : p.provider + " · " + id}
              </small>
            </span>
            {config.selected === id && <span className="pill">Active</span>}
          </label>
        ))}
        <p>
          Live models can incur charges. The daily reservation limit is $
          {config.budget} USD across profiles.
        </p>
        <button
          className="primary"
          disabled={pending || choice === config.selected || !token}
          onClick={async () => {
            setPending(true);
            setNotice("");
            try {
              await save(choice);
              setNotice("Model profile saved.");
            } catch (e) {
              setNotice(e instanceof Error ? e.message : "Save failed.");
            } finally {
              setPending(false);
            }
          }}
        >
          {pending ? "Saving…" : "Save changes"}
        </button>
        <p role="status">
          {notice ||
            (!token ? "Enter your operator token to make changes." : "")}
        </p>
        <details>
          <summary>Add a model profile</summary>
          <p>
            Set LLM_PROFILES in the worker environment with the provider, model,
            prices and credentials. Restart the worker to load the profile.
            Supported protocols include Gemini, Anthropic and Chat Completions.
          </p>
        </details>
      </article>
      <div>
        <article className="card">
          <h2>
            <Waypoints />
            Application
          </h2>
          <div className="kv">
            Name<b>{target.name}</b>
          </div>
          <div className="kv">
            Prometheus job<b>{target.job}</b>
          </div>
          <div className="kv">
            Loki service<b>{target.service}</b>
          </div>
          {Object.entries(target.alerts).map(([k, v]) => (
            <div className="kv" key={k}>
              {k}
              <b>{v}</b>
            </div>
          ))}
          <details>
            <summary>Connect Alertmanager</summary>
            <p>
              Send firing and resolved events to the OpsPilot API at{" "}
              <code>/webhooks/alertmanager</code> with the webhook bearer
              secret. Configure your service and alert mappings in target.json
              and restart the stack.
            </p>
          </details>
        </article>
        <article className="card">
          <h2>
            <Radio />
            Integrations
          </h2>
          {(["slack", "langfuse"] as const).map((k) => (
            <div className="kv" key={k}>
              {k === "slack" ? "Slack" : "Langfuse"}
              <span className={config[k] ? "pill" : "muted"}>
                {config[k] ? "Configured" : "Not configured"}
              </span>
            </div>
          ))}
          <small>
            Configuration reflects worker settings. Delivery is verified
            separately.
          </small>
        </article>
        <Audit token={token} />
      </div>
    </div>
  );
}
