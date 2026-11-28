import { Card, CardContent } from "@/components/ui/card";
import type { ReactNode } from "react";

export function AuthCard({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen flex items-center justify-center bg-muted">
      <Card className="w-full max-w-lg shadow-md">
        <CardContent>
          <div className="flex w-full flex-col gap-4">
            <div className="text-center">
              <h2 className="text-3xl font-semibold text-foreground">🚅 LiteLLM</h2>
            </div>
            {children}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
