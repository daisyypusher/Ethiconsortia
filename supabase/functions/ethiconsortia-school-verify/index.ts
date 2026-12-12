import { createClient } from "npm:@supabase/supabase-js@2";

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
  "Content-Type": "application/json; charset=utf-8",
  "Cache-Control": "no-store",
};

function json(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), { status, headers: corsHeaders });
}

function safeEqual(a: string, b: string): boolean {
  const encoder = new TextEncoder();
  const left = encoder.encode(a);
  const right = encoder.encode(b);
  let diff = left.length ^ right.length;
  const length = Math.max(left.length, right.length);
  for (let i = 0; i < length; i++) {
    diff |= (left[i] ?? 0) ^ (right[i] ?? 0);
  }
  return diff === 0;
}

function getDatabaseKey(): string {
  const secretKeys = Deno.env.get("SUPABASE_SECRET_KEYS");
  if (secretKeys) {
    try {
      const parsed = JSON.parse(secretKeys);
      if (typeof parsed.default === "string" && parsed.default) return parsed.default;
    } catch {
      // Fall back to the legacy server-only key below.
    }
  }
  return Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
}

const expectedToken = Deno.env.get("ETHICONSORTIA_API_TOKEN") ?? "";
const supabaseUrl = Deno.env.get("SUPABASE_URL") ?? "";
const databaseKey = getDatabaseKey();
const supabase = supabaseUrl && databaseKey
  ? createClient(supabaseUrl, databaseKey, {
      auth: { persistSession: false, autoRefreshToken: false },
    })
  : null;

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: corsHeaders });
  if (req.method !== "POST") return json({ error: "method_not_allowed" }, 405);
  if (!expectedToken || !supabase) return json({ error: "integration_not_configured" }, 503);

  const supplied = req.headers.get("authorization") ?? "";
  const match = supplied.match(/^Bearer +(.+)$/i);
  if (!match || !safeEqual(match[1], expectedToken)) return json({ error: "unauthorized" }, 401);

  let body: unknown;
  try {
    const raw = await req.text();
    if (raw.length > 4096) return json({ error: "request_too_large" }, 413);
    body = JSON.parse(raw);
  } catch {
    return json({ error: "invalid_json" }, 400);
  }

  if (!body || typeof body !== "object" || Array.isArray(body)) return json({ error: "invalid_request" }, 400);
  const identifier = (body as Record<string, unknown>).identifier;
  if (typeof identifier !== "string" || !identifier.trim() || identifier.length > 128) {
    return json({ error: "invalid_identifier" }, 400);
  }

  const value = identifier.trim();
  const path = new URL(req.url).pathname;
  const route = path.split("/").filter(Boolean).slice(-2).join("/");

  if (route === "students/verify") {
    const { data, error } = await supabase
      .from("ethiconsortia_demo_students")
      .select("student_no,full_name,enrollment_status")
      .eq("student_no", value)
      .maybeSingle();
    if (error) return json({ error: "student_lookup_unavailable" }, 503);
    if (!data) return json({ error: "record_not_found" }, 404);
    return json({ data: { student: data } });
  }

  if (route === "employees/verify") {
    const { data, error } = await supabase
      .from("ethiconsortia_demo_staff")
      .select("employee_no,full_name,role,is_active,department_id,department_name")
      .eq("employee_no", value)
      .maybeSingle();
    if (error) return json({ error: "employee_lookup_unavailable" }, 503);
    if (!data) return json({ error: "record_not_found" }, 404);
    return json({ data: { employee: data } });
  }

  return json({ error: "not_found" }, 404);
});
