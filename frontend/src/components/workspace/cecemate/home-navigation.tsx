"use client";

import Image from "next/image";
import Link from "next/link";
import {
  type ComponentProps,
  type MouseEvent,
  useEffect,
  useRef,
  useState,
} from "react";
import { toast } from "sonner";

import { SidebarContent, useSidebar } from "@/components/ui/sidebar";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { requestMCPLoginUrl } from "@/core/mcp/api";
import { cn } from "@/lib/utils";

import { RecentChatList } from "../recent-chat-list";
import { useSettingsDialog } from "../settings";
import { useWorkspaceSidebarExpanded } from "../workspace-sidebar-frame";

const assets = "/images/cecemate-home/";
const iconAnimationDurationMs = 1000;
const mcpWorkspacePath = "/workspace/mcp";
const mcpNavigationMessage = {
  source: "cecemate",
  type: "cecemate:navigate",
  target: "mcp-service",
} as const;

function getParentOrigin() {
  try {
    return window.parent.location.origin;
  } catch {
    if (!document.referrer) return null;
    try {
      const origin = new URL(document.referrer).origin;
      return origin === "null" ? null : origin;
    } catch {
      return null;
    }
  }
}

function HomeNavigationLink({
  children,
  icon,
  iconSize = 16,
  ...props
}: ComponentProps<typeof Link> & { icon: string; iconSize?: number }) {
  const [hovered, setHovered] = useState(false);
  const [animationUrl, setAnimationUrl] = useState<string>();
  const [animationReady, setAnimationReady] = useState(false);
  const finishTimer = useRef<number>(undefined);

  useEffect(() => {
    if (!hovered) return;
    const controller = new AbortController();
    let playbackUrl: string | undefined;

    void fetch(`${assets}${icon}.apng`, {
      cache: "force-cache",
      signal: controller.signal,
    })
      .then((response) => {
        if (!response.ok)
          throw new Error("Unable to load navigation icon animation");
        return response.blob();
      })
      .then((blob) => {
        if (controller.signal.aborted) return;
        playbackUrl = URL.createObjectURL(blob);
        setAnimationUrl(playbackUrl);
      })
      .catch(() => undefined);

    return () => {
      controller.abort();
      window.clearTimeout(finishTimer.current);
      if (playbackUrl) URL.revokeObjectURL(playbackUrl);
    };
  }, [hovered, icon]);

  const showStaticIcon = () => {
    setAnimationReady(false);
    setAnimationUrl(undefined);
  };

  return (
    <Link
      {...props}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => {
        setHovered(false);
        showStaticIcon();
      }}
    >
      <span aria-hidden="true" className="home-nav-icon-shell">
        <span className="relative block">
          <Image
            alt=""
            className={animationReady ? "invisible" : undefined}
            height={iconSize}
            src={`${assets}${icon}.png`}
            unoptimized
            width={iconSize}
          />
          {animationUrl && (
            <Image
              alt=""
              className={cn("absolute inset-0", !animationReady && "opacity-0")}
              height={iconSize}
              onError={showStaticIcon}
              onLoad={() => {
                setAnimationReady(true);
                finishTimer.current = window.setTimeout(
                  showStaticIcon,
                  iconAnimationDurationMs,
                );
              }}
              src={animationUrl}
              unoptimized
              width={iconSize}
            />
          )}
        </span>
      </span>
      {children}
    </Link>
  );
}

export function HomeNavigation() {
  const expanded = useWorkspaceSidebarExpanded();
  const { openSettings } = useSettingsDialog();
  const { isMobile, setOpenMobile } = useSidebar();
  const mcpLoginPending = useRef(false);
  const closeDrawer = () => {
    if (isMobile) setOpenMobile(false);
  };
  const handleMcpNavigation = (event: MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    closeDrawer();
    if (mcpLoginPending.current) return;

    const embedded = window.parent !== window;
    const parentOrigin = embedded ? getParentOrigin() : null;
    if (embedded && !parentOrigin) {
      toast.error("无法确认父页面来源，请稍后重试");
      return;
    }

    // Open the tab during the click event so browsers do not block it after
    // the asynchronous login request completes.
    const standaloneTab = embedded
      ? null
      : window.open("about:blank", "_blank");
    if (!embedded && !standaloneTab) {
      toast.error("新标签页被浏览器拦截，请允许弹出窗口后重试");
      return;
    }
    if (standaloneTab) standaloneTab.opener = null;

    mcpLoginPending.current = true;
    void requestMCPLoginUrl()
      .then((url) => {
        if (embedded) {
          if (!parentOrigin) return;
          window.parent.postMessage(
            { ...mcpNavigationMessage, path: url },
            parentOrigin,
          );
          return;
        }
        standaloneTab?.location.replace(url);
      })
      .catch((error: unknown) => {
        standaloneTab?.close();
        toast.error(
          error instanceof Error
            ? error.message
            : "MCP 平台登录失败，请稍后重试",
        );
      })
      .finally(() => {
        mcpLoginPending.current = false;
      });
  };
  return (
    <nav className="home-nav" data-expanded={expanded} aria-label="任务导航">
      <HomeNavigationLink
        className="home-new-task"
        href="/workspace/chats/new"
        aria-label="开启新任务"
        title="开启新任务"
        onClick={closeDrawer}
        icon="new-task-icon"
        iconSize={20}
      >
        {expanded && (
          <Image
            src={assets + "new-task-label.svg"}
            alt=""
            width={80}
            height={22}
          />
        )}
      </HomeNavigationLink>
      {[
        { label: "技能", path: "/workspace/skills", icon: "nav-skills" },
        { label: "MCP服务", path: mcpWorkspacePath, icon: "nav-mcp" },
      ].map(({ label, path, icon }) => {
        const navigationLink = (
          <HomeNavigationLink
            className="home-nav-link"
            href={path}
            aria-label={label}
            icon={icon}
            onClick={
              path === mcpWorkspacePath ? handleMcpNavigation : closeDrawer
            }
          >
            {expanded && label}
          </HomeNavigationLink>
        );
        return (
          <Tooltip key={path} open={expanded ? false : undefined}>
            <TooltipTrigger asChild>{navigationLink}</TooltipTrigger>
            {!expanded && (
              <TooltipContent
                className="home-nav-tooltip"
                side="right"
                sideOffset={8}
              >
                {label}
              </TooltipContent>
            )}
          </Tooltip>
        );
      })}
      {expanded && (
        <SidebarContent className="min-h-0 gap-0 overflow-y-auto">
          <RecentChatList home />
        </SidebarContent>
      )}
      <div className="home-nav-footer-actions">
        <Tooltip open={expanded ? false : undefined}>
          <TooltipTrigger asChild>
            <button
              aria-label="任务偏好设置"
              className="home-nav-footer-action home-nav-footer-action-preferences"
              onClick={() => {
                closeDrawer();
                openSettings("memory", { memoryOnly: true });
              }}
              type="button"
            >
              <Image
                alt=""
                aria-hidden="true"
                className="home-nav-footer-image"
                height={144}
                src={`${assets}home-preferences.png`}
                unoptimized
                width={720}
              />
              <span aria-hidden="true" className="home-nav-footer-compact" />
            </button>
          </TooltipTrigger>
          {!expanded && (
            <TooltipContent
              className="home-nav-tooltip"
              side="right"
              sideOffset={8}
            >
              任务偏好设置
            </TooltipContent>
          )}
        </Tooltip>
      </div>
    </nav>
  );
}
