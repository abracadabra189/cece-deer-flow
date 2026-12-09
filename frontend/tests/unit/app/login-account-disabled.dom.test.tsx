import { afterEach, beforeEach, expect, test, rs } from "@rstest/core";
import { cleanup, render, screen, waitFor } from "@testing-library/react";

import LoginPage from "@/app/(auth)/login/page";
import type * as AuthProviderModule from "@/core/auth/AuthProvider";
import { AuthDisabledContext, useAuth } from "@/core/auth/AuthProvider";

const navigation = rs.hoisted(() => ({ search: "", replace: rs.fn() }));
rs.mock("next/navigation", () => ({
  useRouter: () => ({ replace: navigation.replace }),
  useSearchParams: () => new URLSearchParams(navigation.search),
}));
rs.mock("@/core/auth/AuthProvider", () => ({
  ...(rs.requireActual<typeof AuthProviderModule>(
    "@/core/auth/AuthProvider",
  ) as object),
  useAuth: rs.fn(),
}));
beforeEach(() => {
  rs.mocked(useAuth).mockReturnValue({ isAuthenticated: false } as ReturnType<
    typeof useAuth
  >);
});
afterEach(() => {
  cleanup();
  rs.clearAllMocks();
  navigation.search = "";
});

test("login is an external entry notice without local sign-in or registration", () => {
  const { container } = render(<LoginPage />);
  expect(
    screen.getByRole("heading", { name: "请从业务系统进入" }),
  ).toBeTruthy();
  expect(container.querySelector("form,input,button")).toBeNull();
  expect(
    screen.getByText(
      "本页面不提供账号密码登录。请返回业务系统，通过 CeCeMate 入口进入。",
    ),
  ).toBeTruthy();
  expect(screen.getByText(/刷新此页面不会重新获取登录凭证/)).toBeTruthy();
  expect(container.textContent).not.toMatch(/\?{2,}|\uFFFD/);
  expect(navigation.replace).not.toHaveBeenCalled();
});
test("an expired session explains re-entry without redirecting to next", () => {
  navigation.search = "?next=%2Fworkspace";
  render(<LoginPage />);
  expect(
    screen.getByRole("heading", { name: "需要重新进入 CeCeMate" }),
  ).toBeTruthy();
  expect(navigation.replace).not.toHaveBeenCalled();
});
test("failed external login explains the one-time credential failure", () => {
  navigation.search = "?error=external_login_failed";
  render(<LoginPage />);
  expect(screen.getByRole("heading", { name: "本次登录未成功" })).toBeTruthy();
});
test("a direct visit with a suspended session states the reason", () => {
  render(
    <AuthDisabledContext.Provider value={true}>
      <LoginPage />
    </AuthDisabledContext.Provider>,
  );
  expect(
    screen.getByRole("heading", { name: "当前账号暂不可用" }),
  ).toBeTruthy();
});
test("account_disabled in the URL states the reason", () => {
  navigation.search = "?error=account_disabled";
  render(<LoginPage />);
  expect(
    screen.getByRole("heading", { name: "当前账号暂不可用" }),
  ).toBeTruthy();
});
test.each(["__proto__", "constructor", "%3Cscript%3E"])(
  "untrusted error %s is not rendered",
  (code) => {
    navigation.search = `?error=${code}`;
    render(<LoginPage />);
    expect(
      screen.getByRole("heading", { name: "本次登录未成功" }),
    ).toBeTruthy();
    expect(screen.queryByText(decodeURIComponent(code))).toBeNull();
  },
);
test("an authenticated visit preserves safe next-path navigation", async () => {
  rs.mocked(useAuth).mockReturnValue({ isAuthenticated: true } as ReturnType<
    typeof useAuth
  >);
  navigation.search = "?next=%2Fworkspace%2Fchats%2Fthread-1";
  render(<LoginPage />);
  await waitFor(() =>
    expect(navigation.replace).toHaveBeenCalledWith(
      "/workspace/chats/thread-1",
    ),
  );
});
test("authenticated visitors cannot be redirected to an external next URL", async () => {
  rs.mocked(useAuth).mockReturnValue({ isAuthenticated: true } as ReturnType<
    typeof useAuth
  >);
  navigation.search = "?next=https%3A%2F%2Fevil.example";
  render(<LoginPage />);
  await waitFor(() =>
    expect(navigation.replace).toHaveBeenCalledWith("/workspace"),
  );
});
