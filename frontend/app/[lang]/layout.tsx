import { ReactNode } from "react";
import { AppShell } from "@/components/app-shell";
import { Lang } from "@/lib/i18n";
import { fetchCurrentUser } from "@/lib/api";
import { headers } from "next/headers";
import { redirect } from "next/navigation";

export default async function LangLayout({
  children,
  params
}: {
  children: ReactNode;
  params: Promise<{ lang: string }>;
}) {
  const { lang } = await params;
  const safeLang: Lang = lang === "fa" ? "fa" : "en";
  const requestPath = (await headers()).get("x-invoicemind-path") || "";
  if (requestPath.endsWith("/login")) return children;
  const user = await fetchCurrentUser();
  if (!user) redirect(`/${safeLang}/login`);
  return <AppShell lang={safeLang}>{children}</AppShell>;
}
