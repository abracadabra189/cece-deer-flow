"use client";

import { PanelLeftCloseIcon, PanelLeftOpenIcon } from "lucide-react";
import Image from "next/image";

import { Button } from "@/components/ui/button";
import { useSidebar } from "@/components/ui/sidebar";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

export function WorkspaceSidebarTrigger({
  className,
  onClick,
  ceceMate = false,
  ...props
}: React.ComponentProps<typeof Button> & { ceceMate?: boolean }) {
  const { isMobile, open, openMobile, toggleSidebar } = useSidebar();
  const expanded = isMobile ? openMobile : open;
  const label = expanded ? "收起导航" : "展开导航";

  const trigger = (
    <Button
      aria-label={label}
      type="button"
      data-sidebar="trigger"
      data-slot="sidebar-trigger"
      variant="ghost"
      size="icon"
      className={cn("size-7 opacity-50 hover:opacity-100", className)}
      {...props}
      aria-expanded={expanded}
      aria-haspopup={isMobile ? "dialog" : undefined}
      onClick={(event) => {
        onClick?.(event);
        if (event.defaultPrevented) return;
        // Touch browsers need an explicit focus target for drawer dismissal.
        if (isMobile && !openMobile) event.currentTarget.focus();
        toggleSidebar();
      }}
    >
      {ceceMate ? (
        <Image
          alt=""
          aria-hidden="true"
          height={16}
          src={`/images/cecemate-home/sidebar-${expanded ? "collapse" : "expand"}.svg`}
          width={16}
        />
      ) : expanded ? (
        <PanelLeftCloseIcon />
      ) : (
        <PanelLeftOpenIcon />
      )}
      <span className="sr-only">Toggle Sidebar</span>
    </Button>
  );

  if (!ceceMate) return trigger;

  return (
    <Tooltip>
      <TooltipTrigger asChild>{trigger}</TooltipTrigger>
      <TooltipContent className="home-nav-tooltip" side="bottom" sideOffset={8}>
        {label}
      </TooltipContent>
    </Tooltip>
  );
}
