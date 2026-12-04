"use client";

import { useCallback, useEffect, useState } from "react";
import {
  getPublishSchedule,
  getSchedulerState,
  sendSchedulerHeartbeat,
  setAwayMode,
  type SchedulerState,
} from "@/lib/api";

const HEARTBEAT_MS = 5 * 60 * 1000;
const AWAY_CHOICES = [
  { label: "8 hours", hours: 8 },
  { label: "24 hours", hours: 24 },
  { label: "2 days", hours: 48 },
  { label: "7 days", hours: 168 },
];

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

function when(iso: string | null) {
  if (!iso) return "";
  return new Date(iso).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

async function currentDueTimes(): Promise<string[] | null> {
  try {
    return (await getPublishSchedule()).due_times;
  } catch {
    return null; // the API may still be waking up; keep the last known list
  }
}

export default function SchedulerPanel() {
  const [available, setAvailable] = useState<boolean | null>(null);
  const [state, setState] = useState<SchedulerState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Tell the Worker you are here: now, every 5 minutes while this tab is visible, and when you return to it.
  useEffect(() => {
    const controller = new AbortController();
    let stopped = false;

    async function beat() {
      if (stopped || document.visibilityState !== "visible") return;
      try {
        const next = await sendSchedulerHeartbeat(await currentDueTimes());
        if (!stopped) {
          setState(next);
          setAvailable(true);
        }
      } catch {
        // storage not set up or temporarily unreachable; the status check below decides what to show
      }
    }

    (async () => {
      const first = await getSchedulerState(controller.signal).catch(() => null);
      if (stopped) return;
      setAvailable(first !== null);
      if (first) {
        setState(first);
        void beat();
      }
    })();

    const timer = window.setInterval(beat, HEARTBEAT_MS);
    const onVisible = () => void beat();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      stopped = true;
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  const choose = useCallback(async (hours: number) => {
    setBusy(true);
    setError("");
    try {
      setState(await setAwayMode(hours, await currentDueTimes()));
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  }, []);

  if (available === null || available === false) return null; // local development: no Worker, no panel

  const away = state?.away ?? false;
  const waiting = state?.waiting_count ?? 0;
  const scheduled = state?.scheduled_count ?? 0;

  return (
    <section className="panel scheduler-panel" id="scheduler" aria-labelledby="scheduler-title">
      <div className="publishing-head">
        <div>
          <div className="eyebrow">WHEN SCHEDULED POSTS GO OUT</div>
          <h2 id="scheduler-title">Scheduler</h2>
        </div>
        <span className={`publish-badge${away || state?.here ? " status-published" : " paused"}`}>
          {away ? "AWAY MODE" : state?.here ? "RUNNING WHILE YOU ARE HERE" : "OFF"}
        </span>
      </div>
      <p className="publishing-note">
        The scheduler only runs while you are logged in with this page open, or while Away mode is on. When nothing is due it does not
        run at all, so it uses no background time. Posts you schedule go out within about 10 minutes of their time.
      </p>
      {state && (
        <>
          <p className="publishing-note">
            {away
              ? `Away mode is on until ${when(state.away_until)}. It only wakes up when a post is due.`
              : "Away mode is off. When you close this page, the scheduler stops after about 30 minutes."}
            {scheduled === 0 ? " No posts are waiting to go out." : ` ${scheduled} scheduled ${scheduled === 1 ? "post" : "posts"}${state.next_due ? `, next due ${when(state.next_due)}` : ""}.`}
          </p>
          {!away && scheduled > 0 && (
            <div className="workflow-error" role="status">
              {scheduled === 1 ? "A post is" : `${scheduled} posts are`} scheduled. If you will be away, turn on Away mode so {scheduled === 1 ? "it goes" : "they go"} out on time.
            </div>
          )}
          {waiting > 0 && !away && <p className="publishing-note">{waiting} post{waiting === 1 ? " is" : "s are"} due now and will be sent within about 10 minutes while you are here.</p>}
          <div className="publishing-actions">
            {AWAY_CHOICES.map((choice) => (
              <button key={choice.hours} className="workflow-button compact" type="button" disabled={busy} onClick={() => choose(choice.hours)}>
                Away for {choice.label}
              </button>
            ))}
            {away && (
              <button className="workflow-button compact" type="button" disabled={busy} onClick={() => choose(0)}>
                Turn off Away mode
              </button>
            )}
          </div>
          {state.last_run && (
            <p className="publishing-note">
              Last run {when(state.last_run.at)}: {state.last_run.ok ? "OK" : state.last_run.reason ?? `error ${state.last_run.status ?? ""}`}.
            </p>
          )}
        </>
      )}
      {error && <div className="workflow-error" role="alert">{error}</div>}
    </section>
  );
}
