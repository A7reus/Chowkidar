"use client";

import { RouteError } from "@/components/common/route-error";

// Root boundary for routes outside the (app) group (login, docs). Workspace
// pages use (app)/error.tsx, which renders inside the shell.
export default RouteError;
