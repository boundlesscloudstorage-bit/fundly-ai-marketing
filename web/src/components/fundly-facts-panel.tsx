"use client";

import { useCallback, useEffect, useState } from "react";
import { getFundlyKnowledge, refreshFundlyKnowledge, type FundlyKnowledgeStatus } from "@/lib/api";

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

export default function FundlyFactsPanel() {
  const [status, setStatus] = useState<FundlyKnowledgeStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      setStatus(await getFundlyKnowledge(signal));
      setError("");
    } catch (caught) {
      if (!signal?.aborted) setError(errorMessage(caught));
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  async function refresh() {
    setBusy(true);
    setError("");
    try {
      setStatus(await refreshFundlyKnowledge());
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  const sections = new Map<string, string[]>();
  status?.facts.forEach((fact) => sections.set(fact.section, [...(sections.get(fact.section) ?? []), fact.text]));

  return (
    <section className="panel fundly-facts-panel" id="fundly-facts" aria-labelledby="fundly-facts-title">
      <div className="publishing-head">
        <div>
          <div className="eyebrow">WHAT THE WRITER KNOWS</div>
          <h2 id="fundly-facts-title">Fundly facts</h2>
        </div>
        {status && <span className={`publish-badge${status.total_facts > 0 ? " status-published" : ""}`}>{status.total_facts} FACTS IN USE</span>}
      </div>
      <p className="publishing-note">
        Posts and reply drafts use only the facts below for anything specific about Fundly. Edit <code>api/fundly_facts.md</code> (one fact per line, starting with “- ”) and click Re-read. The Fundly API source stays off until <code>FUNDLY_API_URL</code> is set.
      </p>
      <div className="publishing-actions">
        <button className="workflow-button compact" type="button" disabled={busy} onClick={refresh}>{busy ? "Reading…" : "Re-read facts"}</button>
      </div>
      {error && <div className="workflow-error" role="alert">{error}</div>}
      {status && (
        <>
          <ul className="fundly-sources">
            <li><strong>Facts file</strong> {status.file.enabled ? `${status.file.facts} facts` : "not found"}{status.file.skipped > 0 && `, ${status.file.skipped} skipped (too long or sounded like a promise)`}{status.file.error && ` — ${status.file.error}`}</li>
            <li><strong>Fundly API</strong> {status.api.enabled ? `${status.api.facts} facts` : "off"}{status.api.skipped > 0 && `, ${status.api.skipped} skipped`}{status.api.error && ` — ${status.api.error}`}</li>
          </ul>
          {status.total_facts === 0 ? (
            <div className="workflow-empty"><span>✎</span><strong>No facts yet</strong><p>Until you add some, the writer stays general about Fundly.</p></div>
          ) : (
            <div className="fundly-fact-groups">
              {[...sections].map(([section, texts]) => (
                <div key={section}><div className="publishing-log-title">{section}</div><ul>{texts.map((text) => <li key={text}>{text}</li>)}</ul></div>
              ))}
            </div>
          )}
        </>
      )}
    </section>
  );
}
