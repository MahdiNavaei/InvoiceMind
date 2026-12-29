import { NextRequest, NextResponse } from "next/server";

export function proxy(request: NextRequest) {
  const pathname = request.nextUrl.pathname;
  const language = pathname.split("/")[1] === "fa" ? "fa" : "en";
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-invoicemind-path", pathname);
  if (!pathname.endsWith("/login") && !request.cookies.get("invoicemind_session")?.value) {
    return NextResponse.redirect(new URL(`/${language}/login`, request.url));
  }
  return NextResponse.next({ request: { headers: requestHeaders } });
}

export const config = { matcher: ["/en/:path*", "/fa/:path*"] };
