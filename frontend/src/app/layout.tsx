import type { Metadata } from "next";
import "./globals.css";
import { Sparkles, ShieldCheck, Database, Layers } from "lucide-react";

export const metadata: Metadata = {
  title: "AI Research Desk | Evidence-First Multi-Agent RAG",
  description: "Evidence-grounded research workspace with claim-level verification and multi-crew orchestration.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap"
          rel="stylesheet"
        />
        <script
          dangerouslySetInnerHTML={{
            __html: `if('serviceWorker' in navigator){navigator.serviceWorker.getRegistrations().then(function(rs){rs.forEach(function(r){r.unregister();});});}if('caches' in window){caches.keys().then(function(ks){ks.forEach(function(k){caches.delete(k);});});}`,
          }}
        />
      </head>
      <body className="bg-[#0b0f19] text-slate-100 min-h-screen flex flex-col">
        {/* Top Navbar */}
        <header className="border-b border-slate-800/80 bg-[#0f172a]/70 backdrop-blur-xl sticky top-0 z-40">
          <div className="max-w-7xl mx-auto px-6 h-16 flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="p-2.5 rounded-xl bg-gradient-to-tr from-blue-600 to-indigo-600 shadow-lg shadow-blue-500/20">
                <Layers className="w-5 h-5 text-white" />
              </div>
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-extrabold text-base tracking-tight bg-clip-text text-transparent bg-gradient-to-r from-white via-slate-200 to-slate-400">
                    AI Research Desk
                  </span>
                  <span className="text-[10px] font-mono font-semibold px-2 py-0.5 rounded-full bg-blue-500/10 text-blue-400 border border-blue-500/20">
                    v1.0
                  </span>
                </div>
                <p className="text-[11px] text-slate-400 font-medium">Evidence-First RAG & Multi-Crew Workspace</p>
              </div>
            </div>

            <div className="flex items-center gap-4">
              <div
                className="flex items-center gap-2 px-3 py-1.5 rounded-xl bg-slate-900/80 border border-slate-800 text-xs text-slate-300"
                title="Natural Language Inference (NLI) independently audits every extracted claim against source passages for support or contradiction"
              >
                <ShieldCheck className="w-4 h-4 text-emerald-400" />
                <span>NLI Claim Verification Active</span>
              </div>
            </div>
          </div>
        </header>

        {/* Main Content */}
        <main className="flex-1 max-w-7xl w-full mx-auto px-6 py-8">
          {children}
        </main>

        {/* Footer */}
        <footer className="border-t border-slate-900 bg-slate-950/40 py-6 text-center text-xs text-slate-500">
          AI Research Desk • 100% Provenance Grounding • Zero Hallucination Quality Gate
        </footer>
      </body>
    </html>
  );
}
