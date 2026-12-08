import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "GroupPilot",
  description: "Group travel copilot for TBO agencies",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en-IN">
      <body>
        <header>GroupPilot</header>
        <main>{children}</main>
      </body>
    </html>
  );
}
