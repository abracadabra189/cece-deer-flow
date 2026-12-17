import { useEffect, useRef, useState } from "react";

import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";

function isTruncated(element: HTMLElement | null) {
  return (
    element !== null &&
    (element.scrollWidth > element.clientWidth ||
      element.scrollHeight > element.clientHeight)
  );
}

export function SkillDescription({
  children,
  className,
}: {
  children: string;
  className: string;
}) {
  const descriptionRef = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const element = descriptionRef.current;
    if (!open || !element) return;
    const observer = new ResizeObserver(() => {
      if (!isTruncated(element)) setOpen(false);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [open, children]);

  return (
    <Tooltip
      open={open}
      onOpenChange={(next) =>
        setOpen(next && isTruncated(descriptionRef.current))
      }
    >
      <TooltipTrigger asChild>
        <span ref={descriptionRef} className={className}>
          {children}
        </span>
      </TooltipTrigger>
      <TooltipContent
        className="home-nav-tooltip cecemate-skill-description-tooltip"
        side="bottom"
        sideOffset={8}
      >
        {children}
      </TooltipContent>
    </Tooltip>
  );
}
