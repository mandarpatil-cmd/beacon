import { useState, type FormEvent } from "react";
import { credentialsError, type Credentials } from "../lib/credentials";

export function Connect({ onConnect, error }: { onConnect: (c: Credentials) => void; error: string | null }) {
  const [site, setSite] = useState("");
  const [key, setKey] = useState("");
  const [problem, setProblem] = useState<string | null>(null);

  function submit(event: FormEvent) {
    event.preventDefault();
    const message = credentialsError(site, key);
    setProblem(message);
    if (!message) onConnect({ site: site.trim(), key: key.trim() });
  }

  return (
    <main className="connect">
      <h1>Beacon</h1>
      <p>
        Enter a site ID and a <strong>read</strong> key. Create them with{" "}
        <code>docker compose exec api beacon site create …</code> and{" "}
        <code>beacon key create &lt;site&gt; --kind read</code>, or run the demo profile, which prints a ready-made link.
      </p>
      <form onSubmit={submit} className="card">
        <label>
          Site ID
          <input value={site} onChange={(e) => setSite(e.target.value)} placeholder="2f7c…-…" autoComplete="off" spellCheck={false} />
        </label>
        <label>
          Read key
          <input value={key} onChange={(e) => setKey(e.target.value)} placeholder="bcn_r_…" type="password" autoComplete="off" />
        </label>
        {(problem ?? error) && (
          <p className="form-error" role="alert">
            {problem ?? error}
          </p>
        )}
        <button type="submit">Open dashboard</button>
      </form>
      <p className="hint">The key stays in this tab's URL fragment, which browsers never send to a server.</p>
    </main>
  );
}
