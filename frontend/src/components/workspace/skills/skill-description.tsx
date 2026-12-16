import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";

export function SkillDescription({
  children,
  className,
}: {
  children: string;
  className: string;
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className={className}>{children}</span>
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
