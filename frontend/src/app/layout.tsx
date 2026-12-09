import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Churn-Rescue",
  description: "AI-powered SaaS churn retention modal",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="dark h-full antialiased">
      <body className="min-h-full flex flex-col bg-transparent font-sans">
        {children}
      </body>
    </html>
  );
}
