"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  beaconSchedulerSchedule,
  getPublishSchedule,
  getSchedulerState,
  syncSchedulerSchedule,
  type SchedulerState,
} from "@/lib/api";

const SYNC_MS = 2 * 60 * 1000;

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

function when(iso: string | null) {
  if (!iso) return "";
  return new Date(iso).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export default function SchedulerPanel() {
  const [available, setAvailable] = useState<boolean | null>(null);
  const [state, setState] = useState<SchedulerState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const lastTimes = useRef<string[]>([]);

  const sync = useCallback(async () => {
    const schedule = await getPublishSchedule();
    lastTimes.current = schedule.due_times;
    const next = await syncSchedulerSchedule(schedule.due_times);
    setState(next);
    setAvailable(true);
  }, []);

  // While this page is open, keep the scheduler's list of due times current, and hand it over when you leave.
  useEffect(() => {
    const controller = new AbortController();
    let stopped = false;

    const quietSync = async () => {
      if (stopped || document.visibilityState !== "visible") return;
      try {
        await sync();
      } catch {
        // the API may be waking up; the next tick tries again
      }
    };
    const onVisibility = () => {
      if (document.visibilityState === "hidden") beaconSchedulerSchedule(lastTimes.current);
      else void quietSync();
    };

    (async () => {
      const first = await getSchedulerState(controller.signal).catch(() => null);
      if (stopped) return;
      setAvailable(first !== null);
      if (first) {
        setState(first);
        void quietSync();
      }
    })();

    const timer = window.setInterval(quietSync, SYNC_MS);
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pagehide", onVisibility);
    return () => {
      stopped = true;
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("pagehide", onVisibility);
    };
  }, [sync]);

  async function syncNow() {
    setBusy(true);
    setError("");
    try {
      await sync();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  if (!available) return null; // local development (no Worker) or storage not set up: no panel

  const scheduled = state?.scheduled_count ?? 0;
  const waiting = state?.waiting_count ?? 0;

  return (
    <section className="panel scheduler-panel" id="scheduler" aria-labelledby="scheduler-title">
      <div className="publishing-head">
        <div>
          <div className="eyebrow">WHEN SCHEDULED POSTS GO OUT</div>
          <h2 id="scheduler-title">Scheduler</h2>
        </div>
        <span className={`publish-badge${scheduled > 0 ? " status-published" : " paused"}`}>{scheduled > 0 ? "WATCHING" : "IDLE"}</span>
      </div>
      <p className="publishing-note">
        Scheduled posts go out on time even when you are logged out. The scheduler stays asleep until a post is due, so nothing
        runs in the background for no reason. A post goes out within about 10 minutes of its scheduled time.
      </p>
      {state && (
        <p className="publishing-note">
          {scheduled === 0
            ? "No posts are waiting to go out."
            : `${scheduled} scheduled ${scheduled === 1 ? "post" : "posts"}${state.next_due ? `, next due ${when(state.next_due)}` : ""}.`}
          {waiting > 0 ? ` ${waiting} due now.` : ""}
          {state.last_run ? ` Last run ${when(state.last_run.at)}: ${state.last_run.ok ? "OK" : state.last_run.reason ?? `error ${state.last_run.status ?? ""}`}.` : ""}
        </p>
      )}
      <div className="publishing-actions">
        <button className="workflow-button compact" type="button" disabled={busy} onClick={syncNow}>
          {busy ? "Updating…" : "Update scheduler now"}
        </button>
      </div>
      <p className="publishing-note">You do not need to press this. Every time you schedule, change or approve a post, the scheduler is updated on the spot, so you can log out straight away.</p>
      {error && <div className="workflow-error" role="alert">{error}</div>}
    </section>
  );
}
