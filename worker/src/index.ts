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
const HOURLY_LIMIT = 5;
const DAILY_LIMIT = 15;

function corsHeaders(origin: string, allowed: string): HeadersInit {
  const allowOrigin = origin === allowed ? origin : allowed;
  return {
    "Access-Control-Allow-Origin": allowOrigin,
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization",
    "Vary": "Origin",
  };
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

  if (hCount >= HOURLY_LIMIT) {
    return { allowed: false, retryAfter: (hourBucket + 1) * 3600 - now, reason: "Hourly PR limit reached" };
  }
  if (dCount >= DAILY_LIMIT) {
    return { allowed: false, retryAfter: (dayBucket + 1) * 86400 - now, reason: "Daily PR limit reached" };
  }

  await Promise.all([
    kv.put(hKey, String(hCount + 1), { expirationTtl: 3700 }),
    kv.put(dKey, String(dCount + 1), { expirationTtl: 90000 }),
  ]);
  return { allowed: true, retryAfter: 0, reason: "" };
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
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    throw new Error(`GitHub ${path} (${res.status}): ${data?.message ?? text}`);
  }
  return data;
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const origin = request.headers.get("Origin") ?? "";
    const headers = corsHeaders(origin, env.ALLOWED_ORIGIN);
    const url = new URL(request.url);

    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers });
    if (request.method !== "POST") return new Response("Method Not Allowed", { status: 405, headers });

    // CORS-safe Device Flow proxy (no client_secret used)
    if (url.pathname === "/device/code") {
      const res = await fetch("https://github.com/login/device/code", {
        method: "POST",
        headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ client_id: env.GITHUB_CLIENT_ID, scope: "public_repo" }),
      });
      return new Response(await res.text(), { status: res.status, headers: { ...headers, "Content-Type": "application/json" } });
    }

    if (url.pathname === "/device/token") {
      const { device_code } = (await request.json()) as { device_code?: string };
      if (!device_code) return Response.json({ error: "missing_device_code" }, { status: 400, headers });
      const res = await fetch("https://github.com/login/oauth/access_token", {
        method: "POST",
        headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({
          client_id: env.GITHUB_CLIENT_ID,
          device_code,
          grant_type: "urn:ietf:params:oauth:grant-type:device_code",
        }),
      });
      return new Response(await res.text(), { status: res.status, headers: { ...headers, "Content-Type": "application/json" } });
    }

    if (url.pathname !== "/pr") return new Response("Not Found", { status: 404, headers });

    const auth = request.headers.get("Authorization") ?? "";
    const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
    if (!token) return Response.json({ error: "Missing user token" }, { status: 401, headers });

    // Validate account via immutable numeric ID
    const user = await gh(token, "/user");
    const userId: number = user.id;
    const userLogin: string = user.login;

    const body = (await request.json()) as { slug?: string; title?: string; notes?: string; docx_base64?: string };
    const slug = (body.slug ?? "").toLowerCase().replace(/[^a-z0-9-]/g, "-").replace(/^-+|-+$/g, "");
    if (!slug || slug.length > 80 || !body.docx_base64 || !decodeDocx(body.docx_base64)) {
      return Response.json({ error: "Invalid slug or .docx payload" }, { status: 400, headers });
    }

    const quota = await consumeQuota(env.PR_LIMITS, userId);
    if (!quota.allowed) {
      return Response.json(
        { error: quota.reason, retry_after_seconds: quota.retryAfter },
        { status: 429, headers: { ...headers, "Retry-After": String(quota.retryAfter) } }
      );
    }

    // Fork phcrain/recipe-library into the user's account & wait for default branch
    await gh(token, `/repos/${env.TARGET_OWNER}/${env.TARGET_REPO}/forks`, { method: "POST" });

    let baseSha = "";
    for (let i = 0; i < 8; i++) {
      try {
        const ref = await gh(token, `/repos/${userLogin}/${env.TARGET_REPO}/git/ref/heads/${env.TARGET_BRANCH}`);
        baseSha = ref.object.sha;
        break;
      } catch {
        await new Promise((r) => setTimeout(r, 1500));
      }
    }
    if (!baseSha) return Response.json({ error: "Fork still initializing; try again" }, { status: 503, headers });

    const branch = `recipe/${slug}-${crypto.randomUUID().slice(0, 8)}`;
    await gh(token, `/repos/${userLogin}/${env.TARGET_REPO}/git/refs`, {
      method: "POST",
      body: JSON.stringify({ ref: `refs/heads/${branch}`, sha: baseSha }),
    });

    const cleanDir = env.TARGET_DIR.replace(/^\/+|\/+$/g, "");
    const filePath = `${cleanDir}/${slug}.docx`;
    await gh(token, `/repos/${userLogin}/${env.TARGET_REPO}/contents/${filePath}`, {
      method: "PUT",
      body: JSON.stringify({
        message: `Add recipe: ${body.title ?? slug}`,
        content: body.docx_base64,
        branch,
      }),
    });

    const pr = await gh(token, `/repos/${env.TARGET_OWNER}/${env.TARGET_REPO}/pulls`, {
      method: "POST",
      body: JSON.stringify({
        title: `Recipe: ${body.title ?? slug}`,
        body: body.notes ?? `Submitted via recipe-builder by @${userLogin}.`,
        head: `${userLogin}:${branch}`,
        base: env.TARGET_BRANCH,
      }),
    });

    return Response.json({ pr_url: pr.html_url, number: pr.number, path: filePath }, { status: 201, headers });
  },
};