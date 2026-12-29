"use client";

import React, { useEffect, useRef, useState } from "react";
import { X, Shield, Sparkles, Lock, User, Loader2, AlertCircle, CheckCircle2 } from "lucide-react";
import { api } from "@/lib/api";

export type AuthModalTab = "sandbox" | "login";

interface Props {
  isOpen: boolean;
  initialTab?: AuthModalTab;
  hasAdmin: boolean;
  allowSelfSignup: boolean;
  sandboxCodeRequired: boolean;
  guestTtlHours: number;
  onClose: () => void;
  onAuthenticated: () => void | Promise<void>;
}

export const AuthModal: React.FC<Props> = ({
  isOpen,
  initialTab = "sandbox",
  hasAdmin,
  allowSelfSignup,
  sandboxCodeRequired,
  guestTtlHours,
  onClose,
  onAuthenticated,
}) => {
  const [tab, setTab] = useState<AuthModalTab>(initialTab);
  const [isRegisterMode, setIsRegisterMode] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [accessCode, setAccessCode] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const backdropMouseDownRef = useRef(false);

  const handleClose = () => {
    setPassword("");
    setAccessCode("");
    setError(null);
    onClose();
  };

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setPassword("");
        setAccessCode("");
        setError(null);
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const effectiveTab = tab;
  const showRegisterForm = !hasAdmin || (allowSelfSignup && isRegisterMode);

  const handleStartSandbox = async () => {
    setError(null);
    setIsSubmitting(true);
    try {
      await api.startGuestSandbox(accessCode.trim() || undefined);
      setAccessCode("");
      await onAuthenticated();
      handleClose();
    } catch (err: any) {
      setError(err?.message || "Could not start guest sandbox.");
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleAccountSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!username.trim() || !password) {
      setError("Please enter both a username and password.");
      return;
    }
    setIsSubmitting(true);
    try {
      if (showRegisterForm) {
        await api.register(username.trim(), password);
      } else {
        await api.login(username.trim(), password);
      }
      setPassword("");
      await onAuthenticated();
      handleClose();
    } catch (err: any) {
      setError(err?.message || "Authentication failed.");
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/75 backdrop-blur-sm"
      onMouseDown={(e) => {
        backdropMouseDownRef.current = e.target === e.currentTarget;
      }}
      onClick={(e) => {
        if (backdropMouseDownRef.current && e.target === e.currentTarget) {
          handleClose();
        }
        backdropMouseDownRef.current = false;
      }}
    >
      <div className="glass-panel w-full max-w-md rounded-3xl border border-slate-700/80 shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="px-6 py-5 border-b border-slate-800 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-2xl bg-blue-600/20 border border-blue-500/30 text-blue-400">
              <Shield className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-white">Private Workspace Access</h2>
              <p className="text-[11px] text-slate-400">Zero-PII — no email address collected</p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleClose}
            aria-label="Close modal"
            className="p-1.5 rounded-xl text-slate-400 hover:text-white hover:bg-slate-800 transition-colors cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Tab Switcher */}
        <div className="px-6 pt-4">
          <div className="grid grid-cols-2 gap-1.5 bg-slate-950/80 p-1 rounded-2xl border border-slate-800">
            <button
              type="button"
              onClick={() => {
                setTab("sandbox");
                setPassword("");
                setError(null);
              }}
              className={`py-2 px-3 rounded-xl text-xs font-semibold transition-all flex items-center justify-center gap-1.5 cursor-pointer ${
                effectiveTab === "sandbox"
                  ? "bg-emerald-600 text-white shadow-lg shadow-emerald-600/20"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Sparkles className="w-3.5 h-3.5" />
              <span>Private {guestTtlHours}h Sandbox</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setTab("login");
                setAccessCode("");
                setError(null);
              }}
              className={`py-2 px-3 rounded-xl text-xs font-semibold transition-all flex items-center justify-center gap-1.5 cursor-pointer ${
                effectiveTab === "login"
                  ? "bg-blue-600 text-white shadow-lg shadow-blue-600/20"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Lock className="w-3.5 h-3.5" />
              <span>{!hasAdmin ? "Setup Admin" : "Admin / Sign In"}</span>
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="p-6 space-y-4">
          {error && (
            <div className="p-3 rounded-2xl bg-red-500/10 border border-red-500/30 flex items-start gap-2.5 text-xs text-red-200">
              <AlertCircle className="w-4 h-4 text-red-400 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          {effectiveTab === "sandbox" ? (
            <div className="space-y-4">
              <div className="p-4 rounded-2xl bg-emerald-500/10 border border-emerald-500/25 space-y-2">
                <div className="text-xs font-semibold text-emerald-300 flex items-center gap-1.5">
                  <CheckCircle2 className="w-4 h-4" />
                  <span>Try with your own documents privately</span>
                </div>
                <ul className="text-[11px] text-slate-300 space-y-1.5 leading-relaxed list-disc list-inside">
                  <li>No email, no password, and no account registration.</li>
                  <li>Your uploads &amp; runs are isolated in a private workspace.</li>
                  <li>Everything automatically purges after {guestTtlHours} hours (or immediately when you click End Sandbox).</li>
                </ul>
              </div>

              {sandboxCodeRequired && (
                <div className="space-y-1.5">
                  <label className="text-xs font-medium text-slate-300">Sandbox Access Code</label>
                  <input
                    type="password"
                    value={accessCode}
                    onChange={(e) => setAccessCode(e.target.value)}
                    placeholder="Enter access code..."
                    className="w-full px-3.5 py-2.5 rounded-xl bg-slate-950 border border-slate-700 text-sm text-white placeholder-slate-500 focus:outline-none focus:border-emerald-500"
                  />
                </div>
              )}

              <button
                type="button"
                onClick={handleStartSandbox}
                disabled={isSubmitting || (sandboxCodeRequired && !accessCode.trim())}
                className="w-full py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-sm font-semibold text-white shadow-lg shadow-emerald-600/25 flex items-center justify-center gap-2 transition-colors cursor-pointer"
              >
                {isSubmitting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
                <span>Start Private {guestTtlHours}h Sandbox</span>
              </button>
            </div>
          ) : (
            <form onSubmit={handleAccountSubmit} className="space-y-4">
              {!hasAdmin && (
                <div className="p-3 rounded-2xl bg-amber-500/10 border border-amber-500/30 text-[11px] text-amber-200 leading-relaxed">
                  <strong>First-time setup:</strong> Create the owner/admin account below. Existing local workspaces will be assigned to this account automatically.
                </div>
              )}

              <div className="space-y-1.5">
                <label className="text-xs font-medium text-slate-300 flex items-center gap-1.5">
                  <User className="w-3.5 h-3.5 text-slate-400" />
                  <span>Username (no email required)</span>
                </label>
                <input
                  type="text"
                  autoComplete="username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="e.g. jacky"
                  className="w-full px-3.5 py-2.5 rounded-xl bg-slate-950 border border-slate-700 text-sm text-white placeholder-slate-500 focus:outline-none focus:border-blue-500"
                />
              </div>

              <div className="space-y-1.5">
                <label className="text-xs font-medium text-slate-300 flex items-center gap-1.5">
                  <Lock className="w-3.5 h-3.5 text-slate-400" />
                  <span>Password</span>
                </label>
                <input
                  type="password"
                  autoComplete={showRegisterForm ? "new-password" : "current-password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={showRegisterForm ? "At least 8 characters" : "Enter your password"}
                  className="w-full px-3.5 py-2.5 rounded-xl bg-slate-950 border border-slate-700 text-sm text-white placeholder-slate-500 focus:outline-none focus:border-blue-500"
                />
              </div>

              <button
                type="submit"
                disabled={isSubmitting}
                className="w-full py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-sm font-semibold text-white shadow-lg shadow-blue-600/25 flex items-center justify-center gap-2 transition-colors cursor-pointer"
              >
                {isSubmitting && <Loader2 className="w-4 h-4 animate-spin" />}
                <span>
                  {!hasAdmin
                    ? "Create Admin Account"
                    : showRegisterForm
                    ? "Create Account"
                    : "Sign In"}
                </span>
              </button>

              {hasAdmin && allowSelfSignup && (
                <button
                  type="button"
                  onClick={() => {
                    setIsRegisterMode((v) => !v);
                    setError(null);
                  }}
                  className="w-full text-center text-xs text-slate-400 hover:text-blue-300 transition-colors cursor-pointer"
                >
                  {isRegisterMode ? "Already have an account? Sign in" : "Need an account? Create one"}
                </button>
              )}
            </form>
          )}
        </div>
      </div>
    </div>
  );
};
