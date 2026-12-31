"use client";

import Image from "next/image";
import Link from "next/link";
import {
  type ComponentProps,
  type MouseEvent,
  useEffect,
  useLayoutEffect,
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
import {
  getCeceMateParentOrigin,
  postCeceMateParentMessage,
} from "@/core/cecemate-parent";
import { requestMCPLoginUrl } from "@/core/mcp/api";
import { cn } from "@/lib/utils";

import { RecentChatList, WorkspaceSearchButton } from "../recent-chat-list";
import { useSettingsDialog } from "../settings";
import { useWorkspaceSidebarExpanded } from "../workspace-sidebar-frame";

const assets = "/images/cecemate-home/";
const iconAnimationDurationMs = 1000;
const sidebarExpansionDurationMs = 200;
const sidebarCollapseLabelDurationMs = 80;
const mcpWorkspacePath = "/workspace/mcp";

type HomeNavigationPhase =
  | "collapsed"
  | "collapsing"
  | "expanded"
  | "expanding";

function AnimatedNavigationIcon({
  active,
  className,
  icon,
  size,
}: {
  active: boolean;
  className?: string;
  icon: string;
  size: number;
}) {
  const [animationUrl, setAnimationUrl] = useState<string>();
  const [animationReady, setAnimationReady] = useState(false);
  const finishTimer = useRef<number>(undefined);

  const showStaticIcon = () => {
    setAnimationReady(false);
    setAnimationUrl(undefined);
  };

  useEffect(() => {
    if (!active) return;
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
  }, [active, icon]);

  return (
    <span
      aria-hidden="true"
      className={cn("relative block shrink-0", className)}
    >
      <Image
        alt=""
        className={animationReady ? "invisible" : undefined}
        height={size}
        src={`${assets}${icon}.png`}
        unoptimized
        width={size}
      />
      {animationUrl && (
        <Image
          alt=""
          className={cn("absolute inset-0", !animationReady && "opacity-0")}
          height={size}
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
          width={size}
        />
      )}
    </span>
  );
}

function HomeNavigationLink({
  children,
  icon,
  iconSize = 16,
  ...props
}: ComponentProps<typeof Link> & { icon: string; iconSize?: number }) {
  const [hovered, setHovered] = useState(false);

  return (
    <Link
      {...props}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <span aria-hidden="true" className="home-nav-icon-shell">
        <AnimatedNavigationIcon
          key={hovered ? "animated" : "static"}
          active={hovered}
          icon={icon}
          size={iconSize}
        />
      </span>
      {children}
    </Link>
  );
}

export function HomeNavigation() {
  const expanded = useWorkspaceSidebarExpanded();
  const { openSettings } = useSettingsDialog();
  const { isMobile, setOpenMobile } = useSidebar();
  const [phase, setPhase] = useState<HomeNavigationPhase>(() =>
    expanded ? "expanded" : "collapsed",
  );
  const [showExpandedContent, setShowExpandedContent] = useState(expanded);
  const [preferencesHovered, setPreferencesHovered] = useState(false);
  const previousExpanded = useRef(expanded);
  const mcpLoginPending = useRef(false);

  useLayoutEffect(() => {
    if (previousExpanded.current === expanded) return;
    previousExpanded.current = expanded;

    if (expanded) {
      setPhase("expanding");
      setShowExpandedContent(false);
      const timer = window.setTimeout(() => {
        setPhase("expanded");
        setShowExpandedContent(true);
      }, sidebarExpansionDurationMs);
      return () => window.clearTimeout(timer);
    }

    setPhase("collapsing");
    const timer = window.setTimeout(() => {
      setShowExpandedContent(false);
      setPhase("collapsed");
    }, sidebarCollapseLabelDurationMs);
    return () => window.clearTimeout(timer);
  }, [expanded]);

  const layoutExpanded = expanded || showExpandedContent;
  const closeDrawer = () => {
    if (isMobile) setOpenMobile(false);
  };
  const handleMcpNavigation = (event: MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault();
    closeDrawer();
    if (mcpLoginPending.current) return;

    const embedded = window.parent !== window;
    const parentOrigin = embedded ? getCeceMateParentOrigin() : null;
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
          postCeceMateParentMessage({
            type: "cecemate:navigate",
            target: "mcp-service",
            path: url,
          });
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
    <nav
      className="home-nav"
      data-expanded={layoutExpanded}
      data-phase={phase}
      aria-label="任务导航"
    >
      <Tooltip open={showExpandedContent ? false : undefined}>
        <TooltipTrigger asChild>
          <HomeNavigationLink
            className="home-new-task"
            href="/workspace/chats/new"
            aria-label="开启新任务"
            onClick={closeDrawer}
            icon="new-task-icon"
            iconSize={20}
          >
            {showExpandedContent && (
              <Image
                className="home-nav-content-reveal home-new-task-label"
                src={assets + "new-task-label.svg"}
                alt=""
                width={78}
                height={15}
              />
            )}
          </HomeNavigationLink>
        </TooltipTrigger>
        {!showExpandedContent && (
          <TooltipContent
            className="home-nav-tooltip"
            side="right"
            sideOffset={8}
          >
            开启新任务
          </TooltipContent>
        )}
      </Tooltip>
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
            {showExpandedContent && (
              <span className="home-nav-content-reveal home-nav-label">
                {label}
              </span>
            )}
          </HomeNavigationLink>
        );
        return (
          <Tooltip key={path} open={showExpandedContent ? false : undefined}>
            <TooltipTrigger asChild>{navigationLink}</TooltipTrigger>
            {!showExpandedContent && (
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
      {phase === "collapsed" && <WorkspaceSearchButton collapsed />}
      {showExpandedContent && (
        <SidebarContent className="home-nav-content-reveal min-h-0 gap-0 overflow-y-auto">
          <RecentChatList home />
        </SidebarContent>
      )}
      {showExpandedContent && (
        <div className="home-nav-content-reveal home-nav-footer-actions">
          <Tooltip open={false}>
            <TooltipTrigger asChild>
              <button
                aria-label="任务偏好设置"
                className="home-nav-footer-action home-nav-footer-action-preferences"
                onClick={() => {
                  closeDrawer();
                  openSettings("memory", { memoryOnly: true });
                }}
                onMouseEnter={() => setPreferencesHovered(true)}
                onMouseLeave={() => setPreferencesHovered(false)}
                type="button"
              >
                <span className="home-nav-footer-label">任务偏好设置</span>
                <AnimatedNavigationIcon
                  key={preferencesHovered ? "animated" : "static"}
                  active={preferencesHovered}
                  className="home-nav-preferences-icon"
                  icon="home-preferences-icon"
                  size={28}
                />
              </button>
            </TooltipTrigger>
          </Tooltip>
        </div>
      )}
    </nav>
  );
}
