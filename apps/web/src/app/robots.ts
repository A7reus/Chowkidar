import type { MetadataRoute } from "next";

// The workspace sits behind sign-in; only the public pages are worth crawling.
export default function robots(): MetadataRoute.Robots {
  return {
    rules: [{ userAgent: "*", allow: ["/login", "/docs"], disallow: "/" }],
  };
}
