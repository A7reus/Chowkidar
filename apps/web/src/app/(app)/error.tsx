"use client";

import { RouteError } from "@/components/common/route-error";

// Sits inside (app)/layout.tsx, so a crash in one view keeps the sidebar and
// header usable.
export default RouteError;
