"use client";

import React, { useState, useEffect, useRef } from "react";
import {
  X,
  Key,
  Cpu,
  Shield,
  Save,
  Check,
  Globe,
  Sparkles,
  AlertCircle,
  CheckCircle2,
  Loader2,
  DownloadCloud,
  Plug,
  ChevronDown,
  ChevronUp,
  BookOpen,
  Trash2,
} from "lucide-react";
import { API_BASE_URL, AppMode, api } from "@/lib/api";

interface CompatPreset {
  id: string;
  label: string;
  baseUrl: string;
  defaultModel: string;
  isLocal?: boolean;
  quickModels?: string[];
  hint?: string;
}

const BYO_PRESETS: CompatPreset[] = [
  {
    id: "openai",
    label: "OpenAI",
    baseUrl: "https://api.openai.com/v1",
    defaultModel: "gpt-4.1-mini",
    quickModels: ["gpt-4.1-mini", "gpt-4.1", "gpt-4o-mini", "gpt-4o"],
    hint: "Needs an OpenAI API key (sk-...) from platform.openai.com.",
  },
  {
    id: "anthropic",
    label: "Anthropic (Claude)",
    baseUrl: "https://api.anthropic.com/v1",
    defaultModel: "claude-sonnet-5-6",
    quickModels: ["claude-sonnet-5-6", "claude-haiku-5-5", "claude-opus-5-6", "claude-fable-5-2"],
    hint: "Needs an Anthropic API key (sk-ant-...) via Claude's OpenAI-compatible endpoint.",
  },
  {
    id: "openrouter",
    label: "OpenRouter",
    baseUrl: "https://openrouter.ai/api/v1",
    defaultModel: "anthropic/claude-sonnet-5-6",
    hint: "One API key for Claude, GPT, Gemini, and open-weight models.",
  },
  {
    id: "groq",
    label: "Groq",
    baseUrl: "https://api.groq.com/openai/v1",
    defaultModel: "llama-3.3-70b-versatile",
    hint: "Fast cloud inference with a Groq API key. Document search stays local.",
  },
  {
    id: "lmstudio",
    label: "LM Studio",
    baseUrl: "http://localhost:1234/v1",
    defaultModel: "local-model",
    isLocal: true,
    hint: "Free & local — load a model and toggle Status: Running ON in LM Studio, then click Test Connection below.",
  },
  {
    id: "vllm",
    label: "vLLM",
    baseUrl: "http://localhost:8001/v1",
    defaultModel: "Qwen/Qwen2.5-7B-Instruct",
    isLocal: true,
    hint: "Free & local GPU server — API key optional. In Docker use host.docker.internal.",
  },
];

const CLOUD_PRESETS = BYO_PRESETS.filter((p) => !p.isLocal);
const LOCAL_PRESETS = BYO_PRESETS.filter((p) => p.isLocal);

interface Props {
  isOpen: boolean;
  onClose: () => void;
  onSettingsSaved?: (updatedSettings?: any) => void;
  initialTab?: AppMode;
}

export const SettingsModal: React.FC<Props> = ({ isOpen, onClose, onSettingsSaved, initialTab }) => {
  const [appMode, setAppMode] = useState<AppMode>("online");
  const [geminiKey, setGeminiKey] = useState("");
  const [hasGeminiKey, setHasGeminiKey] = useState(false);
  const [clearGeminiKey, setClearGeminiKey] = useState(false);

  const [tavilyKey, setTavilyKey] = useState("");
  const [hasTavilyKey, setHasTavilyKey] = useState(false);
  const [clearTavilyKey, setClearTavilyKey] = useState(false);

  const [localModel, setLocalModel] = useState("qwen3.5:latest");
  const [onlineModel, setOnlineModel] = useState("gemini-helium");

  // OpenAI-Compatible (Custom Provider) state
  const [compatBaseUrl, setCompatBaseUrl] = useState("");
  const [compatKey, setCompatKey] = useState("");
  const [hasCompatKey, setHasCompatKey] = useState(false);
  const [clearCompatKey, setClearCompatKey] = useState(false);
  const [compatModel, setCompatModel] = useState("");
  const [isVerifyingCompat, setIsVerifyingCompat] = useState(false);
  const [compatVerifyResult, setCompatVerifyResult] = useState<{
    valid: boolean;
    message?: string;
    error?: string;
    available_models?: string[];
  } | null>(null);
  const [discoveredCompatModels, setDiscoveredCompatModels] = useState<string[]>([]);

  // Collapsible secondary sections
  const [showLocalGuide, setShowLocalGuide] = useState(false);
  const [showWebSearch, setShowWebSearch] = useState(false);

  const [secretStorageBackend, setSecretStorageBackend] = useState<"os_keyring" | "env_file" | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [savedSuccess, setSavedSuccess] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const backdropMouseDownRef = useRef(false);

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
    fetch(`${API_BASE_URL}/ollama/status?_t=${Date.now()}`, { cache: "no-store", credentials: "include" })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data) setOllamaStatus(data);
      })
      .catch(() =>
        setOllamaStatus({
          running: false,
          installed_models: [],
          configured_model: localModel,
          model_installed: false,
        })
      );
  };

  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    fetch(`${API_BASE_URL}/settings?_t=${Date.now()}`, { cache: "no-store", credentials: "include" })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (cancelled || !data) return;
        setVerifyResult(null);
        setCompatVerifyResult(null);
        setPullMessage(null);
        setSaveError(null);
        const loadedMode: AppMode =
          data.app_mode === "offline"
            ? "offline"
            : data.app_mode === "openai_compatible"
            ? "openai_compatible"
            : "online";
        setAppMode(initialTab ?? loadedMode);
        setHasGeminiKey(data.has_gemini_key || false);
        setHasTavilyKey(data.has_tavily_key || false);
        setLocalModel(data.local_llm_model || "qwen3.5:latest");
        setOnlineModel(data.online_llm_model || "gemini-helium");
        setCompatBaseUrl(data.openai_compat_base_url || "");
        setHasCompatKey(data.has_openai_compat_key || false);
        setCompatModel(data.openai_compat_model || "");
        setShowWebSearch(false);
        setSecretStorageBackend(
          data.secret_storage_backend === "os_keyring" || data.secret_storage_backend === "env_file"
            ? data.secret_storage_backend
            : null
        );
        setGeminiKey("");
        setTavilyKey("");
        setCompatKey("");
        setClearGeminiKey(false);
        setClearTavilyKey(false);
        setClearCompatKey(false);
      })
      .catch(console.error);
    fetch(`${API_BASE_URL}/ollama/status?_t=${Date.now()}`, { cache: "no-store", credentials: "include" })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!cancelled && data) setOllamaStatus(data);
      })
      .catch(() => {
        if (!cancelled) {
          setOllamaStatus({
            running: false,
            installed_models: [],
            configured_model: "qwen3.5:latest",
            model_installed: false,
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, initialTab]);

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
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ key: candidateKey || undefined }),
      });
      const data = await res.json();
      if (data.valid && candidateKey) {
        setVerifyResult({
          ...data,
          message: `${data.message} Click "Save & Use Online (Gemini)" to apply.`,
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
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model_name: modelToPull.trim() }),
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

  const handleVerifyCompat = async () => {
    setIsVerifyingCompat(true);
    setCompatVerifyResult(null);
    try {
      const data = await api.verifyOpenAICompat({
        base_url: compatBaseUrl.trim() || undefined,
        api_key: compatKey.trim() || undefined,
        model: compatModel.trim() || undefined,
      });
      if (data.available_models && data.available_models.length > 0) {
        const chatModels = data.available_models.filter(
          (m: string) => !/(?:^|[-_/])embed(?:ding)?(?:[-_/]|$)/i.test(m)
        );
        const preferredList = chatModels.length > 0 ? chatModels : data.available_models;
        setDiscoveredCompatModels(preferredList);

        const trimmedModel = compatModel.trim();
        const isPlaceholder = !trimmedModel || trimmedModel === "local-model";
        if (data.valid && isPlaceholder && !data.available_models.includes(trimmedModel)) {
          const firstModel = preferredList[0];
          setCompatModel(firstModel);
          setCompatVerifyResult({
            ...data,
            message: `Connected (${data.available_models.length} models found) — selected '${firstModel}'. Click any model chip below to switch, then click Save.`,
          });
        } else {
          setCompatVerifyResult(data);
        }
      } else {
        setCompatVerifyResult(data);
      }
    } catch (e: any) {
      setCompatVerifyResult({ valid: false, error: e.message || "Failed to reach backend server." });
    } finally {
      setIsVerifyingCompat(false);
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
        openai_compat_base_url: compatBaseUrl.trim(),
        openai_compat_model: compatModel.trim(),
      };
      if (geminiKey.trim()) {
        payload.gemini_api_key = geminiKey.trim();
      } else if (clearGeminiKey) {
        payload.clear_gemini_key = true;
      }
      if (tavilyKey.trim()) {
        payload.tavily_api_key = tavilyKey.trim();
      } else if (clearTavilyKey) {
        payload.clear_tavily_key = true;
      }
      if (compatKey.trim()) {
        payload.openai_compat_api_key = compatKey.trim();
      } else if (clearCompatKey) {
        payload.clear_openai_compat_key = true;
      }

      const res = await fetch(`${API_BASE_URL}/settings`, {
        method: "POST",
        credentials: "include",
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
      } else if (clearGeminiKey) {
        setHasGeminiKey(false);
      }
      if (tavilyKey.trim()) {
        setHasTavilyKey(true);
      } else if (clearTavilyKey) {
        setHasTavilyKey(false);
      }
      if (compatKey.trim()) {
        setHasCompatKey(true);
      } else if (clearCompatKey) {
        setHasCompatKey(false);
      }
      setGeminiKey("");
      setTavilyKey("");
      setCompatKey("");
      setClearGeminiKey(false);
      setClearTavilyKey(false);
      setClearCompatKey(false);
      if (data.secret_storage_backend === "os_keyring" || data.secret_storage_backend === "env_file") {
        setSecretStorageBackend(data.secret_storage_backend);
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

  const normalizedCompatUrl = compatBaseUrl.replace(/\/+$/, "");
  const activePreset = BYO_PRESETS.find((p) => normalizedCompatUrl === p.baseUrl);
  const isLocalCompatUrl =
    Boolean(activePreset?.isLocal) ||
    /^https?:\/\/(localhost|127\.0\.0\.1|host\.docker\.internal)(:|\/|$)/i.test(normalizedCompatUrl);

  const isOnlineConfigured = hasGeminiKey && !clearGeminiKey;
  const isCompatConfigured = Boolean(compatBaseUrl.trim() && compatModel.trim());
  const isOfflineReady = Boolean(
    ollamaStatus?.running &&
      (ollamaStatus.model_installed || (ollamaStatus.installed_models || []).includes(localModel.trim()))
  );

  const saveButtonStyle =
    appMode === "openai_compatible"
      ? "bg-violet-600 hover:bg-violet-500 shadow-violet-600/20"
      : appMode === "offline"
      ? "bg-emerald-600 hover:bg-emerald-500 shadow-emerald-600/20"
      : "bg-blue-600 hover:bg-blue-500 shadow-blue-600/20";

  const saveButtonLabel =
    appMode === "openai_compatible"
      ? "Save & Use Custom Provider"
      : appMode === "offline"
      ? "Save & Use Offline Mode"
      : "Save & Use Online (Gemini)";

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="API Keys and Model Configuration"
      onMouseDown={(e) => {
        backdropMouseDownRef.current = e.target === e.currentTarget;
      }}
      onClick={(e) => {
        if (backdropMouseDownRef.current && e.target === e.currentTarget) {
          onClose();
        }
        backdropMouseDownRef.current = false;
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-md p-4 md:p-6"
    >
      <div className="glass-panel rounded-3xl w-full max-w-2xl max-h-[90vh] overflow-y-auto border border-slate-700 shadow-2xl space-y-5 p-6 md:p-7">
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-slate-800 pb-4">
          <div className="flex items-center gap-3 min-w-0">
            <div className="p-2.5 rounded-xl bg-blue-600/20 text-blue-400 shrink-0">
              <Key className="w-5 h-5" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-base font-bold text-white">API Keys &amp; Models</h2>
                {secretStorageBackend === "os_keyring" && (
                  <span
                    className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-300 border border-emerald-500/20"
                    title="API keys are stored securely in your OS Credential Manager / Keychain and scrubbed from .env."
                  >
                    <Shield className="w-2.5 h-2.5" />
                    <span>Keys: OS Keyring</span>
                  </span>
                )}
                {secretStorageBackend === "env_file" && (
                  <span
                    className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-800 text-slate-300 border border-slate-700"
                    title="OS Keyring unavailable or disabled (e.g. Docker/headless). Keys are stored in backend/.env."
                  >
                    <Shield className="w-2.5 h-2.5" />
                    <span>Keys: .env Fallback</span>
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-400 mt-0.5">
                Pick a tab below to configure and activate an AI engine.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close settings"
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 cursor-pointer shrink-0"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* 3-Tab Mode Selector */}
        <div role="tablist" aria-label="AI Engine Mode" className="grid grid-cols-1 sm:grid-cols-3 gap-2">
          <button
            type="button"
            role="tab"
            aria-selected={appMode === "online"}
            onClick={() => setAppMode("online")}
            className={`flex items-center gap-2.5 p-3 rounded-2xl border text-left transition-all cursor-pointer ${
              appMode === "online"
                ? "bg-blue-600/15 border-blue-500/60 shadow-lg shadow-blue-900/20"
                : "bg-slate-950/60 border-slate-800 hover:border-slate-700"
            }`}
          >
            <Globe className={`w-4 h-4 shrink-0 ${appMode === "online" ? "text-blue-400" : "text-slate-500"}`} />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5">
                <span className={`text-xs font-bold truncate ${appMode === "online" ? "text-white" : "text-slate-300"}`}>
                  Online (Gemini)
                </span>
                <span
                  className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                    isOnlineConfigured ? "bg-emerald-400" : "bg-amber-400"
                  }`}
                />
              </div>
              <span className="text-[10px] text-slate-400 block truncate">Google Cloud AI</span>
            </div>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={appMode === "openai_compatible"}
            onClick={() => setAppMode("openai_compatible")}
            className={`flex items-center gap-2.5 p-3 rounded-2xl border text-left transition-all cursor-pointer ${
              appMode === "openai_compatible"
                ? "bg-violet-600/15 border-violet-500/60 shadow-lg shadow-violet-900/20"
                : "bg-slate-950/60 border-slate-800 hover:border-slate-700"
            }`}
          >
            <Plug
              className={`w-4 h-4 shrink-0 ${appMode === "openai_compatible" ? "text-violet-400" : "text-slate-500"}`}
            />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5">
                <span
                  className={`text-xs font-bold truncate ${
                    appMode === "openai_compatible" ? "text-white" : "text-slate-300"
                  }`}
                >
                  Custom Provider
                </span>
                <span
                  className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                    isCompatConfigured ? "bg-emerald-400" : "bg-amber-400"
                  }`}
                />
              </div>
              <span className="text-[10px] text-slate-400 block truncate">Claude · OpenAI · Local</span>
            </div>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={appMode === "offline"}
            onClick={() => setAppMode("offline")}
            className={`flex items-center gap-2.5 p-3 rounded-2xl border text-left transition-all cursor-pointer ${
              appMode === "offline"
                ? "bg-emerald-600/15 border-emerald-500/60 shadow-lg shadow-emerald-900/20"
                : "bg-slate-950/60 border-slate-800 hover:border-slate-700"
            }`}
          >
            <Shield className={`w-4 h-4 shrink-0 ${appMode === "offline" ? "text-emerald-400" : "text-slate-500"}`} />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5">
                <span className={`text-xs font-bold truncate ${appMode === "offline" ? "text-white" : "text-slate-300"}`}>
                  100% Offline
                </span>
                <span
                  className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                    isOfflineReady ? "bg-emerald-400" : "bg-slate-500"
                  }`}
                />
              </div>
              <span className="text-[10px] text-slate-400 block truncate">Local Ollama</span>
            </div>
          </button>
        </div>

        {/* Tab 1: Online (Gemini) */}
        {appMode === "online" && (
          <div className="space-y-4 rounded-2xl border border-slate-800/80 bg-slate-950/40 p-4 md:p-5">
            <p className="text-xs text-slate-400 leading-relaxed">
              Uses <strong className="text-blue-300">Google Gemini</strong> in the cloud for fast research and synthesis. Requires a Gemini API key.
            </p>

            {/* Step 1: API Key */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <label className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                  <Sparkles className="w-3.5 h-3.5 text-blue-400" />
                  <span>Step 1 · Google Gemini API Key</span>
                </label>
                {hasGeminiKey && (
                  <div className="flex items-center gap-1.5">
                    {clearGeminiKey ? (
                      <>
                        <span className="text-[10px] text-amber-300 font-semibold bg-amber-500/10 px-2 py-0.5 rounded-full border border-amber-500/30">
                          Will clear on Save
                        </span>
                        <button
                          type="button"
                          onClick={() => setClearGeminiKey(false)}
                          className="text-[10px] font-semibold text-slate-300 hover:text-white underline cursor-pointer"
                        >
                          Undo
                        </button>
                      </>
                    ) : (
                      <>
                        <span className="text-[10px] text-emerald-400 font-semibold bg-emerald-500/10 px-2.5 py-0.5 rounded-full border border-emerald-500/20">
                          ✓ Key Saved
                        </span>
                        <button
                          type="button"
                          onClick={() => {
                            setClearGeminiKey(true);
                            setGeminiKey("");
                            setVerifyResult(null);
                          }}
                          className="inline-flex items-center gap-1 text-[10px] font-semibold text-red-300 hover:text-red-200 px-2 py-0.5 rounded-full bg-red-950/30 border border-red-900/40 hover:border-red-500/40 cursor-pointer"
                          title="Remove saved Gemini API key when you click Save"
                        >
                          <Trash2 className="w-2.5 h-2.5" />
                          <span>Clear Key</span>
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
              <div className="flex items-center gap-2">
                <input
                  type="password"
                  value={geminiKey}
                  onChange={(e) => {
                    setGeminiKey(e.target.value);
                    if (e.target.value) setClearGeminiKey(false);
                    setVerifyResult(null);
                  }}
                  placeholder={hasGeminiKey ? "Key is saved (enter new key to replace)" : "Paste your Gemini API key (AIzaSy...)"}
                  className="flex-1 min-w-0 bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-blue-500 font-mono"
                />
                <button
                  type="button"
                  onClick={handleVerifyKey}
                  disabled={isVerifying}
                  className="shrink-0 px-3.5 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-200 transition-all whitespace-nowrap cursor-pointer border border-slate-700 disabled:opacity-50"
                >
                  {isVerifying ? "Testing..." : "⚡ Test Key"}
                </button>
              </div>
              {verifyResult && (
                <div
                  className={`mt-2 p-2.5 rounded-xl text-xs flex items-center gap-2 ${
                    verifyResult.valid
                      ? "bg-emerald-500/10 text-emerald-300 border border-emerald-500/20"
                      : "bg-red-500/10 text-red-300 border border-red-500/20"
                  }`}
                >
                  {verifyResult.valid ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                  ) : (
                    <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />
                  )}
                  <span>{verifyResult.valid ? verifyResult.message : verifyResult.error}</span>
                </div>
              )}
            </div>

            {/* Step 2: Model */}
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                <Cpu className="w-3.5 h-3.5 text-blue-400" />
                <span>Step 2 · Choose Gemini Model</span>
              </label>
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
          </div>
        )}

        {/* Tab 2: Custom Provider (OpenAI-Compatible) */}
        {appMode === "openai_compatible" && (
          <div className="space-y-5 rounded-2xl border border-slate-800/80 bg-slate-950/40 p-4 md:p-5">
            <p className="text-xs text-slate-400 leading-relaxed">
              Connect <strong className="text-violet-300">OpenAI, Anthropic (Claude), OpenRouter, Groq</strong>, or a local server (<strong className="text-slate-200">LM Studio / vLLM</strong>) in 3 quick steps.
            </p>

            {/* Step 1: Choose a Provider */}
            <div className="space-y-2.5">
              <div className="text-xs font-semibold text-slate-200">Step 1 · Choose a Provider</div>
              <div className="space-y-2">
                <div>
                  <span className="text-[10px] uppercase tracking-wider font-semibold text-slate-500 block mb-1.5">
                    Cloud Providers (API Key Required)
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {CLOUD_PRESETS.map((preset) => {
                      const isSelected = normalizedCompatUrl === preset.baseUrl;
                      return (
                        <button
                          key={preset.id}
                          type="button"
                          onClick={() => {
                            setCompatBaseUrl(preset.baseUrl);
                            setCompatModel(preset.defaultModel);
                            setCompatVerifyResult(null);
                            setDiscoveredCompatModels([]);
                          }}
                          className={`px-3 py-1.5 rounded-xl text-xs font-semibold border transition-colors cursor-pointer ${
                            isSelected
                              ? "bg-violet-500/20 border-violet-500/60 text-violet-200"
                              : "bg-slate-900 border-slate-800 text-slate-300 hover:border-slate-600"
                          }`}
                        >
                          {preset.label} {isSelected ? "✓" : ""}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div>
                  <span className="text-[10px] uppercase tracking-wider font-semibold text-slate-500 block mb-1.5">
                    Local Servers (Free · No API Key Needed)
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {LOCAL_PRESETS.map((preset) => {
                      const isSelected = normalizedCompatUrl === preset.baseUrl;
                      return (
                        <button
                          key={preset.id}
                          type="button"
                          onClick={() => {
                            setCompatBaseUrl(preset.baseUrl);
                            setCompatModel(preset.defaultModel);
                            setCompatVerifyResult(null);
                            setDiscoveredCompatModels([]);
                          }}
                          className={`px-3 py-1.5 rounded-xl text-xs font-semibold border transition-colors cursor-pointer ${
                            isSelected
                              ? "bg-violet-500/20 border-violet-500/60 text-violet-200"
                              : "bg-slate-900 border-slate-800 text-slate-300 hover:border-slate-600"
                          }`}
                        >
                          {preset.label} {isSelected ? "✓" : ""}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
              {activePreset?.hint && (
                <p className="text-[11px] text-violet-200/80 bg-violet-500/10 border border-violet-500/20 rounded-xl px-3 py-2">
                  {activePreset.hint}
                </p>
              )}
            </div>

            {/* Step 2: Server URL & API Key */}
            <div className="space-y-2.5 pt-3 border-t border-slate-800/80">
              <div className="text-xs font-semibold text-slate-200">Step 2 · Connection &amp; API Key</div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div className="min-w-0">
                  <label className="text-[11px] font-medium text-slate-300 block mb-1">
                    Server Base URL <span className="text-slate-500">(incl. /v1)</span>
                  </label>
                  <input
                    type="text"
                    value={compatBaseUrl}
                    onChange={(e) => {
                      setCompatBaseUrl(e.target.value);
                      setCompatVerifyResult(null);
                    }}
                    placeholder="https://api.anthropic.com/v1"
                    className="w-full min-w-0 bg-slate-950 border border-slate-800 rounded-xl px-3 py-2.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-violet-500 font-mono"
                  />
                  <span className="text-[10px] text-slate-500 mt-1 block">
                    Auto-filled when you pick a preset above.
                  </span>
                </div>

                <div className="min-w-0">
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <label className="text-[11px] font-medium text-slate-300 truncate">
                      {isLocalCompatUrl ? "API Key (Optional — blank for local)" : "API Key"}
                    </label>
                    {hasCompatKey && (
                      <div className="flex items-center gap-1.5 shrink-0">
                        {clearCompatKey ? (
                          <>
                            <span className="text-[10px] text-amber-300 font-semibold">Will clear</span>
                            <button
                              type="button"
                              onClick={() => setClearCompatKey(false)}
                              className="text-[10px] font-semibold text-slate-300 hover:text-white underline cursor-pointer"
                            >
                              Undo
                            </button>
                          </>
                        ) : (
                          <>
                            <span className="text-[10px] text-violet-300 font-semibold">✓ Saved</span>
                            <button
                              type="button"
                              onClick={() => {
                                setClearCompatKey(true);
                                setCompatKey("");
                                setCompatVerifyResult(null);
                              }}
                              className="inline-flex items-center gap-0.5 text-[10px] font-semibold text-red-300 hover:text-red-200 underline cursor-pointer"
                              title="Remove saved Custom Provider API key when you click Save"
                            >
                              <Trash2 className="w-2.5 h-2.5" />
                              <span>Clear</span>
                            </button>
                          </>
                        )}
                      </div>
                    )}
                  </div>
                  <input
                    type="password"
                    value={compatKey}
                    onChange={(e) => {
                      setCompatKey(e.target.value);
                      if (e.target.value) setClearCompatKey(false);
                      setCompatVerifyResult(null);
                    }}
                    placeholder={
                      hasCompatKey
                        ? "Key saved (enter to replace)"
                        : isLocalCompatUrl
                        ? "Leave blank for local server"
                        : "sk-... / sk-ant-..."
                    }
                    className="w-full min-w-0 bg-slate-950 border border-slate-800 rounded-xl px-3 py-2.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-violet-500 font-mono"
                  />
                </div>
              </div>
            </div>

            {/* Step 3: Model & Test Connection (Full-width row — fixes overlap bug) */}
            <div className="space-y-2.5 pt-3 border-t border-slate-800/80">
              <div className="text-xs font-semibold text-slate-200">Step 3 · Model &amp; Test Connection</div>
              <div className="flex flex-col sm:flex-row sm:items-center gap-2">
                <input
                  type="text"
                  value={compatModel}
                  onChange={(e) => setCompatModel(e.target.value)}
                  placeholder="e.g. claude-sonnet-5-6 or gpt-4.1-mini"
                  aria-label="Custom Provider Model Name"
                  className="flex-1 min-w-0 bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-violet-500 font-mono"
                />
                <button
                  type="button"
                  onClick={handleVerifyCompat}
                  disabled={isVerifyingCompat}
                  className="shrink-0 px-4 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-100 border border-slate-700 whitespace-nowrap cursor-pointer disabled:opacity-50"
                >
                  {isVerifyingCompat ? "Testing..." : "⚡ Test Connection"}
                </button>
              </div>
              <p className="text-[11px] text-slate-500">
                Click <strong className="text-slate-400">Test Connection</strong> to auto-discover models from your server, or click a chip below (no manual typing needed).
              </p>

              {(() => {
                const presetModels = activePreset?.quickModels || [];
                const chips =
                  discoveredCompatModels.length > 0 ? discoveredCompatModels.slice(0, 12) : presetModels;
                if (chips.length === 0) return null;
                return (
                  <div className="space-y-1.5">
                    <span className="text-[11px] text-slate-400 font-medium">
                      {discoveredCompatModels.length > 0
                        ? "Discovered Models (Click to Select):"
                        : "Suggested Models (Click to Select):"}
                    </span>
                    <div className="flex flex-wrap gap-1.5">
                      {chips.map((m) => (
                        <button
                          key={m}
                          type="button"
                          onClick={() => setCompatModel(m)}
                          className={`px-2.5 py-1 rounded-lg text-[11px] font-mono border cursor-pointer transition-colors ${
                            compatModel === m
                              ? "bg-violet-500/20 border-violet-500/50 text-violet-200 font-semibold"
                              : "bg-slate-900 border-slate-800 text-slate-400 hover:text-slate-200"
                          }`}
                        >
                          {m} {compatModel === m ? "✓" : ""}
                        </button>
                      ))}
                    </div>
                  </div>
                );
              })()}

              {compatVerifyResult && (
                <div
                  className={`p-2.5 rounded-xl text-xs flex items-center gap-2 ${
                    compatVerifyResult.valid
                      ? "bg-emerald-500/10 text-emerald-300 border border-emerald-500/20"
                      : "bg-red-500/10 text-red-300 border border-red-500/20"
                  }`}
                >
                  {compatVerifyResult.valid ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                  ) : (
                    <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />
                  )}
                  <span>{compatVerifyResult.valid ? compatVerifyResult.message : compatVerifyResult.error}</span>
                </div>
              )}
            </div>

            {/* Collapsible Local LLM Quick-Start Guide */}
            <div className="rounded-xl border border-slate-800 bg-slate-950/60 overflow-hidden">
              <button
                type="button"
                onClick={() => setShowLocalGuide((prev) => !prev)}
                className="w-full px-3.5 py-2.5 flex items-center justify-between text-xs font-semibold text-slate-300 hover:text-white cursor-pointer"
              >
                <span className="flex items-center gap-2">
                  <BookOpen className="w-3.5 h-3.5 text-emerald-400" />
                  <span>How to Connect a Local LLM (LM Studio · vLLM)</span>
                </span>
                {showLocalGuide ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
              </button>
              {showLocalGuide && (
                <div className="px-3.5 pb-3.5 pt-2.5 text-[11px] text-slate-400 space-y-2 border-t border-slate-800/80 leading-relaxed">
                  <p>
                    <strong className="text-emerald-300">Ollama (Easiest):</strong> Switch to the{" "}
                    <span className="text-slate-200">100% Offline</span> tab above to manage local Ollama models directly.
                  </p>
                  <p>
                    <strong className="text-violet-300">LM Studio:</strong> Load a model → open <em>Model Server</em> and toggle <em>Status: Running</em> ON → pick the <em>LM Studio</em> preset (<code className="text-violet-200 font-mono">http://localhost:1234/v1</code>) → click <em>Test Connection</em> → click your loaded model chip (e.g. <code className="text-violet-200 font-mono">qwen/qwen3.5-9b</code>) → click <em>Save</em>.
                  </p>
                  <p>
                    <strong className="text-blue-300">vLLM:</strong> Run <code className="text-blue-200 font-mono">vllm serve Qwen/Qwen2.5-7B-Instruct --port 8001</code> → pick the <em>vLLM</em> preset → click <em>Test Connection</em>.
                  </p>
                  <p className="text-slate-500">
                    Tip: In Docker Compose, replace <code className="font-mono text-slate-400">localhost</code> with <code className="font-mono text-slate-400">host.docker.internal</code>.
                  </p>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Tab 3: 100% Offline (Local Ollama) */}
        {appMode === "offline" && (
          <div className="space-y-4 rounded-2xl border border-slate-800/80 bg-slate-950/40 p-4 md:p-5">
            <div className="flex items-start justify-between gap-2 flex-wrap">
              <p className="text-xs text-slate-400 leading-relaxed flex-1 min-w-[200px]">
                Runs <strong className="text-emerald-300">100% privately</strong> on your machine via Ollama — zero cloud calls and <strong className="text-slate-200">$0.00</strong> cost.
              </p>

              {ollamaStatus && (
                <div className="flex items-center gap-1.5 text-[11px] font-mono shrink-0">
                  {ollamaStatus.running ? (
                    isOfflineReady ? (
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

            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <label className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                  <Cpu className="w-3.5 h-3.5 text-emerald-400" />
                  <span>Step 1 · Select or Download Ollama Model</span>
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

            {ollamaStatus?.running && ollamaStatus.installed_models && ollamaStatus.installed_models.length > 0 && (
              <div className="space-y-1.5">
                <span className="text-[11px] text-slate-400 font-medium">
                  Installed Local Models (Click to Select):
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {ollamaStatus.installed_models.map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setLocalModel(m)}
                      className={`px-2.5 py-1 rounded-lg text-[11px] font-mono transition-all cursor-pointer ${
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
              <div className="flex items-center justify-between gap-2 flex-wrap">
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
        )}

        {/* Shared Optional Section: Web Search (Tavily) */}
        <div className="rounded-2xl border border-slate-800 bg-slate-950/50 overflow-hidden">
          <button
            type="button"
            onClick={() => setShowWebSearch((prev) => !prev)}
            className="w-full px-4 py-3 flex items-center justify-between gap-2 text-xs font-semibold text-slate-300 hover:text-white cursor-pointer"
          >
            <span className="flex items-center gap-2 min-w-0">
              <Globe className="w-4 h-4 text-indigo-400 shrink-0" />
              <span className="truncate">Live Web Search Key (Tavily — Optional)</span>
            </span>
            <span className="flex items-center gap-2 shrink-0">
              {clearTavilyKey ? (
                <span className="text-[10px] text-amber-300 font-semibold bg-amber-500/10 px-2 py-0.5 rounded-full border border-amber-500/30">
                  Will clear on Save
                </span>
              ) : hasTavilyKey ? (
                <span className="text-[10px] text-indigo-300 font-semibold bg-indigo-500/10 px-2 py-0.5 rounded-full border border-indigo-500/20">
                  ✓ Tavily Configured
                </span>
              ) : (
                <span className="text-[10px] text-slate-400 font-normal hidden sm:inline">
                  Default: Free DuckDuckGo
                </span>
              )}
              {showWebSearch ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
            </span>
          </button>

          {showWebSearch && (
            <div className="px-4 pb-4 pt-3 border-t border-slate-800/80 space-y-2">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <p className="text-[11px] text-slate-400">
                  Optional upgrade for higher-quality web search results. When blank, free DuckDuckGo search is used automatically.
                </p>
                {hasTavilyKey && (
                  <div className="flex items-center gap-1.5">
                    {clearTavilyKey ? (
                      <button
                        type="button"
                        onClick={() => setClearTavilyKey(false)}
                        className="text-[10px] font-semibold text-slate-300 hover:text-white underline cursor-pointer"
                      >
                        Undo Clear
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => {
                          setClearTavilyKey(true);
                          setTavilyKey("");
                        }}
                        className="inline-flex items-center gap-1 text-[10px] font-semibold text-red-300 hover:text-red-200 px-2 py-0.5 rounded-full bg-red-950/30 border border-red-900/40 hover:border-red-500/40 cursor-pointer"
                        title="Remove saved Tavily API key when you click Save"
                      >
                        <Trash2 className="w-2.5 h-2.5" />
                        <span>Clear Key</span>
                      </button>
                    )}
                  </div>
                )}
              </div>
              <input
                type="password"
                value={tavilyKey}
                onChange={(e) => {
                  setTavilyKey(e.target.value);
                  if (e.target.value) setClearTavilyKey(false);
                }}
                placeholder={
                  hasTavilyKey
                    ? "Key is saved (enter new key to replace)"
                    : "Optional: tvly-... (leave blank for free DuckDuckGo)"
                }
                className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:border-indigo-500 font-mono"
              />
            </div>
          )}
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
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-300 transition-all cursor-pointer"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={handleSave}
            disabled={isSaving}
            className={`flex items-center gap-1.5 px-5 py-2 rounded-xl text-xs font-semibold text-white transition-all shadow-lg cursor-pointer disabled:opacity-50 ${saveButtonStyle}`}
          >
            {savedSuccess ? (
              <>
                <Check className="w-4 h-4 text-white" />
                <span>Saved!</span>
              </>
            ) : (
              <>
                <Save className="w-4 h-4" />
                <span>{saveButtonLabel}</span>
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
};
