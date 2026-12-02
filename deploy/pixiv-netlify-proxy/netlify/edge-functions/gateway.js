import { handle as handlePixiv } from "./proxy.js";
import { handleGemini, isGeminiPath } from "../lib/gemini.js";

export async function route(request, { key, fetcher = fetch, next } = {}) {
  const { pathname } = new URL(request.url);
  if (pathname === "/" && next) return next();
  if (isGeminiPath(pathname)) return handleGemini(request, fetcher);
  return handlePixiv(request, { key, fetcher });
}

export default (request, context) => route(request, {
  key: Netlify.env.get("PROXY_KEY"),
  next: () => context.next(),
});
