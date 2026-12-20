export interface Env {
  PR_LIMITS: KVNamespace;
  ALLOWED_ORIGIN: string;
  TARGET_OWNER: string;
  TARGET_REPO: string;
  TARGET_BRANCH: string;
  TARGET_DIR: string;
  GITHUB_CLIENT_ID: string;
}

const MAX_BYTES = 5 * 1024 * 1024;
const MAX_BODY_BYTES = MAX_BYTES * 2; // base64 is ~4/3 larger than the file; headroom for JSON
const HOURLY_LIMIT = 5;
const DAILY_LIMIT = 15;
const MAX_TITLE = 120;
const MAX_NOTES = 2000;

/** An error that should reach the browser as a JSON body with a real status. */
class HttpError extends Error {
  constructor(
    public status: number,
    message: string,
    public extra: Record<string, unknown> = {},
    public ghStatus?: number
  ) {
    super(message);
  }
}

function corsHeaders(allowed: string): HeadersInit {
  return {
    "Access-Control-Allow-Origin": allowed,
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization",
    Vary: "Origin",
  };
}

async function readJson<T>(request: Request): Promise<T> {
  const len = Number(request.headers.get("Content-Length") ?? "0");
  if (len > MAX_BODY_BYTES) throw new HttpError(413, "Request too large");
  try {
    return (await request.json()) as T;
  } catch {
    throw new HttpError(400, "Request body must be valid JSON");
  }
}

function decodeDocx(b64: string): Uint8Array | null {
  let bin: string;
  try {
    bin = atob(b64);
  } catch {
    return null;
  }
  if (!bin.length || bin.length > MAX_BYTES) return null;
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  // OOXML .docx starts with ZIP magic bytes "PK"
  if (bytes[0] !== 0x50 || bytes[1] !== 0x4b) return null;
  return bytes;
}

async function consumeQuota(kv: KVNamespace, userId: number) {
  const now = Math.floor(Date.now() / 1000);
  const hourBucket = Math.floor(now / 3600);
  const dayBucket = Math.floor(now / 86400);
  const hKey = `pr:h:${userId}:${hourBucket}`;
  const dKey = `pr:d:${userId}:${dayBucket}`;

  const hCount = Number((await kv.get(hKey)) ?? "0");
  const dCount = Number((await kv.get(dKey)) ?? "0");

  // Hands back the slot when the PR doesn't get created, so a failed attempt
  // doesn't eat the user's hourly allowance. KV isn't atomic, so these limits
  // are best-effort; use a Durable Object if they ever need to be exact.
  const release = async () => {
    const [h, d] = await Promise.all([kv.get(hKey), kv.get(dKey)]);
    await Promise.all([
      kv.put(hKey, String(Math.max(0, Number(h ?? "0") - 1)), { expirationTtl: 3700 }),
      kv.put(dKey, String(Math.max(0, Number(d ?? "0") - 1)), { expirationTtl: 90000 }),
    ]);
  };

  if (hCount >= HOURLY_LIMIT) {
    return { allowed: false, retryAfter: (hourBucket + 1) * 3600 - now, reason: "Hourly PR limit reached", release };
  }
  if (dCount >= DAILY_LIMIT) {
    return { allowed: false, retryAfter: (dayBucket + 1) * 86400 - now, reason: "Daily PR limit reached", release };
  }

  await Promise.all([
    kv.put(hKey, String(hCount + 1), { expirationTtl: 3700 }),
    kv.put(dKey, String(dCount + 1), { expirationTtl: 90000 }),
  ]);
  return { allowed: true, retryAfter: 0, reason: "", release };
}

async function gh(token: string, path: string, init: RequestInit = {}) {
  const res = await fetch(`https://api.github.com${path}`, {
    ...init,
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "recipe-builder-relay",
      ...(init.headers ?? {}),
    },
  });
  const text = await res.text();
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const msg = data?.message ?? text.slice(0, 200);
    // A rejected token must reach the client as 401 so it can ask the user to reconnect.
    const status = res.status === 401 ? 401 : 502;
    throw new HttpError(status, `GitHub ${path} (${res.status}): ${msg}`, {}, res.status);
  }
  return data;
}

/** Pass GitHub's answer through, but turn a non-JSON error page into a JSON error the client can show. */
async function relayGitHub(res: Response, headers: HeadersInit): Promise<Response> {
  const text = await res.text();
  try {
    JSON.parse(text);
    return new Response(text, { status: res.status, headers: { ...headers, "Content-Type": "application/json" } });
  } catch {
    return Response.json(
      { error: "github_error", error_description: `GitHub answered HTTP ${res.status}: ${text.slice(0, 120)}` },
      { status: res.status, headers }
    );
  }
}

async function route(request: Request, env: Env, headers: HeadersInit): Promise<Response> {
  const url = new URL(request.url);

  if (request.method === "OPTIONS") return new Response(null, { status: 204, headers });
  if (request.method !== "POST") return new Response("Method Not Allowed", { status: 405, headers });

  // Browsers always send Origin on cross-origin POSTs. This stops other websites from
  // using the relay; it can't stop a script that fakes the header, so rate-limit by IP too.
  if (request.headers.get("Origin") !== env.ALLOWED_ORIGIN) {
    throw new HttpError(403, "Origin not allowed");
  }

  // CORS-safe Device Flow proxy (no client_secret used)
  if (url.pathname === "/device/code") {
    const res = await fetch("https://github.com/login/device/code", {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ client_id: env.GITHUB_CLIENT_ID, scope: "public_repo" }),
    });
    return relayGitHub(res, headers);
  }

  if (url.pathname === "/device/token") {
    const { device_code } = await readJson<{ device_code?: string }>(request);
    if (!device_code) throw new HttpError(400, "Missing device code", { error_code: "missing_device_code" });
    const res = await fetch("https://github.com/login/oauth/access_token", {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        client_id: env.GITHUB_CLIENT_ID,
        device_code,
        grant_type: "urn:ietf:params:oauth:grant-type:device_code",
      }),
    });
    return relayGitHub(res, headers);
  }

  if (url.pathname !== "/pr") return new Response("Not Found", { status: 404, headers });

  const auth = request.headers.get("Authorization") ?? "";
  const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
  if (!token) throw new HttpError(401, "Missing user token");

  // Validate account via immutable numeric ID
  const user = await gh(token, "/user");
  const userId: number = user.id;
  const userLogin: string = user.login;

  const body = await readJson<{ slug?: string; title?: string; notes?: string; docx_base64?: string }>(request);
  const slug = (body.slug ?? "").toLowerCase().replace(/[^a-z0-9-]/g, "-").replace(/^-+|-+$/g, "");
  if (!slug || slug.length > 80 || !body.docx_base64 || !decodeDocx(body.docx_base64)) {
    throw new HttpError(400, "Invalid slug or .docx payload");
  }
  const title = (body.title ?? slug).slice(0, MAX_TITLE);
  const notes = body.notes?.slice(0, MAX_NOTES);

  const quota = await consumeQuota(env.PR_LIMITS, userId);
  if (!quota.allowed) {
    throw new HttpError(429, quota.reason, { retry_after_seconds: quota.retryAfter });
  }

  let created = false;
  try {
    // Fork phcrain/recipe-library into the user's account & wait for default branch
    await gh(token, `/repos/${env.TARGET_OWNER}/${env.TARGET_REPO}/forks`, { method: "POST" });

    let baseSha = "";
    for (let i = 0; i < 8; i++) {
      try {
        const ref = await gh(token, `/repos/${userLogin}/${env.TARGET_REPO}/git/ref/heads/${env.TARGET_BRANCH}`);
        baseSha = ref.object.sha;
        break;
      } catch (e) {
        if (e instanceof HttpError && e.status === 401) throw e;
        await new Promise((r) => setTimeout(r, 1500));
      }
    }
    if (!baseSha) throw new HttpError(503, "Fork still initializing; try again");

    const branch = `recipe/${slug}-${crypto.randomUUID().slice(0, 8)}`;
    await gh(token, `/repos/${userLogin}/${env.TARGET_REPO}/git/refs`, {
      method: "POST",
      body: JSON.stringify({ ref: `refs/heads/${branch}`, sha: baseSha }),
    });

    const cleanDir = env.TARGET_DIR.replace(/^\/+|\/+$/g, "");
    const filePath = `${cleanDir}/${slug}.docx`;
    try {
      await gh(token, `/repos/${userLogin}/${env.TARGET_REPO}/contents/${filePath}`, {
        method: "PUT",
        body: JSON.stringify({
          message: `Add recipe: ${title}`,
          content: body.docx_base64,
          branch,
        }),
      });
    } catch (e) {
      // PUT without a sha fails with 422 when the file already exists
      if (e instanceof HttpError && e.ghStatus === 422) {
        throw new HttpError(409, "A recipe with that file name already exists. Change the file name and try again.");
      }
      throw e;
    }

    const pr = await gh(token, `/repos/${env.TARGET_OWNER}/${env.TARGET_REPO}/pulls`, {
      method: "POST",
      body: JSON.stringify({
        title: `Recipe: ${title}`,
        body: notes || `Submitted via recipe-builder by @${userLogin}.`,
        head: `${userLogin}:${branch}`,
        base: env.TARGET_BRANCH,
      }),
    });

    created = true;
    return Response.json({ pr_url: pr.html_url, number: pr.number, path: filePath }, { status: 201, headers });
  } finally {
    if (!created) await quota.release().catch(() => {});
  }
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const headers = corsHeaders(env.ALLOWED_ORIGIN);
    try {
      return await route(request, env, headers);
    } catch (e) {
      // Always answer with JSON + CORS headers, otherwise the browser only sees an opaque network error.
      if (e instanceof HttpError) {
        const extra: Record<string, unknown> = { ...e.extra };
        const out: HeadersInit =
          e.status === 429 && typeof extra.retry_after_seconds === "number"
            ? { ...headers, "Retry-After": String(extra.retry_after_seconds) }
            : headers;
        return Response.json({ error: e.message, ...extra }, { status: e.status, headers: out });
      }
      console.error(e);
      return Response.json({ error: "Unexpected relay error" }, { status: 500, headers });
    }
  },
};
