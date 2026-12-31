// Wisebyte website subscriptions: starts Stripe Checkout and opens the billing portal for the signed-in user.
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
    headers: { Authorization: `Bearer ${env("STRIPE_SECRET_KEY")}`, "Content-Type": "application/x-www-form-urlencoded", ...(idem ? { "Idempotency-Key": idem } : {}) },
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
const ready = () => ["STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "STRIPE_PRICE_MONTHLY", "STRIPE_PRICE_LIFETIME"].every((k) => env(k));
const SITE = "https://wisebyte.app/";

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: cors });
  if (req.method !== "POST") return json({ error: "Method not allowed" }, 405);
  const { action, plan } = await req.json().catch(() => ({}));
  if (action === "status") return json({ enabled: ready() });
  if (!ready()) return json({ error: "Website subscriptions aren't available yet" }, 503);
  const user = await whoIs(req);
  if (!user) return json({ error: "Not signed in" }, 401);
  try {
    let r = await row(user.id);
    if (action === "portal") {
      if (!r?.stripe_customer) return json({ error: "No website subscription on this account" }, 404);
      const s = await stripe("/billing_portal/sessions", { customer: r.stripe_customer, return_url: SITE });
      return json({ url: s.url });
    }
    if (action !== "checkout" || !["monthly", "lifetime"].includes(plan)) return json({ error: "Unknown request" }, 400);
    if (r?.lifetime) return json({ error: "This account already has Wisebyte Lifetime" }, 409);
    if (plan === "monthly" && r?.monthly_until && new Date(r.monthly_until) > new Date()) return json({ error: "This account is already subscribed" }, 409);
    if (!r?.stripe_customer) {
      const c = await stripe("/customers", { email: user.email, "metadata[user_id]": user.id }, "POST", `customer-${user.id}`);
      await save(user.id, { stripe_customer: c.id });
      r = await row(user.id);
    }
    const p: Record<string, string> = {
      customer: r.stripe_customer, client_reference_id: user.id,
      "metadata[user_id]": user.id, "metadata[plan]": plan,
      "line_items[0][quantity]": "1",
      "line_items[0][price]": env(plan === "monthly" ? "STRIPE_PRICE_MONTHLY" : "STRIPE_PRICE_LIFETIME"),
      success_url: SITE + "?subscribed=1", cancel_url: SITE,
    };
    if (plan === "monthly") {
      p.mode = "subscription"; p["subscription_data[metadata][user_id]"] = user.id;
      if (!r.trial_used) p["subscription_data[trial_period_days]"] = "7";
    } else {
      p.mode = "payment"; p["payment_intent_data[metadata][user_id]"] = user.id; p["payment_intent_data[metadata][plan]"] = "lifetime";
    }
    return json({ url: (await stripe("/checkout/sessions", p)).url });
  } catch (e) {
    console.error(String(e));
    return json({ error: "Something went wrong. You haven't been charged." }, 500);
  }
});
