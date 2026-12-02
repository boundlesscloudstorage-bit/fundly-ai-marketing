/** Who is using the dashboard and how to greet them. Configured via NEXT_PUBLIC_* settings. */

export const OPERATOR_NAME = (process.env.NEXT_PUBLIC_OPERATOR_NAME ?? "").trim();
export const OPERATOR_ROLE = (process.env.NEXT_PUBLIC_OPERATOR_ROLE ?? "").trim() || "Workspace admin";

export function operatorInitials(name: string = OPERATOR_NAME): string {
  const parts = name.split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "•";
  const letters = parts.length === 1 ? parts[0].slice(0, 1) : parts[0].slice(0, 1) + parts[parts.length - 1].slice(0, 1);
  return letters.toUpperCase();
}

export function greetingForHour(hour: number): { text: string; icon: string } {
  if (hour < 12) return { text: "Good morning", icon: "☀️" };
  if (hour < 18) return { text: "Good afternoon", icon: "🌤️" };
  return { text: "Good evening", icon: "🌙" };
}

export function formatLongDate(date: Date): string {
  return new Intl.DateTimeFormat("en-US", { weekday: "long", month: "long", day: "numeric", year: "numeric" }).format(date);
}
