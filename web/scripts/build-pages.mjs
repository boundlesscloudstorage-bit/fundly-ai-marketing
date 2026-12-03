// Builds the static dashboard for Cloudflare Pages into ./out (cross-platform, so it works on Windows too).
import { spawnSync } from "node:child_process";

const result = spawnSync("npx", ["next", "build"], {
  stdio: "inherit",
  shell: true,
  env: { ...process.env, NEXT_OUTPUT: "export", NEXT_PUBLIC_API_BASE_URL: "same-origin" },
});
process.exit(result.status ?? 1);
