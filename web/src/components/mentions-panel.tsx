"use client";

import { useCallback, useEffect, useState } from "react";
import {
  blockMentionAuthor,
  checkMentions,
  draftMentionReply,
  getMentions,
  getPublishingStatus,
  sendMentionReply,
  skipMention,
  type MentionItem,
} from "@/lib/api";

const MAX_REPLY = 280;

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

type Confirm = { id: string; kind: "send" | "block" } | null;

export default function MentionsPanel() {
  const [items, setItems] = useState<MentionItem[]>([]);
  const [texts, setTexts] = useState<Record<string, string>>({});
  const [live, setLive] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<Confirm>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const [mentions, status] = await Promise.all([getMentions(signal), getPublishingStatus(signal)]);
      setItems(mentions.items);
      setLive(status.mode === "live");
      setTexts((current) => {
        const next = { ...current };
        for (const item of mentions.items) if (next[item.id] === undefined && item.draft_reply) next[item.id] = item.draft_reply;
        return next;
      });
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

  function replace(item: MentionItem) {
    setItems((current) => current.map((existing) => (existing.id === item.id ? item : existing)));
  }

  async function run(id: string, action: () => Promise<void>) {
    setBusy(id);
    setError("");
    setMessage("");
    setConfirm(null);
    try {
      await action();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(null);
    }
  }

  async function check() {
    setBusy("check");
    setError("");
    setMessage("");
    try {
      const result = await checkMentions();
      setMessage(result.message);
      await load();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(null);
    }
  }

  const draft = (item: MentionItem) =>
    run(item.id, async () => {
      const updated = await draftMentionReply(item.id);
      replace(updated);
      setTexts((current) => ({ ...current, [item.id]: updated.draft_reply ?? "" }));
      setMessage("Draft ready. Read it, edit it if you like, then send it yourself.");
    });

  const send = (item: MentionItem) =>
    run(item.id, async () => {
      const result = await sendMentionReply(item.id, texts[item.id] ?? "");
      replace(result.item);
      if (result.sent) setMessage(`Reply sent to @${item.author_username}.`);
      else if (result.item.status === "failed") setError(result.message);
      else setMessage(result.message);
    });

  const skip = (item: MentionItem) => run(item.id, async () => replace(await skipMention(item.id)));
  const block = (item: MentionItem) =>
    run(item.id, async () => {
      replace(await blockMentionAuthor(item.id));
      setMessage(`@${item.author_username} will not get replies.`);
    });

  const open = items.filter((item) => item.status === "new" || item.status === "failed");
  const done = items.filter((item) => item.status === "replied" || item.status === "skipped");

  return (
    <section className="panel mentions-panel" id="replies" aria-labelledby="mentions-title">
      <div className="publishing-head">
        <div>
          <div className="eyebrow">REPLIES</div>
          <h2 id="mentions-title">Mentions inbox</h2>
        </div>
        <div className="publishing-badges">
          <span className="publish-badge">{open.length} TO REVIEW</span>
          <span className={`publish-badge${live ? " mode live" : ""}`}>{live ? "LIVE" : "DRY RUN"}</span>
        </div>
      </div>
      <p className="publishing-note">
        People who mention @fundlyai show up here. Nothing is sent without your click, and only people who mentioned you can be replied to. Each new mention X returns is billed by X (about half a cent).
        {!live && " In dry-run mode, sending records nothing."}
      </p>
      <div className="publishing-actions">
        <button className="workflow-button compact" type="button" disabled={busy !== null} onClick={check}>{busy === "check" ? "Checking…" : "Check for new mentions"}</button>
      </div>
      {loading && <div className="resource-state">Loading mentions…</div>}
      {error && <div className="workflow-error" role="alert">{error}</div>}
      {message && <div className="workflow-success" role="status">{message}</div>}
      {!loading && items.length === 0 && !error && (
        <div className="workflow-empty"><span>✉</span><strong>No mentions yet</strong><p>Click “Check for new mentions” to look.</p></div>
      )}

      {open.map((item) => {
        const text = texts[item.id] ?? "";
        const tooLong = Array.from(text).length > MAX_REPLY;
        const confirming = confirm?.id === item.id ? confirm.kind : null;
        return (
          <article className="publish-log-item mention-card" key={item.id}>
            <div className="publish-log-top">
              <span><strong>@{item.author_username}</strong>{item.author_name && ` · ${item.author_name}`}</span>
              <time dateTime={item.posted_at}>{new Date(item.posted_at).toLocaleString()}</time>
            </div>
            <p className="publish-log-text">{item.text}</p>
            {item.status === "failed" && item.reason && <p className="publish-log-reason">{item.reason}</p>}
            <label className="workflow-field">Your reply
              <textarea rows={3} maxLength={1000} value={text} placeholder="Write a reply, or click Draft with AI" onChange={(event) => setTexts((current) => ({ ...current, [item.id]: event.target.value }))} />
            </label>
            <div className={`character-count ${tooLong ? "over-limit" : ""}`}>{Array.from(text).length} / {MAX_REPLY}</div>
            {confirming ? (
              <div className="publishing-actions">
                <span className="publishing-confirm">
                  {confirming === "send" ? (live ? `Send this reply publicly to @${item.author_username}?` : "Record this reply as a dry run?") : `Never reply to @${item.author_username} again?`}
                </span>
                <button className="workflow-button compact" type="button" disabled={busy !== null} onClick={() => void (confirming === "send" ? send(item) : block(item))}>{confirming === "send" ? (live ? "Yes, send it" : "Yes, record") : "Yes, block"}</button>
                <button className="secondary-action" type="button" onClick={() => setConfirm(null)}>Cancel</button>
              </div>
            ) : (
              <div className="publishing-actions">
                <button className="secondary-action danger-quiet" type="button" disabled={busy !== null} onClick={() => setConfirm({ id: item.id, kind: "block" })}>Never reply to them</button>
                <button className="secondary-action" type="button" disabled={busy !== null} onClick={() => void skip(item)}>Skip</button>
                <button className="secondary-action" type="button" disabled={busy !== null} onClick={() => void draft(item)}>{busy === item.id ? "Working…" : text ? "Redraft with AI" : "Draft with AI"}</button>
                <button className="workflow-button compact" type="button" disabled={busy !== null || !text.trim() || tooLong} onClick={() => setConfirm({ id: item.id, kind: "send" })}>Send reply…</button>
              </div>
            )}
          </article>
        );
      })}

      {done.length > 0 && (
        <div className="publishing-log">
          <div className="publishing-log-title">Handled</div>
          {done.map((item) => (
            <article className="publish-log-item" key={item.id}>
              <div className="publish-log-top">
                <span className={`publish-badge status-${item.status === "replied" ? "published" : "blocked"}`}>{item.status === "replied" ? "Replied" : "Skipped"}</span>
                <span><strong>@{item.author_username}</strong></span>
              </div>
              <p className="publish-log-text">{item.text}</p>
              {item.status === "replied" && item.draft_reply && <p className="publishing-note">You replied: {item.draft_reply}</p>}
              {item.status === "skipped" && item.reason && <p className="publish-log-reason">{item.reason}</p>}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
