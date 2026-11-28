import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { type ReactNode, useId } from "react";

import { Card } from "@/components/ui/card";
import { uiHref } from "@/utils/uiHref";

export interface OverviewLinkCardProps {
  title: string;
  route: string;
  value: ReactNode;
  hint?: ReactNode;
  children?: ReactNode;
}

export const OverviewLinkCard = ({ title, route, value, hint, children }: OverviewLinkCardProps) => {
  const detailsId = useId();
  return (
    <Link
      href={uiHref(route)}
      aria-label={title}
      aria-describedby={detailsId}
      className="group rounded-xl focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
    >
      <Card size="sm" className="h-full px-4 transition-colors group-hover:bg-muted/50">
        <div className="flex items-start justify-between gap-2">
          <div className="flex min-w-0 flex-col gap-1">
            <p className="text-sm text-muted-foreground">{title}</p>
            <div id={detailsId} className="flex flex-col gap-1">
              <div className="text-2xl font-semibold tabular-nums text-foreground">{value}</div>
              {hint !== undefined && <div className="text-xs text-muted-foreground">{hint}</div>}
            </div>
          </div>
          <ChevronRight
            aria-hidden="true"
            className="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5"
          />
        </div>
        {children}
      </Card>
    </Link>
  );
};
