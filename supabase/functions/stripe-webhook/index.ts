// Wisebyte website subscriptions: Stripe tells us about payments here. Every call is checked against the webhook signing secret.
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
async function signed(body: string, header: string) {
  const parts = header.split(",").map((x) => x.split("="));
  const t = parts.find(([k]) => k === "t")?.[1], sigs = parts.filter(([k]) => k === "v1").map(([, v]) => v);
  const secret = env("STRIPE_WEBHOOK_SECRET");
  if (!secret || !t || !sigs.length || Math.abs(Date.now() / 1000 - Number(t)) > 300) return false;
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`${t}.${body}`)));
  const want = [...mac].map((b) => b.toString(16).padStart(2, "0")).join("");
  return sigs.some((s) => { let d = s.length ^ want.length; for (let i = 0; i < want.length; i++) d |= (s.charCodeAt(i) || 0) ^ want.charCodeAt(i); return d === 0; });
}
const DAY = 86400;
/* always reads the subscription as it is now, so late or repeated events can't undo newer ones */
async function syncSubscription(id: string) {
  const s = await stripe(`/subscriptions/${id}`), userId = s.metadata?.user_id;
  if (!userId) return;
  const cur = await row(userId);
  /* an old, finished subscription must not switch off a newer one */
  if (cur?.stripe_subscription && cur.stripe_subscription !== s.id && !["active", "trialing", "past_due"].includes(s.status)) return;
  const item = s.items?.data?.[0] ?? {}, end = s.current_period_end ?? item.current_period_end, start = s.current_period_start ?? item.current_period_start;
  const until = ["active", "trialing"].includes(s.status) ? end + DAY : s.status === "past_due" ? start + 7 * DAY : Math.min(s.ended_at ?? Date.now() / 1000, Date.now() / 1000);
  await save(userId, { stripe_subscription: s.id, monthly_status: s.status, monthly_until: new Date(until * 1000).toISOString(), ...(s.trial_start ? { trial_used: true } : {}) });
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return json({ error: "Method not allowed" }, 405);
  const body = await req.text();
  if (!(await signed(body, req.headers.get("stripe-signature") ?? ""))) return json({ error: "Bad signature" }, 400);
  const ev = JSON.parse(body), o = ev.data.object;
  try {
    if (ev.type.startsWith("customer.subscription.")) await syncSubscription(o.id);
    else if (ev.type === "checkout.session.completed" || ev.type === "checkout.session.async_payment_succeeded") {
      if (o.mode === "subscription" && o.subscription) await syncSubscription(o.subscription);
      else if (o.mode === "payment" && o.payment_status === "paid" && o.metadata?.plan === "lifetime" && o.metadata?.user_id) {
        await save(o.metadata.user_id, { lifetime: true });
        /* Lifetime replaces the website's monthly plan, so nobody pays twice */
        const r = await row(o.metadata.user_id);
        if (r?.stripe_subscription && ["active", "trialing", "past_due"].includes(r.monthly_status)) await stripe(`/subscriptions/${r.stripe_subscription}`, undefined, "DELETE");
      }
    } else if (ev.type === "charge.refunded" && o.refunded && o.metadata?.plan === "lifetime" && o.metadata?.user_id) await save(o.metadata.user_id, { lifetime: false });
    return json({ received: true });
  } catch (e) {
    console.error(ev.type, String(e));
    return json({ error: "Try again" }, 500); // Stripe retries
  }
});
