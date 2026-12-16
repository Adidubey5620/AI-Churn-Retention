import { clerkMiddleware, createRouteMatcher } from "@clerk/nextjs/server";

const isProtectedPortalRoute = createRouteMatcher(["/dashboard(.*)"]);

export default clerkMiddleware(async (auth, req) => {
  if (isProtectedPortalRoute(req)) {
    await auth.protect();
  }
});

export const config = {
  matcher: [
    "/login(.*)",
    "/signup(.*)",
    "/dashboard(.*)",
    "/api/portal(.*)",
  ],
};
