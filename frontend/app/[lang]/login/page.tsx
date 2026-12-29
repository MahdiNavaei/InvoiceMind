import { LoginForm } from "@/components/login-form";
import { Lang } from "@/lib/i18n";

export default async function LoginPage({ params }: { params: Promise<{ lang: string }> }) {
  const { lang } = await params;
  return <LoginForm lang={lang === "fa" ? "fa" : "en"} />;
}
