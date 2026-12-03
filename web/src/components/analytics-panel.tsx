"use client";

import { useCallback, useEffect, useState } from "react";
import { getAnalyticsSummary, refreshAnalytics, type AnalyticsSummary } from "@/lib/api";

const number = new Intl.NumberFormat("en");
const percent = (value: number | null) => (value === null ? "–" : `${(value * 100).toFixed(1)}%`);

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

export default function AnalyticsPanel() {
  const [summary, setSummary] = useState<AnalyticsSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      setSummary(await getAnalyticsSummary(signal));
      setError("");
    } catch (caught) {
      if (!signal?.aborted) setError(errorMessage(caught));
    } finally {
      if (!signal?.aborted) setLoading(false);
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
    setMessage("");
    try {
      const result = await refreshAnalytics();
      setMessage(result.message);
      await load();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  const totals = summary?.totals;
  return (
    <section className="panel analytics-panel" id="analytics" aria-labelledby="analytics-title">
      <div className="publishing-head">
        <div>
          <div className="eyebrow">REAL PERFORMANCE</div>
          <h2 id="analytics-title">How your X posts are doing</h2>
        </div>
        {summary?.last_refreshed && <span className="publish-badge">UPDATED {new Date(summary.last_refreshed).toLocaleString()}</span>}
      </div>
      <p className="publishing-note">
        These are real numbers from X for posts published by this app, not the sample metrics above. Refreshing reads each post once a day from X (about half a cent per post).
      </p>
      <div className="publishing-actions">
        <button className="workflow-button compact" type="button" disabled={busy} onClick={refresh}>{busy ? "Refreshing…" : "Refresh numbers"}</button>
      </div>
      {loading && <div className="resource-state">Loading numbers…</div>}
      {error && <div className="workflow-error" role="alert">{error}</div>}
      {message && <div className="workflow-success" role="status">{message}</div>}

      {totals && totals.posts === 0 && !loading && (
        <div className="workflow-empty"><span>▤</span><strong>No live posts yet</strong><p>Numbers appear here after your first post goes out to X.</p></div>
      )}

      {totals && totals.posts > 0 && (
        <>
          <div className="analytics-stats">
            <div><strong>{number.format(totals.posts)}</strong><span>posts</span></div>
            <div><strong>{number.format(totals.impressions)}</strong><span>impressions</span></div>
            <div><strong>{number.format(totals.engagements)}</strong><span>engagements</span></div>
            <div><strong>{percent(totals.engagement_rate)}</strong><span>engagement rate</span></div>
            <div><strong>{number.format(totals.replies_sent)} / {number.format(totals.mentions_received)}</strong><span>replies sent / mentions</span></div>
          </div>
          <div className="publishing-log">
            <div className="publishing-log-title">Your posts</div>
            {summary.items.map((item) => (
              <article className={`publish-log-item${item.post_id === summary.top_post_id ? " top-post" : ""}`} key={item.post_id}>
                <div className="publish-log-top">
                  <span>{item.post_id === summary.top_post_id && <span className="publish-badge status-published">TOP POST</span>}</span>
                  <time dateTime={item.posted_at}>{new Date(item.posted_at).toLocaleString()}</time>
                </div>
                <p className="publish-log-text">{item.text}</p>
                {item.has_numbers ? (
                  <div className="analytics-metrics">
                    <span><strong>{number.format(item.impressions)}</strong> impressions</span>
                    <span><strong>{number.format(item.likes)}</strong> likes</span>
                    <span><strong>{number.format(item.replies)}</strong> replies</span>
                    <span><strong>{number.format(item.reposts)}</strong> reposts</span>
                    <span><strong>{number.format(item.quotes)}</strong> quotes</span>
                    <span><strong>{number.format(item.bookmarks)}</strong> bookmarks</span>
                    <span><strong>{percent(item.engagement_rate)}</strong> engagement</span>
                  </div>
                ) : (
                  <p className="publishing-note">No numbers yet. Click Refresh numbers.</p>
                )}
              </article>
            ))}
          </div>
        </>
      )}
    </section>
  );
}
