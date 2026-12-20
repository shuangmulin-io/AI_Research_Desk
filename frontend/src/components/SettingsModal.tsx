"use client";

import React, { useState, useEffect } from "react";
import { X, Key, Cpu, Shield, Save, Check, Globe, Sparkles, AlertCircle, CheckCircle2, Loader2, DownloadCloud } from "lucide-react";
import { API_BASE_URL } from "@/lib/api";

interface Props {
  isOpen: boolean;
  onClose: () => void;
  onSettingsSaved?: (updatedSettings?: any) => void;
}

export const SettingsModal: React.FC<Props> = ({ isOpen, onClose, onSettingsSaved }) => {
  const [appMode, setAppMode] = useState<"online" | "offline">("online");
  const [geminiKey, setGeminiKey] = useState("");
  const [hasGeminiKey, setHasGeminiKey] = useState(false);
  
  const [tavilyKey, setTavilyKey] = useState("");
  const [hasTavilyKey, setHasTavilyKey] = useState(false);
  
  const [localModel, setLocalModel] = useState("qwen3.5:latest");
  const [onlineModel, setOnlineModel] = useState("gemini-helium");
  const [isSaving, setIsSaving] = useState(false);
  const [savedSuccess, setSavedSuccess] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  // Key verification state
  const [isVerifying, setIsVerifying] = useState(false);
  const [verifyResult, setVerifyResult] = useState<{ valid: boolean; message?: string; error?: string } | null>(null);

  // Ollama status & pull state
  const [ollamaStatus, setOllamaStatus] = useState<{
    running: boolean;
    installed_models: string[];
    configured_model: string;
    model_installed: boolean;
  } | null>(null);
  const [isPullingModel, setIsPullingModel] = useState(false);
  const [pullMessage, setPullMessage] = useState<string | null>(null);

  const fetchOllamaStatus = () => {
    fetch(`${API_BASE_URL}/ollama/status?_t=${Date.now()}`, { cache: "no-store" })
      .then((res) => res.json())
      .then((data) => setOllamaStatus(data))
      .catch(() => setOllamaStatus({ running: false, installed_models: [], configured_model: localModel, model_installed: false }));
  };

  useEffect(() => {
    if (isOpen) {
      setVerifyResult(null);
      setPullMessage(null);
      setSaveError(null);
      fetchOllamaStatus();
      fetch(`${API_BASE_URL}/settings?_t=${Date.now()}`, { cache: "no-store" })
        .then((res) => res.json())
        .then((data) => {
          setAppMode(data.app_mode === "offline" ? "offline" : "online");
          setHasGeminiKey(data.has_gemini_key || false);
          setHasTavilyKey(data.has_tavily_key || false);
          setLocalModel(data.local_llm_model || "qwen3.5:latest");
          setOnlineModel(data.online_llm_model || "gemini-helium");
          setGeminiKey("");
          setTavilyKey("");
        })
        .catch(console.error);
    }
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const handleVerifyKey = async () => {
    setIsVerifying(true);
    setVerifyResult(null);
    const candidateKey = geminiKey.trim();
    try {
      const res = await fetch(`${API_BASE_URL}/settings/verify-gemini`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key: candidateKey || undefined }),
      });
      const data = await res.json();
      if (data.valid && candidateKey) {
        setVerifyResult({
          ...data,
          message: `${data.message} Click "Save Configuration" to apply.`,
        });
      } else {
        setVerifyResult(data);
        if (data.valid && !candidateKey) {
          setHasGeminiKey(true);
        }
      }
    } catch (e: any) {
      setVerifyResult({ valid: false, error: e.message || "Failed to reach backend server." });
    } finally {
      setIsVerifying(false);
    }
  };

  const handlePullModel = async (modelToPull: string) => {
    if (!modelToPull.trim() || isPullingModel) return;
    setIsPullingModel(true);
    setPullMessage(`Downloading '${modelToPull}' into Ollama... Please wait.`);
    try {
      const res = await fetch(`${API_BASE_URL}/ollama/pull`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model_name: modelToPull.trim() })
      });
      const data = await res.json();
      if (res.ok && data.status === "success") {
        setPullMessage(`✓ Model '${modelToPull}' successfully downloaded into Ollama!`);
        fetchOllamaStatus();
      } else {
        setPullMessage(`Download notice: ${data.detail || data.message || "Failed to download model"}`);
      }
    } catch (e: any) {
      setPullMessage(`Download error: ${e.message || "Could not complete pull"}`);
    } finally {
      setIsPullingModel(false);
    }
  };

  const handleSave = async () => {
    setIsSaving(true);
    setSavedSuccess(false);
    setSaveError(null);
    try {
      const payload: any = {
        app_mode: appMode,
        local_llm_model: localModel,
        online_llm_model: onlineModel,
      };
      if (geminiKey.trim()) {
        payload.gemini_api_key = geminiKey.trim();
      }
      if (tavilyKey.trim()) {
        payload.tavily_api_key = tavilyKey.trim();
      }

      const res = await fetch(`${API_BASE_URL}/settings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) {
        setSaveError(data.detail || "Failed to save settings.");
        return;
      }

      if (geminiKey.trim()) {
        setHasGeminiKey(true);
      }
      if (tavilyKey.trim()) {
        setHasTavilyKey(true);
      }
      setSavedSuccess(true);
      if (onSettingsSaved) {
        onSettingsSaved(data);
      }
      setTimeout(() => {
        setSavedSuccess(false);
        onClose();
      }, 400);
    } catch (e: any) {
      setSaveError(e.message || "Failed to reach backend server.");
    } finally {
      setIsSaving(false);
    }
  };

  const ONLINE_MODEL_PRESETS = [
    { value: "gemini-helium", label: "gemini-helium (Recommended • Free & Paid)" },
    { value: "gemini-3.5-flash-lite", label: "gemini-3.5-flash-lite (Lowest Cost • Free & Paid)" },
    { value: "gemini-4-hydrogen", label: "gemini-4-hydrogen (Balanced • Free & Paid)" },
    { value: "gemini-4-neon", label: "gemini-4-neon (Frontier • Paid Tier)" },
    { value: "gemini-4-carbon", label: "gemini-4-carbon (Max Reasoning • Paid Tier)" },
  ];
  const onlineModelOptions = ONLINE_MODEL_PRESETS.some((p) => p.value === onlineModel)
    ? ONLINE_MODEL_PRESETS
    : [{ value: onlineModel, label: `${onlineModel} (Custom)` }, ...ONLINE_MODEL_PRESETS];

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="API Keys and Model Configuration"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-md p-6"
    >
      <div className="glass-panel rounded-3xl w-full max-w-xl overflow-hidden border border-slate-700 shadow-2xl space-y-6 p-8">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-800 pb-4">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-blue-600/20 text-blue-400">
              <Key className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-white">API Keys & Model Configuration</h2>
              <p className="text-xs text-slate-400">Configure Cloud AI credentials and Local Offline models</p>
            </div>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800">
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Cloud Credentials Section */}
        <div className="space-y-4">
          <div className="flex items-center gap-2 text-xs font-bold text-blue-400 uppercase tracking-wider">
            <Globe className="w-4 h-4" />
            <span>Cloud AI Credentials (Online Mode)</span>
          </div>

          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-medium text-slate-300 flex items-center gap-1.5">
                <Sparkles className="w-3.5 h-3.5 text-blue-400" />
                <span>Google Gemini API Key</span>
              </label>
              {hasGeminiKey && (
                <span className="text-[10px] text-emerald-400 font-semibold bg-emerald-500/10 px-2.5 py-0.5 rounded-full border border-emerald-500/20">
                  ✓ Key Saved & Active
                </span>
              )}
            </div>
            <div className="flex items-center gap-2">

              <input
                type="password"
                value={geminiKey}
                onChange={(e) => {
                  setGeminiKey(e.target.value);
                  setVerifyResult(null);
                }}
                placeholder={hasGeminiKey ? "Key is saved (enter new key to replace)" : "Paste your Gemini API key (AIzaSy...)"}
                className="flex-1 bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-blue-500 font-mono"
              />
              <button
                type="button"
                onClick={handleVerifyKey}
                disabled={isVerifying}
                className="px-3 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-200 transition-all whitespace-nowrap cursor-pointer border border-slate-700"
              >
                {isVerifying ? "Testing..." : "⚡ Test Key"}
              </button>
            </div>

            {/* Verification Result Feedback */}
            {verifyResult && (
              <div className={`mt-2 p-2.5 rounded-xl text-xs flex items-center gap-2 ${
                verifyResult.valid
                  ? "bg-emerald-500/10 text-emerald-300 border border-emerald-500/20"
                  : "bg-red-500/10 text-red-300 border border-red-500/20"
              }`}>
                {verifyResult.valid ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                ) : (
                  <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />
                )}
                <span>{verifyResult.valid ? verifyResult.message : verifyResult.error}</span>
              </div>
            )}
          </div>

          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-medium text-slate-300 flex items-center gap-1.5">
                <Cpu className="w-3.5 h-3.5 text-blue-400" />
                <span>Online Gemini Model</span>
              </label>
            </div>
            <select
              value={onlineModel}
              onChange={(e) => setOnlineModel(e.target.value)}
              className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-slate-100 focus:outline-none focus:border-blue-500 font-mono"
            >
              {onlineModelOptions.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-medium text-slate-300 flex items-center gap-1.5">
                <Globe className="w-3.5 h-3.5 text-indigo-400" />
                <span>Tavily Web Search Key (Optional)</span>
              </label>
              {hasTavilyKey && (
                <span className="text-[10px] text-indigo-400 font-mono bg-indigo-500/10 px-2 py-0.5 rounded-full border border-indigo-500/20">
                  ✓ Configured
                </span>
              )}
            </div>
            <input
              type="password"
              value={tavilyKey}
              onChange={(e) => setTavilyKey(e.target.value)}
              placeholder="Optional: Falls back to DuckDuckGo search automatically"
              className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-blue-500 font-mono"
            />
          </div>
        </div>

        {/* Local Offline Engine Section */}
        <div className="space-y-4 pt-4 border-t border-slate-800">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs font-bold text-emerald-400 uppercase tracking-wider">
              <Shield className="w-4 h-4" />
              <span>Local AI Engine (100% Offline Mode)</span>
            </div>

            {/* Live Health Pill */}
            {ollamaStatus && (
              <div className="flex items-center gap-1.5 text-xs font-mono">
                {ollamaStatus.running ? (
                  ollamaStatus.model_installed || (ollamaStatus.installed_models || []).includes(localModel.trim()) ? (
                    <span className="flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                      <span>Ollama Ready</span>
                    </span>
                  ) : (
                    <span className="flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-amber-500/10 text-amber-400 border border-amber-500/20">
                      <span className="w-1.5 h-1.5 rounded-full bg-amber-400" />
                      <span>Model Not Downloaded</span>
                    </span>
                  )
                ) : (
                  <span className="flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-slate-800 text-slate-400 border border-slate-700">
                    <span className="w-1.5 h-1.5 rounded-full bg-slate-500" />
                    <span>Ollama Offline</span>
                  </span>
                )}
              </div>
            )}
          </div>

          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-medium text-slate-300 flex items-center gap-1.5">
                <Cpu className="w-3.5 h-3.5 text-emerald-400" />
                <span>Local Ollama Model Name</span>
              </label>

              {ollamaStatus?.running && !(ollamaStatus.installed_models || []).includes(localModel.trim()) && (
                <button
                  type="button"
                  onClick={() => handlePullModel(localModel)}
                  disabled={isPullingModel || !localModel.trim()}
                  className="flex items-center gap-1 text-xs text-emerald-400 hover:text-emerald-300 font-semibold cursor-pointer transition-all disabled:opacity-50"
                >
                  {isPullingModel ? (
                    <>
                      <Loader2 className="w-3 h-3 animate-spin" />
                      <span>Downloading...</span>
                    </>
                  ) : (
                    <>
                      <DownloadCloud className="w-3 h-3" />
                      <span>1-Click Download</span>
                    </>
                  )}
                </button>
              )}
            </div>

            <input
              type="text"
              value={localModel}
              onChange={(e) => setLocalModel(e.target.value)}
              placeholder="e.g. qwen3.5:latest, gemma4:e4b"
              className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-emerald-500 font-mono"
            />
          </div>

          {/* Installed Models Quick-Chips */}
          {ollamaStatus?.running && ollamaStatus.installed_models && ollamaStatus.installed_models.length > 0 && (
            <div className="space-y-1.5">
              <span className="text-[11px] text-slate-400 font-medium">Installed Local Models (Click to Select):</span>
              <div className="flex flex-wrap gap-1.5">
                {ollamaStatus.installed_models.map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setLocalModel(m)}
                    className={`px-2 py-1 rounded-lg text-[11px] font-mono transition-all cursor-pointer ${
                      localModel === m
                        ? "bg-emerald-500/20 border border-emerald-500/40 text-emerald-300 font-semibold"
                        : "bg-slate-900 hover:bg-slate-800 border border-slate-800 text-slate-400"
                    }`}
                  >
                    {m} {localModel === m ? "✓" : ""}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Pull Status / Progress Alert */}
          {pullMessage && (
            <div className="p-2.5 rounded-xl bg-slate-900/90 border border-slate-700 text-xs text-slate-200 flex items-center gap-2 font-mono">
              {isPullingModel ? (
                <Loader2 className="w-3.5 h-3.5 text-emerald-400 animate-spin flex-shrink-0" />
              ) : pullMessage.startsWith("✓") ? (
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 flex-shrink-0" />
              ) : (
                <AlertCircle className="w-3.5 h-3.5 text-amber-400 flex-shrink-0" />
              )}
              <span className="truncate">{pullMessage}</span>
            </div>
          )}

          <div className="p-3 rounded-xl bg-slate-950/60 border border-slate-800 text-[11px] text-slate-400 space-y-1.5">
            <div className="flex items-center justify-between">
              <span>Need local offline AI?</span>
              <a
                href="https://ollama.com/download"
                target="_blank"
                rel="noreferrer"
                className="text-emerald-400 hover:text-emerald-300 underline font-semibold"
              >
                📥 Download Ollama for Windows
              </a>
            </div>
            <p className="text-slate-500">
              Double-clicking <code className="bg-slate-900 px-1.5 py-0.5 rounded text-emerald-300 font-mono">start.bat</code> automatically detects and launches Ollama in the background if installed.
            </p>
          </div>
        </div>

        {/* Save Error Alert */}
        {saveError && (
          <div className="p-2.5 rounded-xl bg-red-500/10 border border-red-500/20 text-xs text-red-300 flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />
            <span>{saveError}</span>
          </div>
        )}

        {/* Action Buttons */}
        <div className="flex items-center justify-end gap-3 pt-4 border-t border-slate-800">
          <button
            onClick={onClose}
            className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-300 transition-all"
          >
            Cancel
          </button>
          <button
            onClick={handleSave}
            disabled={isSaving}
            className="flex items-center gap-1.5 px-5 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-xs font-semibold text-white transition-all shadow-lg shadow-blue-600/20"
          >
            {savedSuccess ? (
              <>
                <Check className="w-4 h-4 text-emerald-300" />
                <span>Saved!</span>
              </>
            ) : (
              <>
                <Save className="w-4 h-4" />
                <span>Save Configuration</span>
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
};
