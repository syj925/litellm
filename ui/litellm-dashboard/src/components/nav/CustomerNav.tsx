import { projectReaderRoles } from "@/app/(dashboard)/hooks/projects/projectAccess";
import type { MenuGroup } from "@/components/leftnav";
import { all_admin_roles, rolesWithWriteAccess } from "@/utils/roles";
import {
  Activity,
  BarChart3,
  BookOpen,
  Building2,
  Code2,
  DatabaseZap,
  Folder,
  Gauge,
  House,
  KeyRound,
  LayoutDashboard,
  PiggyBank,
  PlayCircle,
  User,
  Users,
  Wallet,
} from "lucide-react";

const ICON = { strokeWidth: 1.75 } as const;

export const SPEND_AND_USAGE_KEY = "spend-and-usage";

// The navigation non-admin users (customers) see: a short task-oriented tree instead of the
// admin's full gateway console. Items keep the admin tree's key/page/route so every existing
// visibility rule (view-only users, org-admin pages, the internal-user page allowlist) applies.
export const customerMenuGroups: MenuGroup[] = [
  {
    groupLabel: "",
    items: [{ key: "home", page: "home", label: "Home", icon: <House {...ICON} /> }],
  },
  {
    groupLabel: "DEVELOP",
    items: [
      { key: "api-keys", page: "api-keys", label: "API Keys", icon: <KeyRound {...ICON} /> },
      {
        key: "llm-playground",
        page: "llm-playground",
        route: "playground",
        label: "Playground",
        icon: <PlayCircle {...ICON} />,
        roles: [...rolesWithWriteAccess, "Org Admin"],
      },
      { key: "model-hub-table", page: "model-hub-table", label: "Models & Pricing", icon: <BookOpen {...ICON} /> },
      { key: "logs", page: "logs", label: "Logs", icon: <Activity {...ICON} /> },
      { key: "api_ref", page: "api_ref", route: "api-reference", label: "API Reference", icon: <Code2 {...ICON} /> },
    ],
  },
  {
    groupLabel: "ORGANIZATION",
    items: [
      {
        key: SPEND_AND_USAGE_KEY,
        page: SPEND_AND_USAGE_KEY,
        label: "Spend & Usage",
        icon: <Wallet {...ICON} />,
        drillIn: true,
        children: [
          { key: "spend", page: "spend", label: "Overview", icon: <LayoutDashboard {...ICON} /> },
          { key: "new_usage", page: "new_usage", route: "usage", label: "Usage", icon: <BarChart3 {...ICON} /> },
          { key: "spend-limits", page: "spend-limits", label: "Spend Limits", icon: <PiggyBank {...ICON} /> },
          { key: "rate-limits", page: "rate-limits", label: "Rate Limits", icon: <Gauge {...ICON} /> },
          { key: "cache-analysis", page: "cache-analysis", label: "Cache Analysis", icon: <DatabaseZap {...ICON} /> },
        ],
      },
      { key: "teams", page: "teams", label: "Teams", icon: <Users {...ICON} /> },
      {
        key: "projects",
        page: "projects",
        label: "Projects",
        icon: <Folder {...ICON} />,
        roles: [...projectReaderRoles],
      },
      { key: "users", page: "users", label: "Members", icon: <User {...ICON} />, roles: all_admin_roles },
      {
        key: "organizations",
        page: "organizations",
        label: "Organization",
        icon: <Building2 {...ICON} />,
        roles: all_admin_roles,
      },
    ],
  },
];
