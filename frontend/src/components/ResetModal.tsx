"use client";

import React, { useEffect, useRef, useState } from "react";
import { X, Trash2, RefreshCw, AlertTriangle, Check, MessageSquare } from "lucide-react";
import { api } from "@/lib/api";

interface Props {
  isOpen: boolean;
  onClose: () => void;
  onResetThread: () => void;
  onFullResetComplete: () => void;
}

export const ResetModal: React.FC<Props> = ({
  isOpen,
  onClose,
  onResetThread,
  onFullResetComplete,
}) => {
  const [isWiping, setIsWiping] = useState(false);
  const [wipedSuccess, setWipedSuccess] = useState(false);
  const [resetError, setResetError] = useState<string | null>(null);
  const [confirmText, setConfirmText] = useState("");
  const backdropMouseDownRef = useRef(false);

  const isConfirmValid = confirmText.trim() === "RESET";

  const handleClose = () => {
    setConfirmText("");
    setResetError(null);
    onClose();
  };

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setConfirmText("");
        setResetError(null);
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const handleFullReset = async () => {
    if (!isConfirmValid || isWiping) return;
    setIsWiping(true);
    setResetError(null);
    try {
      await api.resetData("CONFIRM_PERMANENT_RESET");
      setWipedSuccess(true);
      setConfirmText("");
      setTimeout(() => {
        setWipedSuccess(false);
        onFullResetComplete();
        onClose();
      }, 500);
    } catch (e: any) {
      setResetError(e.message || "Failed to reset workspace data.");
    } finally {
      setIsWiping(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Reset Workspace"
      onMouseDown={(e) => {
        backdropMouseDownRef.current = e.target === e.currentTarget;
      }}
      onClick={(e) => {
        if (backdropMouseDownRef.current && e.target === e.currentTarget) {
          handleClose();
        }
        backdropMouseDownRef.current = false;
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-md p-6"
    >
      <div className="glass-panel rounded-3xl w-full max-w-lg overflow-hidden border border-slate-700 shadow-2xl space-y-6 p-8">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-800 pb-4">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-red-600/20 text-red-400">
              <Trash2 className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-white">Reset Workspace / Start Over</h2>
              <p className="text-xs text-slate-400">Choose how you would like to reset your session</p>
            </div>
          </div>
          <button onClick={handleClose} className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800">
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Reset Choices */}
        <div className="space-y-4">
          {/* Option 1: Reset Chat Thread Only */}
          <div className="p-4 rounded-2xl bg-slate-900/60 border border-slate-800 hover:border-slate-700 transition-all space-y-2">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 font-bold text-xs text-blue-400">
                <MessageSquare className="w-4 h-4" />
                <span>Clear Investigation Thread Only</span>
              </div>
              <button
                onClick={() => {
                  onResetThread();
                  handleClose();
                }}
                className="px-3 py-1.5 rounded-xl bg-blue-600/20 hover:bg-blue-600 text-blue-300 hover:text-white text-xs font-semibold border border-blue-500/30 transition-all cursor-pointer"
              >
                Clear Thread
              </button>
            </div>
            <p className="text-[11px] text-slate-400">
              Clears the current conversation thread and questions so you can start a new query with your existing uploaded files intact.
            </p>
          </div>

          {/* Option 2: Full Data Cleanse */}
          <div className="p-4 rounded-2xl bg-red-950/20 border border-red-900/30 hover:border-red-500/40 transition-all space-y-3">
            <div className="flex items-center gap-2 font-bold text-xs text-red-400">
              <AlertTriangle className="w-4 h-4" />
              <span>Wipe All Data & Start Fresh (Factory Reset)</span>
            </div>
            <p className="text-[11px] text-slate-400">
              Deletes all uploaded documents, chunks, vector embeddings, cached queries, verified memories, and research history. Your API keys remain saved in settings.
            </p>
            <div className="flex items-center gap-2 pt-1">
              <input
                type="text"
                value={confirmText}
                onChange={(e) => setConfirmText(e.target.value)}
                placeholder="Type RESET to confirm"
                aria-label="Type RESET to confirm full data wipe"
                autoComplete="off"
                className="flex-1 bg-slate-950 border border-red-900/50 rounded-xl px-3 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-red-500 font-mono"
              />
              <button
                onClick={handleFullReset}
                disabled={!isConfirmValid || isWiping}
                className="px-3.5 py-1.5 rounded-xl bg-red-600 hover:bg-red-500 disabled:opacity-40 disabled:cursor-not-allowed text-white text-xs font-semibold shadow-lg shadow-red-600/20 transition-all cursor-pointer flex items-center gap-1.5 shrink-0"
              >
                {isWiping ? (
                  <>
                    <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                    <span>Wiping...</span>
                  </>
                ) : wipedSuccess ? (
                  <>
                    <Check className="w-3.5 h-3.5" />
                    <span>Reset!</span>
                  </>
                ) : (
                  <>
                    <Trash2 className="w-3.5 h-3.5" />
                    <span>Reset All</span>
                  </>
                )}
              </button>
            </div>
          </div>
        </div>

        {/* Reset Error Alert */}
        {resetError && (
          <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-300 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-red-400 shrink-0" />
            <span>{resetError}</span>
          </div>
        )}

        {/* Footer */}
        <div className="flex items-center justify-end pt-3 border-t border-slate-800">
          <button
            onClick={handleClose}
            className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-300 transition-all cursor-pointer"
          >
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
};
