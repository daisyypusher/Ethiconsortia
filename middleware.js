import { next } from "@vercel/functions";

export const config = {
  matcher: ["/api/:path*"],
};

export default function middleware(request) {
  const secret = process.env.API_PROXY_SECRET;
  if (!secret) {
    return new Response(
      JSON.stringify({ detail: "The API gateway is not configured." }),
      {
        status: 503,
        headers: {
          "content-type": "application/json; charset=utf-8",
          "cache-control": "no-store",
        },
      },
    );
  }

  // Never trust a credential supplied by the browser; replace it at the edge.
  const headers = new Headers(request.headers);
  headers.delete("x-ethiconsortia-proxy-token");
  headers.set("x-ethiconsortia-proxy-token", secret);

  // The body is intentionally skipped by Routing Middleware and continues
  // untouched to the existing external rewrite, including large media uploads.
  return next({ request: { headers } });
}
