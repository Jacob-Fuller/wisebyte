// Wisebyte: permanently delete the signed-in user's account (and, by cascade, their progress backup and website subscription record).
const env = (k: string) => Deno.env.get(k) ?? "";
const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, apikey, content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { ...cors, "Content-Type": "application/json" } });

async function stripe(path: string, params?: Record<string, string>, method = params ? "POST" : "GET", idem?: string) {
  const r = await fetch("https://api.stripe.com/v1" + path, {
    method,
    headers: { Authorization: `Bearer ${env("STRIPE_SECRET_KEY")}`, "Content-Type": "application/x-www-form-urlencoded", "Stripe-Version": "2026-04-22.dahlia", ...(idem ? { "Idempotency-Key": idem } : {}) },
    body: params ? new URLSearchParams(params).toString() : undefined,
  });
  const j = await r.json();
  if (!r.ok) throw new Error(`Stripe ${path}: ${j?.error?.code ?? r.status}`);
  return j;
}
/* the database, as the server (bypasses row-level security, so always filter by user) */
async function db(query: string, method = "GET", body?: unknown) {
  const key = env("SUPABASE_SERVICE_ROLE_KEY");
  const r = await fetch(`${env("SUPABASE_URL")}/rest/v1/entitlements${query}`, {
    method,
    headers: { apikey: key, Authorization: `Bearer ${key}`, "Content-Type": "application/json", Prefer: "resolution=merge-duplicates,return=representation" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) throw new Error(`Database ${method}: ${r.status}`);
  return r.json();
}
const row = async (userId: string) => (await db(`?user_id=eq.${encodeURIComponent(userId)}`))[0] ?? null;
const save = (userId: string, patch: Record<string, unknown>) =>
  db("?on_conflict=user_id", "POST", { user_id: userId, ...patch, updated_at: new Date().toISOString() });
/* who is asking, from their own access token and never from the request body */
async function whoIs(req: Request) {
  const auth = req.headers.get("Authorization") ?? "";
  if (!auth.startsWith("Bearer ")) return null;
  const r = await fetch(`${env("SUPABASE_URL")}/auth/v1/user`, { headers: { apikey: env("SUPABASE_ANON_KEY"), Authorization: auth } });
  if (!r.ok) return null;
  const u = await r.json();
  return u?.id ? u : null;
}
Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  if (req.method !== "POST") return json({ error: "Method not allowed" }, 405);
  const user = await whoIs(req);
  if (!user) return json({ error: "Not signed in" }, 401);

  // Stop a website subscription first, so nobody is charged for an account that no longer exists
  if (env("STRIPE_SECRET_KEY")) {
    try {
      const r = await row(user.id);
      if (r?.stripe_subscription && ["active", "trialing", "past_due", "unpaid"].includes(r.monthly_status)) await stripe(`/subscriptions/${r.stripe_subscription}`, undefined, "DELETE");
    } catch (e) {
      console.error(String(e));
      return json({ error: "Couldn't cancel the subscription, so the account wasn't deleted" }, 500);
    }
  }
  const service = env("SUPABASE_SERVICE_ROLE_KEY");
  const del = await fetch(`${env("SUPABASE_URL")}/auth/v1/admin/users/${user.id}`, { method: "DELETE", headers: { apikey: service, Authorization: `Bearer ${service}` } });
  if (!del.ok) return json({ error: "Couldn't delete the account" }, 500);
  return json({ ok: true });
});
