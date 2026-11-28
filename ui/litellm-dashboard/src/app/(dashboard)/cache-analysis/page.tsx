"use client";

import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";

import { CacheAnalysisPage } from "./_components/CacheAnalysisPage";

export default function CacheAnalysisRoute() {
  const { accessToken, userId, userRole } = useAuthorized();
  return <CacheAnalysisPage accessToken={accessToken} userId={userId} userRole={userRole} />;
}
