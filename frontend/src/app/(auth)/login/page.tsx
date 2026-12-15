"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useContext, useEffect } from "react";

import { AuthDisabledContext, useAuth } from "@/core/auth/AuthProvider";
import { resolveAuthNextPath } from "@/core/auth/next-path";

export default function LoginPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { isAuthenticated } = useAuth();
  const accountDisabled = useContext(AuthDisabledContext);
  const error = searchParams.get("error");
  const nextPath = resolveAuthNextPath(searchParams.get("next"));

  // Only authenticated visitors resume a validated local destination.
  // Unauthenticated visitors stay here to avoid a workspace/login loop.
  useEffect(() => {
    if (isAuthenticated && !accountDisabled && !error) router.replace(nextPath);
  }, [isAuthenticated, accountDisabled, error, nextPath, router]);

  let title = "请从业务系统进入";
  let description =
    "本页面不提供账号密码登录。请返回业务系统，通过 CeCeMate 入口进入。";
  if (accountDisabled || error === "account_disabled") {
    title = "当前账号暂不可用";
    description =
      "当前账号无法访问 CeCeMate，请联系业务系统管理员确认账号状态。";
  } else if (error) {
    title = "本次登录未成功";
    description =
      "登录凭证可能已失效或已使用。请返回业务系统，通过 CeCeMate 入口重新进入。";
  } else if (searchParams.has("next")) {
    title = "需要重新进入 CeCeMate";
    description =
      "当前尚未登录或会话已失效。请返回业务系统，通过 CeCeMate 入口重新进入。";
  }

  return (
    <main
      className="grid min-h-svh place-items-center bg-[#f5f7fb] p-6 text-[#202c42]"
      aria-labelledby="external-entry-title"
    >
      <section className="w-full max-w-[520px] rounded-[20px] border border-[#e4e9f3] bg-white px-7 py-10 sm:px-10">
        <p className="mb-9 text-xl font-bold tracking-wide text-[#4660f5]">
          CeCeMate
        </p>
        <div
          aria-hidden="true"
          className="mb-5 h-[3px] w-8 rounded bg-[#4660f5]"
        />
        <h1
          id="external-entry-title"
          className="mb-4 text-2xl leading-snug font-semibold"
        >
          {title}
        </h1>
        <p className="text-[15px] leading-8 text-[#59677e]">{description}</p>
        <p className="mt-7 border-t border-[#edf0f6] pt-5 text-sm leading-7 text-[#7b879a]">
          若当前页面嵌在业务系统中，请使用外层页面的 CeCeMate
          入口重新打开。刷新此页面不会重新获取登录凭证。
        </p>
      </section>
    </main>
  );
}
