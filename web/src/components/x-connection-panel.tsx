"use client";

import { useCallback, useEffect, useState } from "react";
import { disconnectX, getXStatus, startXConnect, type XConnectionStatus } from "@/lib/api";

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

export default function XConnectionPanel() {
  const [status, setStatus] = useState<XConnectionStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      setStatus(await getXStatus(signal));
    } catch (caught) {
      if (!signal?.aborted) setError(errorMessage(caught));
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams(window.location.search);
    const result = params.get("x");
    if (result) {
      if (result === "connected") setMessage("X account connected.");
      else if (result === "denied") setError("X sign-in was cancelled. Nothing was connected.");
      else setError(params.get("reason") || "X sign-in failed. Please try again.");
      window.history.replaceState(null, "", window.location.pathname + "#publishing");
    }
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  async function connect() {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      window.location.assign(await startXConnect());
    } catch (caught) {
      setError(errorMessage(caught));
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      setStatus(await disconnectX());
      setMessage("X disconnected. You can revoke access at x.com/settings/connected_apps.");
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel x-connection-panel" id="x-connection" aria-labelledby="x-connection-title">
      <div className="publishing-head">
        <div>
          <div className="eyebrow">X ACCOUNT</div>
          <h2 id="x-connection-title">{status?.connected ? `Connected as @${status.username}` : "Connect your X account"}</h2>
        </div>
        <div className="publishing-badges">
          <span className={`publish-badge ${status?.connected ? "status-published" : "paused"}`}>
            {status?.connected ? "CONNECTED" : status?.needs_reconnect ? "RECONNECT" : "NOT CONNECTED"}
          </span>
        </div>
      </div>
      {error && <div className="workflow-error" role="alert">{error}</div>}
      {message && <div className="workflow-success" role="status">{message}</div>}
      {status && !status.configured && (
        <p className="publishing-note">X sign-in is not configured yet. Add X_CLIENT_ID, X_CLIENT_SECRET and X_TOKEN_KEY to api/.env and restart the API.</p>
      )}
      {status?.configured && (
        <>
          <p className="publishing-note">
            Connecting lets the agent post to X for you. Nothing is posted by connecting; posts stay in dry-run mode until live mode is switched on and approved.
          </p>
          <div className="publishing-actions">
            {status.connected ? (
              <button className="secondary-action" type="button" disabled={busy} onClick={disconnect}>Disconnect X</button>
            ) : (
              <button className="workflow-button compact" type="button" disabled={busy} onClick={connect}>
                {busy ? "Opening X…" : status.needs_reconnect ? "Reconnect X" : "Connect X"}
              </button>
            )}
          </div>
        </>
      )}
    </section>
  );
}
