"use client";

import { usePathname } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
  type RefObject,
} from "react";

import { Sidebar, useSidebar } from "@/components/ui/sidebar";
import { cn } from "@/lib/utils";

const ExpandedContext = createContext<boolean | undefined>(undefined);
const sidebarWidthStorageKey = "cecemate_sidebar_width";
const sidebarMinWidth = 230;
const sidebarMaxWidth = 480;
const sidebarKeyboardStep = 10;

function clampSidebarWidth(width: number) {
  return Math.min(sidebarMaxWidth, Math.max(sidebarMinWidth, width));
}

// Workspace content follows the surface it is rendered in, independently of
// the saved desktop preference owned by SidebarProvider.
export function useWorkspaceSidebarExpanded() {
  const { open } = useSidebar();
  return useContext(ExpandedContext) ?? open;
}

function Presentation({
  expanded,
  children,
}: {
  expanded: boolean | undefined;
  children: ReactNode;
}) {
  return (
    <ExpandedContext.Provider value={expanded}>
      <div className="contents">{children}</div>
    </ExpandedContext.Provider>
  );
}

function RestoreSidebarFocus({
  railRef,
  pathnameRef,
}: {
  railRef: RefObject<HTMLDivElement | null>;
  pathnameRef: RefObject<string | null>;
}) {
  useLayoutEffect(() => {
    // Capture the opener before the drawer's focus scope moves focus inside.
    const opener = document.activeElement;
    const openedOn = pathnameRef.current;
    const restoreFocus = () => {
      if (
        pathnameRef.current !== openedOn ||
        document.activeElement !== document.body
      ) {
        return;
      }
      const target =
        opener instanceof HTMLElement &&
        opener !== document.body &&
        opener.isConnected
          ? opener
          : railRef.current?.querySelector<HTMLButtonElement>(
              '[data-sidebar="trigger"]',
            );
      target?.focus();
    };
    // Read the latest refs after the stock drawer portal has unmounted.
    return () => {
      setTimeout(restoreFocus, 0);
    };
  }, [railRef, pathnameRef]);
  return null;
}

export function WorkspaceSidebarFrame({
  children,
  collapsible = "icon",
  variant = "sidebar",
  side = "left",
  className,
  style,
  ...props
}: React.ComponentProps<typeof Sidebar>) {
  const { isMobile, open, openMobile } = useSidebar();
  const pathname = usePathname();
  const pathnameRef = useRef(pathname);
  const railRef = useRef<HTMLDivElement>(null);
  const sidebarRef = useRef<HTMLDivElement>(null);
  const resizeWrapperRef = useRef<HTMLElement | null>(null);
  const sidebarWidthRef = useRef(sidebarMinWidth);
  const resizingRef = useRef(false);
  const [sidebarWidth, setSidebarWidth] = useState(sidebarMinWidth);
  const [resizing, setResizing] = useState(false);

  const applySidebarWidth = useCallback((width: number, persist = false) => {
    const nextWidth = clampSidebarWidth(width);
    const wrapper =
      resizeWrapperRef.current ??
      sidebarRef.current?.closest<HTMLElement>(
        '[data-slot="sidebar-wrapper"]',
      ) ??
      null;
    if (wrapper) {
      resizeWrapperRef.current = wrapper;
      wrapper.style.setProperty("--sidebar-width", `${nextWidth}px`);
    }
    sidebarWidthRef.current = nextWidth;
    setSidebarWidth(nextWidth);
    if (persist) {
      window.localStorage.setItem(sidebarWidthStorageKey, String(nextWidth));
    }
  }, []);

  useLayoutEffect(() => {
    if (isMobile) return;
    const storedWidth = Number(
      window.localStorage.getItem(sidebarWidthStorageKey),
    );
    applySidebarWidth(
      Number.isFinite(storedWidth) && storedWidth > 0
        ? storedWidth
        : sidebarMinWidth,
    );
  }, [applySidebarWidth, isMobile]);

  useEffect(() => {
    const wrapper = resizeWrapperRef.current;
    if (resizing) {
      wrapper?.setAttribute("data-sidebar-resizing", "true");
      document.documentElement.classList.add("cecemate-sidebar-resizing");
    } else {
      wrapper?.removeAttribute("data-sidebar-resizing");
      document.documentElement.classList.remove("cecemate-sidebar-resizing");
    }
    return () => {
      wrapper?.removeAttribute("data-sidebar-resizing");
      document.documentElement.classList.remove("cecemate-sidebar-resizing");
    };
  }, [resizing]);

  const resizeFromPointer = (event: ReactPointerEvent<HTMLDivElement>) => {
    const wrapper = resizeWrapperRef.current;
    if (!wrapper) return;
    const bounds = wrapper.getBoundingClientRect();
    const width =
      side === "left"
        ? event.clientX - bounds.left
        : bounds.right - event.clientX;
    applySidebarWidth(width);
  };

  const finishResize = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!resizingRef.current) return;
    resizingRef.current = false;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    setResizing(false);
    applySidebarWidth(sidebarWidthRef.current, true);
  };

  const handleResizeKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    let nextWidth: number | undefined;
    if (event.key === "Home") nextWidth = sidebarMinWidth;
    if (event.key === "End") nextWidth = sidebarMaxWidth;
    if (event.key === "ArrowLeft") {
      nextWidth =
        sidebarWidth +
        (side === "left" ? -sidebarKeyboardStep : sidebarKeyboardStep);
    }
    if (event.key === "ArrowRight") {
      nextWidth =
        sidebarWidth +
        (side === "left" ? sidebarKeyboardStep : -sidebarKeyboardStep);
    }
    if (nextWidth === undefined) return;
    event.preventDefault();
    applySidebarWidth(nextWidth, true);
  };

  useEffect(() => {
    pathnameRef.current = pathname;
  }, [pathname]);

  if (!isMobile || collapsible !== "icon" || open) {
    return (
      <Sidebar
        collapsible={collapsible}
        variant={variant}
        side={side}
        className={className}
        style={style}
        {...props}
      >
        <div ref={sidebarRef} className="contents" />
        {isMobile && collapsible !== "none" && (
          <RestoreSidebarFocus railRef={railRef} pathnameRef={pathnameRef} />
        )}
        <Presentation
          expanded={isMobile && collapsible !== "none" ? openMobile : undefined}
        >
          {children}
        </Presentation>
        {!isMobile && open && collapsible !== "none" && (
          <div
            aria-label="调整侧边栏宽度"
            aria-orientation="vertical"
            aria-valuemax={sidebarMaxWidth}
            aria-valuemin={sidebarMinWidth}
            aria-valuenow={sidebarWidth}
            className="workspace-sidebar-resize-handle"
            data-resizing={resizing}
            onKeyDown={handleResizeKeyDown}
            onPointerCancel={finishResize}
            onPointerDown={(event) => {
              if (event.button !== 0) return;
              event.preventDefault();
              event.currentTarget.setPointerCapture(event.pointerId);
              resizingRef.current = true;
              setResizing(true);
              resizeFromPointer(event);
            }}
            onPointerMove={(event) => {
              if (resizingRef.current) resizeFromPointer(event);
            }}
            onPointerUp={finishResize}
            role="separator"
            tabIndex={0}
          />
        )}
      </Sidebar>
    );
  }

  return (
    <>
      {/* Keep the gap while the modal is open so the page does not reflow. */}
      <div
        className="w-(--sidebar-width-icon) shrink-0"
        style={style}
        {...props}
      >
        {!openMobile && (
          <div
            ref={railRef}
            data-sidebar="sidebar"
            data-slot="sidebar"
            data-state="collapsed"
            data-collapsible="icon"
            data-variant={variant}
            data-side={side}
            className={cn(
              "group bg-sidebar text-sidebar-foreground fixed inset-y-0 z-10 flex h-svh w-(--sidebar-width-icon) flex-col",
              side === "left" ? "left-0 border-r" : "right-0 border-l",
              className,
            )}
          >
            <Presentation expanded={false}>{children}</Presentation>
          </div>
        )}
      </div>
      <Sidebar side={side} variant={variant} collapsible={collapsible}>
        <RestoreSidebarFocus railRef={railRef} pathnameRef={pathnameRef} />
        {/* Only one content tree is mounted: no duplicate menus or queries. */}
        {openMobile && <Presentation expanded>{children}</Presentation>}
      </Sidebar>
    </>
  );
}
