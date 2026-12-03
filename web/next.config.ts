import type { NextConfig } from "next";

// Hosted on Cloudflare Pages the dashboard is a static export (npm run build:pages);
// local development and `npm run build` are unchanged.
const nextConfig: NextConfig = process.env.NEXT_OUTPUT === "export" ? { output: "export" } : {};

export default nextConfig;
