"use client";

import { useCallback, useEffect, useState } from "react";
import {
  draftImageUrl,
  getPublishingLog,
  getPublishingReady,
  getPublishingStatus,
  postEntryNow,
  runPublishing,
  setPublishingPaused,
  setScheduledPostingArmed,
  type PublishLogItem,
  type PublishReadyItem,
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
  const [ready, setReady] = useState<PublishReadyItem[]>([]);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [confirmingArm, setConfirmingArm] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const [nextStatus, nextLog, nextReady] = await Promise.all([
        getPublishingStatus(signal),
        getPublishingLog(signal),
        getPublishingReady(signal),
      ]);
      setStatus(nextStatus);
      setLog(nextLog.items);
      setReady(nextReady.items);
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

  async function postNow(entryId: string) {
    if (!status) return;
    setBusy(true);
    setError("");
    setMessage("");
    setConfirming(null);
    try {
      const item = await postEntryNow(entryId);
      if (item.status === "failed") setError(item.reason || "X did not accept the post.");
      else setMessage(status.mode === "live" ? "Posted to X." : "Recorded as a dry run. Nothing was sent to X.");
      await load();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  async function toggleArmed() {
    if (!status) return;
    setBusy(true);
    setError("");
    setMessage("");
    setConfirmingArm(false);
    try {
      setStatus(await setScheduledPostingArmed(!status.live_armed));
      setMessage(status.live_armed ? "Scheduled posting is off." : "Scheduled posting is on. Due posts will be published to X.");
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
            <span className={`publish-badge mode${status.mode === "live" ? " live" : ""}`}>{status.mode === "dry_run" ? "DRY RUN" : status.mode.toUpperCase()}</span>
            {status.mode === "live" && <span className={`publish-badge ${status.live_armed ? "status-published" : "paused"}`}>{status.live_armed ? "SCHEDULED ON" : "SCHEDULED OFF"}</span>}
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
            <button className="workflow-button compact" type="button" disabled={busy || status.paused || (status.mode === "live" && !status.live_armed)} onClick={runNow}>
              {busy ? "Working…" : status.mode === "live" ? "Run due posts" : "Run due posts (dry run)"}
            </button>
          </div>
          {status.mode === "live" && status.live_available && (
            <div className="publishing-actions">
              {confirmingArm ? (
                <>
                  <span className="publishing-confirm">Turn on scheduled posting? Due approved posts will be published to X automatically.</span>
                  <button className="workflow-button compact" type="button" disabled={busy} onClick={toggleArmed}>Yes, turn on</button>
                  <button className="secondary-action" type="button" onClick={() => setConfirmingArm(false)}>Cancel</button>
                </>
              ) : (
                <button className="secondary-action" type="button" disabled={busy} onClick={() => (status.live_armed ? void toggleArmed() : setConfirmingArm(true))}>
                  {status.live_armed ? "Turn off scheduled posting" : "Allow scheduled posting"}
                </button>
              )}
            </div>
          )}
          <div className="publishing-ready">
            <div className="publishing-log-title">Ready to post</div>
            {ready.length === 0 && <p className="publishing-note">No approved X posts are scheduled. Approve a draft and schedule it on the calendar.</p>}
            {ready.map((item) => (
              <article className="publish-log-item" key={item.calendar_entry_id}>
                <div className="publish-log-top">
                  <span className="publish-badge">SCHEDULED</span>
                  <time dateTime={item.scheduled_for}>{new Date(item.scheduled_for).toLocaleString()}</time>
                </div>
                <p className="publish-log-text">{item.text}</p>
                {item.has_image ? (
                  // eslint-disable-next-line @next/next/no-img-element -- stored poster preview from the API
                  <img className="publish-ready-image" src={draftImageUrl(item.draft_id)} alt="Poster that will be posted with this text" />
                ) : (
                  <p className="publishing-note">No poster attached. This will post as text only.</p>
                )}
                {confirming === item.calendar_entry_id ? (
                  <div className="publishing-actions">
                    <span className="publishing-confirm">{status.mode === "live" ? "Post this to X now? It will be public." : "Record this as a dry run?"}</span>
                    <button className="workflow-button compact" type="button" disabled={busy || status.paused} onClick={() => void postNow(item.calendar_entry_id)}>{status.mode === "live" ? "Yes, post it" : "Yes, record"}</button>
                    <button className="secondary-action" type="button" onClick={() => setConfirming(null)}>Cancel</button>
                  </div>
                ) : (
                  <div className="publishing-actions">
                    <button className="secondary-action" type="button" disabled={busy || status.paused} onClick={() => setConfirming(item.calendar_entry_id)}>{status.mode === "live" ? "Post now" : "Test post now"}</button>
                  </div>
                )}
              </article>
            ))}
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
