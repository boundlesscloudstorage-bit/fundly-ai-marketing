"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  attachDraftImage,
  draftImageUrl,
  getDraftImageInfo,
  removeDraftImage,
  renderPoster,
  type DraftImageInfo,
  type PosterFormat,
  type PosterResponse,
  type PosterTemplate,
  type PosterTheme,
} from "@/lib/api";

export interface PosterSeed {
  id: number;
  headline: string;
  body?: string;
  draftId?: string;
}

const templates: [PosterTemplate, string][] = [
  ["quote", "Inspiration"],
  ["tip", "Money tip"],
  ["feature", "Product feature"],
  ["announcement", "Announcement"],
];

const formats: [PosterFormat, string][] = [
  ["landscape", "Landscape 16:9 (X feed)"],
  ["square", "Square 1:1"],
];

const themes: [PosterTheme, string][] = [
  ["violet", "Violet"],
  ["midnight", "Midnight"],
  ["sunrise", "Sunrise"],
];

/** Build a poster headline from a caption: first sentence, no hashtags, max 140 characters. */
export function headlineFromCaption(caption: string): string {
  const cleaned = caption.replace(/#\w+/g, "").replace(/\s+/g, " ").trim();
  const firstSentence = cleaned.match(/^.*?[.!?](?=\s|$)/)?.[0] ?? cleaned;
  if (firstSentence.length <= 140) return firstSentence;
  const cut = firstSentence.slice(0, 137);
  return `${cut.slice(0, Math.max(cut.lastIndexOf(" "), 40)).trimEnd()}…`;
}

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

function triggerDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function svgToPngBlob(poster: PosterResponse): Promise<Blob> {
  const svgUrl = URL.createObjectURL(new Blob([poster.svg], { type: "image/svg+xml;charset=utf-8" }));
  try {
    const image = new Image();
    await new Promise<void>((resolve, reject) => {
      image.onload = () => resolve();
      image.onerror = () => reject(new Error("The browser could not render this poster to an image."));
      image.src = svgUrl;
    });
    const canvas = document.createElement("canvas");
    canvas.width = poster.width;
    canvas.height = poster.height;
    const context = canvas.getContext("2d");
    if (!context) throw new Error("Image export is not supported in this browser.");
    context.drawImage(image, 0, 0, poster.width, poster.height);
    return await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("Could not create the PNG file."))), "image/png"),
    );
  } finally {
    URL.revokeObjectURL(svgUrl);
  }
}

export default function PosterStudio({
  seed,
  onPosterChange,
}: {
  seed: PosterSeed | null;
  onPosterChange?: (draftId: string, attached: boolean) => void;
}) {
  const [template, setTemplate] = useState<PosterTemplate>("quote");
  const [format, setFormat] = useState<PosterFormat>("landscape");
  const [theme, setTheme] = useState<PosterTheme>("violet");
  const [headline, setHeadline] = useState("");
  const [body, setBody] = useState("");
  const [cta, setCta] = useState("");
  const [poster, setPoster] = useState<PosterResponse | null>(null);
  const [rendering, setRendering] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState("");
  const [attaching, setAttaching] = useState(false);
  const [attached, setAttached] = useState<DraftImageInfo | null>(null);
  const [imageVersion, setImageVersion] = useState(0);
  const [notice, setNotice] = useState("");
  const sectionRef = useRef<HTMLElement | null>(null);
  const posterChangeRef = useRef(onPosterChange);
  useEffect(() => {
    posterChangeRef.current = onPosterChange;
  });
  const draftId = seed?.draftId;

  useEffect(() => {
    if (!seed) return;
    setHeadline(seed.headline);
    setBody(seed.body ?? "");
    setPoster(null);
    setError("");
    setNotice("");
    setAttached(null);
    if (seed.draftId) {
      getDraftImageInfo(seed.draftId)
        .then((info) => {
          setAttached(info.has_image ? info : null);
          posterChangeRef.current?.(seed.draftId as string, info.has_image);
        })
        .catch(() => undefined);
    }
    sectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [seed]);

  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setRendering(true);
    setError("");
    try {
      setPoster(
        await renderPoster({
          template,
          format,
          theme,
          headline: headline.trim(),
          body: body.trim() || undefined,
          cta: cta.trim() || undefined,
        }),
      );
    } catch (caught) {
      setPoster(null);
      setError(errorMessage(caught));
    } finally {
      setRendering(false);
    }
  }

  function downloadSvg() {
    if (!poster) return;
    triggerDownload(new Blob([poster.svg], { type: "image/svg+xml;charset=utf-8" }), `fundly-${poster.template}-${poster.format}.svg`);
  }

  async function attachToDraft() {
    if (!poster || !draftId) return;
    setAttaching(true);
    setError("");
    setNotice("");
    try {
      const blob = await svgToPngBlob(poster);
      const bytes = new Uint8Array(await blob.arrayBuffer());
      let binary = "";
      for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
      const info = await attachDraftImage(draftId, btoa(binary), poster.alt_text);
      setAttached(info);
      onPosterChange?.(draftId, true);
      setImageVersion((version) => version + 1);
      setNotice("Poster attached. Your next steps are just below.");
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setAttaching(false);
    }
  }

  async function detachFromDraft() {
    if (!draftId) return;
    setAttaching(true);
    setError("");
    setNotice("");
    try {
      await removeDraftImage(draftId);
      setAttached(null);
      onPosterChange?.(draftId, false);
      setNotice("Poster removed from the draft.");
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setAttaching(false);
    }
  }

  async function downloadPng() {
    if (!poster) return;
    setExporting(true);
    setError("");
    try {
      triggerDownload(await svgToPngBlob(poster), `fundly-${poster.template}-${poster.format}.png`);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setExporting(false);
    }
  }

  const previewSrc = poster ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(poster.svg)}` : null;

  return (
    <section className="workflow-panel poster-studio" id="poster-studio" aria-labelledby="poster-studio-title" ref={sectionRef}>
      <div className="workflow-panel-heading">
        <div>
          <div className="eyebrow">POSTER STUDIO</div>
          <h3 id="poster-studio-title">Create a branded poster</h3>
          <p>Fixed Fundly templates keep colours and text crisp. Every poster carries a risk disclaimer.</p>
        </div>
        <span className="workflow-spark">▦</span>
      </div>
      <div className="poster-layout">
        <form className="generator-form" onSubmit={generate}>
          <label className="workflow-field">Headline<textarea value={headline} rows={2} minLength={3} maxLength={140} required placeholder="e.g. Small steps today build the future you want" onChange={(event) => setHeadline(event.target.value)} /></label>
          <div className="field-help" aria-live="polite">{headline.length}/140 characters</div>
          <label className="workflow-field">Supporting line (optional)<textarea value={body} rows={2} maxLength={220} placeholder="One short sentence of context" onChange={(event) => setBody(event.target.value)} /></label>
          <label className="workflow-field">Button text (optional)<input value={cta} maxLength={32} placeholder="e.g. Join Fundly" onChange={(event) => setCta(event.target.value)} /></label>
          <div className="workflow-select-grid">
            <label className="workflow-field">Style<select value={template} onChange={(event) => setTemplate(event.target.value as PosterTemplate)}>{templates.map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
            <label className="workflow-field">Size<select value={format} onChange={(event) => setFormat(event.target.value as PosterFormat)}>{formats.map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
            <label className="workflow-field">Colour<select value={theme} onChange={(event) => setTheme(event.target.value as PosterTheme)}>{themes.map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
          </div>
          {error && <div className="workflow-error" role="alert">{error}</div>}
          <button className="workflow-button" type="submit" disabled={rendering || headline.trim().length < 3}>{rendering ? "Rendering poster…" : poster ? "Update poster" : "▦  Generate poster"}</button>
        </form>
        <div className="poster-preview" aria-live="polite">
          {previewSrc && poster ? (
            <>
              {/* eslint-disable-next-line @next/next/no-img-element -- SVG data URL preview; next/image adds nothing here */}
              <img src={previewSrc} alt={poster.alt_text} width={poster.width} height={poster.height} className="poster-image" />
              <div className="poster-actions">
                <button className="secondary-action" type="button" onClick={downloadSvg}>Download SVG</button>
                <button className="workflow-button compact" type="button" disabled={exporting} onClick={downloadPng}>{exporting ? "Preparing PNG…" : "Download PNG"}</button>
              </div>
              {draftId && (
                <div className="poster-actions">
                  {attached && <button className="secondary-action" type="button" disabled={attaching} onClick={detachFromDraft}>Remove from draft</button>}
                  <button className="workflow-button compact" type="button" disabled={attaching} onClick={attachToDraft}>{attaching ? "Attaching…" : attached ? "Replace attached poster" : "Attach to draft"}</button>
                </div>
              )}
              {notice && <div className="workflow-success" role="status">{notice}</div>}
              {attached && draftId && (
                // eslint-disable-next-line @next/next/no-img-element -- stored poster preview from the API
                <img className="poster-attached-preview" src={draftImageUrl(draftId, imageVersion)} alt={attached.alt_text || "Attached poster"} />
              )}
              <span className="field-help">{poster.width}×{poster.height}px. {draftId ? "Attaching saves the poster with this draft; nothing is posted until you post it." : "Nothing is posted. Use Make poster on a saved draft to attach it."}</span>
            </>
          ) : (
            <div className="workflow-empty"><span>▦</span><strong>Your poster preview appears here</strong><p>Write a headline, or use “Make poster” on a saved draft.</p></div>
          )}
        </div>
      </div>
    </section>
  );
}
