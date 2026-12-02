"use client";

import { useCallback, useEffect, useState } from "react";
import {
  getPublishingLog,
  getPublishingStatus,
  runPublishing,
  setPublishingPaused,
  type PublishLogItem,
  type PublishLogStatus,
  type PublishStatusResponse,
} from "@/lib/api";

const statusLabels: Record<PublishLogStatus, string> = {
  dry_run: "Dry run",
  published: "Posted",
  failed: "Failed",
  blocked: "Blocked",
};

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

export default function PublishingPanel() {
  const [status, setStatus] = useState<PublishStatusResponse | null>(null);
  const [log, setLog] = useState<PublishLogItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const [nextStatus, nextLog] = await Promise.all([getPublishingStatus(signal), getPublishingLog(signal)]);
      setStatus(nextStatus);
      setLog(nextLog.items);
      setError("");
    } catch (caught) {
      if (signal?.aborted) return;
      setError(errorMessage(caught));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  async function togglePause() {
    if (!status) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      setStatus(await setPublishingPaused(!status.paused));
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  async function runNow() {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await runPublishing();
      setMessage(
        result.paused
          ? "Publishing is paused, so nothing was processed."
          : result.processed === 0
            ? "Nothing new was ready. Only approved X drafts whose time has come are processed."
            : `Processed ${result.processed} scheduled post${result.processed === 1 ? "" : "s"} as a dry run. Nothing was sent to X.`,
      );
      await load();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel publishing-panel" id="publishing" aria-labelledby="publishing-title">
      <div className="publishing-head">
        <div>
          <div className="eyebrow">PUBLISHING</div>
          <h2 id="publishing-title">X publishing</h2>
        </div>
        {status && (
          <div className="publishing-badges">
            <span className="publish-badge mode">{status.mode === "dry_run" ? "DRY RUN" : status.mode.toUpperCase()}</span>
            {status.paused && <span className="publish-badge paused">PAUSED</span>}
          </div>
        )}
      </div>

      {loading && <div className="resource-state">Loading publishing status…</div>}
      {error && <div className="workflow-error" role="alert">{error}</div>}
      {message && <div className="workflow-success" role="status">{message}</div>}

      {status && (
        <>
          <p className="publishing-note">{status.note}</p>
          <div className="publishing-actions">
            <span className="publishing-due"><strong>{status.due_count}</strong> ready to post{status.attention_count > 0 && <span className="publishing-attention"> · <strong>{status.attention_count}</strong> need{status.attention_count === 1 ? "s" : ""} attention</span>}</span>
            <button className="secondary-action" type="button" disabled={busy} onClick={togglePause}>
              {status.paused ? "Resume publishing" : "Pause publishing"}
            </button>
            <button className="workflow-button compact" type="button" disabled={busy || status.paused} onClick={runNow}>
              {busy ? "Working…" : "Run due posts (dry run)"}
            </button>
          </div>
        </>
      )}

      <div className="publishing-log" aria-live="polite">
        <div className="publishing-log-title">Recent activity</div>
        {log.length === 0 && !loading && <div className="workflow-empty"><span>▤</span><strong>No publishing activity yet</strong><p>Schedule an approved X draft, then run due posts.</p></div>}
        {log.map((item) => (
          <article className="publish-log-item" key={item.id}>
            <div className="publish-log-top">
              <span className={`publish-badge status-${item.status}`}>{statusLabels[item.status]}</span>
              <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString()}</time>
            </div>
            <p className="publish-log-text">{item.text}</p>
            {item.reason && <p className="publish-log-reason">{item.reason}</p>}
          </article>
        ))}
      </div>
    </section>
  );
}
