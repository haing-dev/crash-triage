/* Cloudflare Worker for the Fund Tracker: the WHOLE site is behind the owner password.
     GET  /login   sign-in form          POST /login   password -> cookie (30 days)          /logout   clears it
   The password is the Worker secret OWNER_PASSWORD (copied by .github/workflows/fundsite.yml from the GitHub secret of
   the same name, the same password as the screener's owner login). The cookie holds an expiry time and an HMAC of it
   keyed by the password, so changing the password logs every browser out. */
const DAYS = 30, COOKIE = "ft";
const enc = new TextEncoder();
const pass = env => String(env.OWNER_PASSWORD || "").trim();

async function hmac(secret, msg) {
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(msg));
  return [...new Uint8Array(sig)].map(b => b.toString(16).padStart(2, "0")).join("");
}
function same(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}
function cookie(req, name) {
  const m = (req.headers.get("Cookie") || "").match(new RegExp("(?:^|;\\s*)" + name + "=([^;]+)"));
  return m ? decodeURIComponent(m[1]) : null;
}
async function signedIn(req, env) {
  if (!pass(env)) return false;
  const v = cookie(req, COOKIE);
  if (!v || !v.includes(".")) return false;
  const [exp, sig] = v.split(".");
  if (!(Number(exp) > Date.now())) return false;
  return same(sig, await hmac(pass(env), "ft:" + exp));
}
const back = (to, extra = {}) => new Response(null, { status: 303, headers: { Location: to, "Cache-Control": "no-store", ...extra } });
const form = failed => new Response(`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>Fund Tracker: sign in</title><style>
body{margin:0;font:16px/1.5 Arial,Helvetica,sans-serif;background:#fff;color:#000}main{max-width:360px;margin:15vh auto;padding:0 16px}
h1{font:700 28px/1.2 Georgia,serif;margin:0 0 20px}label{font-weight:700;font-size:14px}
input{display:block;width:100%;box-sizing:border-box;font-size:16px;border:0;border-bottom:1px solid #7F7F7F;padding:6px 2px;margin:6px 0 16px}
input:focus{outline:none;border-bottom:2px solid #1F40E6}button{font:700 16px Arial;color:#fff;background:#051C2C;border:0;padding:12px 22px;cursor:pointer}
.err{color:#E4536C;font-size:14px;margin:0 0 12px}</style></head><body><main><h1>Fund Tracker</h1>
${failed ? '<p class="err">That password did not work.</p>' : ""}<form method="post" action="/login">
<label for="pw">Password</label><input id="pw" name="password" type="password" autocomplete="current-password" autofocus required>
<button type="submit">Sign in</button></form></main></body></html>`,
  { status: failed ? 401 : 200, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });

export default {
  async fetch(req, env) {
    const url = new URL(req.url), p = url.pathname;
    if (p === "/login" && req.method === "POST") {
      const f = await req.formData().catch(() => null), pw = f && f.get("password");
      if (!pass(env) || !same(String(pw || "").trim(), pass(env))) {
        await new Promise(r => setTimeout(r, 800));
        return form(true);
      }
      const exp = String(Date.now() + DAYS * 864e5);
      const v = exp + "." + await hmac(pass(env), "ft:" + exp);
      return back("/", { "Set-Cookie": `${COOKIE}=${encodeURIComponent(v)}; Path=/; Max-Age=${DAYS * 86400}; HttpOnly; Secure; SameSite=Strict` });
    }
    if (p === "/logout") return back("/login", { "Set-Cookie": `${COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Strict` });
    if (!(await signedIn(req, env))) return p === "/login" ? form(false) : back("/login");
    if (p === "/login") return back("/");
    const r = await env.ASSETS.fetch(req), h = new Headers(r.headers);
    h.set("Cache-Control", "private, no-store");
    h.set("X-Robots-Tag", "noindex, nofollow");
    return new Response(r.body, { status: r.status, headers: h });
  },
};
