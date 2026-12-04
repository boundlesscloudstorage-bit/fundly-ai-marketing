"use client";

import { useCallback, useEffect, useState } from "react";
import {
  deleteSiteFact,
  getFundlyKnowledge,
  getSavedSiteFacts,
  refreshFundlyKnowledge,
  saveSiteFacts,
  scanSite,
  type FundlyKnowledgeStatus,
  type SavedSiteFact,
  type SiteScanResponse,
} from "@/lib/api";

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

export default function FundlyFactsPanel() {
  const [status, setStatus] = useState<FundlyKnowledgeStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [siteUrl, setSiteUrl] = useState("https://fundly.uk");
  const [scan, setScan] = useState<SiteScanResponse | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [saved, setSaved] = useState<SavedSiteFact[]>([]);
  const [siteBusy, setSiteBusy] = useState(false);
  const [siteMessage, setSiteMessage] = useState("");

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const [knowledge, savedFacts] = await Promise.all([getFundlyKnowledge(signal), getSavedSiteFacts(signal)]);
      setStatus(knowledge);
      setSaved(savedFacts.items);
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

  async function readSite() {
    setSiteBusy(true);
    setError("");
    setSiteMessage("");
    setScan(null);
    setPicked(new Set());
    try {
      const result = await scanSite(siteUrl.trim());
      setScan(result);
      if (result.proposals.length === 0) setSiteMessage("The page was read, but no clear facts were found. Try another page.");
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSiteBusy(false);
    }
  }

  function toggle(text: string) {
    setPicked((current) => {
      const next = new Set(current);
      if (next.has(text)) next.delete(text);
      else next.add(text);
      return next;
    });
  }

  async function saveSelected() {
    if (!scan || picked.size === 0) return;
    setSiteBusy(true);
    setError("");
    try {
      const result = await saveSiteFacts(scan.url, [...picked]);
      setSaved(result.items);
      setSiteMessage(`Saved. ${result.skipped > 0 ? `${result.skipped} skipped (duplicate, too long, sounded like a promise, or over the limit of 40). ` : ""}The writer uses them from the next draft.`);
      setScan(null);
      setPicked(new Set());
      await load();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSiteBusy(false);
    }
  }

  async function removeSaved(id: string) {
    setSiteBusy(true);
    setError("");
    try {
      setSaved((await deleteSiteFact(id)).items);
      await load();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSiteBusy(false);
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
        Posts and reply drafts use only the facts below for anything specific about Fundly. Add facts below by letting the writer read your website, or edit <code>api/fundly_facts.md</code> (one fact per line, starting with “- ”) and click Re-read. The Fundly API source stays off until <code>FUNDLY_API_URL</code> is set.
      </p>
      <div className="publishing-actions">
        <button className="workflow-button compact" type="button" disabled={busy} onClick={refresh}>{busy ? "Reading…" : "Re-read facts"}</button>
      </div>
      <div className="site-reader">
        <div className="publishing-log-title">Learn from your website</div>
        <p className="publishing-note">
          Enter a page address. The app reads it and suggests short facts. Nothing is used until you tick the facts that are true and current and save them.
        </p>
        <div className="site-reader-row">
          <input
            type="url"
            value={siteUrl}
            onChange={(event) => setSiteUrl(event.target.value)}
            placeholder="https://your-site.com/about"
            aria-label="Page address to read"
          />
          <button className="workflow-button compact" type="button" disabled={siteBusy || siteUrl.trim().length < 8} onClick={readSite}>
            {siteBusy && !scan ? "Reading…" : "Read this page"}
          </button>
        </div>
        {scan && scan.proposals.length > 0 && (
          <div className="site-proposals">
            <p className="publishing-note">Read “{scan.title || scan.url}”. Tick only the facts that are true today:</p>
            <div className="publishing-actions">
              <button className="secondary-action" type="button" disabled={siteBusy || picked.size === scan.proposals.length} onClick={() => setPicked(new Set(scan.proposals))}>
                Select all
              </button>
              <button className="secondary-action" type="button" disabled={siteBusy || picked.size === 0} onClick={() => setPicked(new Set())}>
                Clear all
              </button>
            </div>
            <ul>
              {scan.proposals.map((text) => (
                <li key={text}>
                  <label>
                    <input type="checkbox" checked={picked.has(text)} onChange={() => toggle(text)} /> <span>{text}</span>
                  </label>
                </li>
              ))}
            </ul>
            <div className="publishing-actions">
              <button className="workflow-button compact" type="button" disabled={siteBusy || picked.size === 0} onClick={saveSelected}>
                {siteBusy ? "Saving…" : `Save ${picked.size} selected`}
              </button>
            </div>
          </div>
        )}
        {siteMessage && <p className="publishing-note" role="status">{siteMessage}</p>}
        {saved.length > 0 && (
          <div className="site-saved">
            <div className="publishing-log-title">Approved website facts</div>
            <ul>
              {saved.map((fact) => (
                <li key={fact.id}>
                  <span>{fact.text}</span>
                  <button className="secondary-action" type="button" disabled={siteBusy} onClick={() => removeSaved(fact.id)} aria-label={`Remove: ${fact.text}`}>
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      {error && <div className="workflow-error" role="alert">{error}</div>}
      {status && (
        <>
          <ul className="fundly-sources">
            <li><strong>Facts file</strong> {status.file.enabled ? `${status.file.facts} facts` : "not found"}{status.file.skipped > 0 && `, ${status.file.skipped} skipped (too long or sounded like a promise)`}{status.file.error && ` — ${status.file.error}`}</li>
            <li><strong>Website facts</strong> {status.saved.facts} approved{status.saved.error && ` — ${status.saved.error}`}</li>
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
