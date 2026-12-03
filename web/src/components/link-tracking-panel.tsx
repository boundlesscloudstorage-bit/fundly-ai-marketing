"use client";

import { useCallback, useEffect, useState } from "react";
import { getLinkTracking, setLinkTracking, type LinkTrackingStatus } from "@/lib/api";

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

export default function LinkTrackingPanel() {
  const [status, setStatus] = useState<LinkTrackingStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      setStatus(await getLinkTracking(signal));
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

  async function toggle() {
    if (!status) return;
    setBusy(true);
    setError("");
    try {
      setStatus(await setLinkTracking(!status.enabled));
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel link-tracking-panel" id="link-tracking" aria-labelledby="link-tracking-title">
      <div className="publishing-head">
        <div>
          <div className="eyebrow">KNOW WHERE SIGNUPS COME FROM</div>
          <h2 id="link-tracking-title">Link tracking</h2>
        </div>
        {status && <span className={`publish-badge${status.enabled ? " status-published" : " paused"}`}>{status.enabled ? "ON" : "OFF"}</span>}
      </div>
      <p className="publishing-note">
        When on, links to {status ? status.domains.join(", ") : "Fundly"} get tracking codes added at the moment a post is published. Your saved drafts are never changed.
      </p>
      {status && (
        <>
          <div className="link-tracking-example">
            <div><span>Without</span><code>{status.example_before}</code></div>
            <div><span>With</span><code>{status.example_after}</code></div>
          </div>
          <p className="publishing-note">{status.note}</p>
          <div className="publishing-actions">
            <button className="workflow-button compact" type="button" disabled={busy} onClick={toggle}>
              {busy ? "Saving…" : status.enabled ? "Turn off link tracking" : "Turn on link tracking"}
            </button>
          </div>
        </>
      )}
      {error && <div className="workflow-error" role="alert">{error}</div>}
    </section>
  );
}
