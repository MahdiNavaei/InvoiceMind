export function sessionTokenFromRequest(request: Request): string | null {
  const cookieHeader = request.headers.get("cookie") || "";
  for (const part of cookieHeader.split(";")) {
    const separator = part.indexOf("=");
    if (separator < 0) continue;
    if (part.slice(0, separator).trim() === "invoicemind_session") {
      return decodeURIComponent(part.slice(separator + 1).trim());
    }
  }
  return null;
}
