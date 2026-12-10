import type { Metadata } from "next";
import "@fontsource-variable/inter";
import "./globals.css";

export const metadata: Metadata = {
  title: "GroupPilot · group travel copilot for TBO agencies",
  description: "Plan, price and safely book group trips on TBO's Air, Hotel and Transfer APIs, with one approval.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en-IN">
      <body>{children}</body>
    </html>
  );
}
