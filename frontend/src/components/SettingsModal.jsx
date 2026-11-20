import React, { useState, useEffect } from 'react';
import { X, Check, AlertCircle, Loader2, Cloud, Server, KeyRound, RefreshCw } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { API_BASE, API_ROOT } from '../config';

const DEFAULT_ANTHROPIC_MODEL = 'claude-sonnet-5-5';

const PROVIDERS = [
    { id: 'anthropic', label: 'Anthropic', hint: 'Claude via API', icon: Cloud },
    { id: 'openai', label: 'Local / OpenAI-compatible', hint: 'Ollama, LM Studio, vLLM', icon: Server },
];

const inputClass =
    'w-full px-4 py-3 bg-background/50 rounded-xl border-2 border-transparent focus:border-primary focus:bg-white focus:outline-none transition-all font-mono text-sm';

const Label = ({ children }) => (
    <label className="block text-[11px] font-mono uppercase tracking-wider text-secondary-dim mb-2">{children}</label>
);

export default function SettingsModal({ isOpen, onClose }) {
    const [config, setConfig] = useState({ provider: 'openai', model: '', base_url: '', api_key: '' });
    const [hasKey, setHasKey] = useState(false);
    const [isLoading, setIsLoading] = useState(false);
    const [isSaving, setIsSaving] = useState(false);
    const [error, setError] = useState(null);
    const [models, setModels] = useState([]);
    const [modelsLoading, setModelsLoading] = useState(false);

    // Load saved config when opened
    useEffect(() => {
        if (!isOpen) return;
        setError(null);
        setIsLoading(true);
        fetch(`${API_BASE}/config/llm`)
            .then(r => r.json())
            .then(data => {
                setConfig({ provider: data.provider, model: data.model, base_url: data.base_url || '', api_key: '' });
                setHasKey(Boolean(data.api_key));
            })
            .catch(() => setError('Could not reach the backend.'))
            .finally(() => setIsLoading(false));
    }, [isOpen]);

    // Load models for whichever provider is selected (without saving)
    const loadModels = async () => {
        setModelsLoading(true);
        try {
            const params = new URLSearchParams({ provider: config.provider });
            if (config.provider === 'openai' && config.base_url) params.set('base_url', config.base_url);
            const res = await fetch(`${API_BASE}/config/llm/models?${params}`);
            setModels(res.ok ? await res.json() : []);
        } catch {
            setModels([]);
        } finally {
            setModelsLoading(false);
        }
    };

    useEffect(() => {
        if (isOpen && !isLoading) loadModels();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [isOpen, isLoading, config.provider]);

    useEffect(() => {
        const onKey = e => e.key === 'Escape' && onClose();
        if (isOpen) window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [isOpen, onClose]);

    const handleSave = async () => {
        setIsSaving(true);
        setError(null);
        try {
            const res = await fetch(`${API_BASE}/config/llm`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(config),
            });
            if (!res.ok) {
                const { detail } = await res.json();
                // FastAPI validation errors arrive as an array of { msg }
                const msg = Array.isArray(detail) ? detail.map(d => d.msg.replace(/^Value error, /, '')).join('; ') : detail;
                throw new Error(msg || 'Failed to save');
            }
            window.dispatchEvent(new Event('llm-config-changed'));
            // Catch a mistyped key now rather than on the first screening
            const status = await fetch(`${API_ROOT}/status/llm`).then(r => r.json()).catch(() => ({}));
            if (status.status !== 'online') {
                const err = status.error || '';
                throw new Error(/401|authentication|api.key/i.test(err)
                    ? "That API key didn't work. Copy the whole key again from console.anthropic.com and paste it here."
                    : "Saved, but couldn't reach the AI service. Check your internet connection, then try again.");
            }
            onClose();
        } catch (e) {
            setError(e.message);
        } finally {
            setIsSaving(false);
        }
    };

    const switchProvider = id => {
        if (id === config.provider) return;
        setModels([]);
        setConfig({ ...config, provider: id, model: id === 'anthropic' ? DEFAULT_ANTHROPIC_MODEL : '', api_key: '' });
    };

    return (
        <AnimatePresence>
            {isOpen && (
                <div className="fixed inset-0 z-50 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-labelledby="llm-settings-title">
                    <motion.div
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        exit={{ opacity: 0 }}
                        className="absolute inset-0 bg-secondary/40 backdrop-blur-sm"
                        onClick={onClose}
                    />

                    <motion.div
                        initial={{ opacity: 0, scale: 0.96, y: 12 }}
                        animate={{ opacity: 1, scale: 1, y: 0 }}
                        exit={{ opacity: 0, scale: 0.96, y: 12 }}
                        transition={{ type: 'spring', duration: 0.35, bounce: 0.15 }}
                        className="relative z-10 w-full max-w-lg card-brutal shadow-sharp-lg p-8 max-h-[90vh] overflow-y-auto"
                    >
                        <div className="flex justify-between items-start mb-8">
                            <div>
                                <h2 id="llm-settings-title" className="text-3xl text-secondary">Model Settings</h2>
                                <p className="text-sm text-secondary-dim mt-1">
                                    {!hasKey && config.provider === 'anthropic'
                                        ? 'Paste your Anthropic API key to get started. It is saved on this computer only, so you only do this once.'
                                        : 'Choose which LLM reads the resumes.'}
                                </p>
                            </div>
                            <button onClick={onClose} aria-label="Close" className="p-2 -m-2 rounded-full hover:bg-background transition-colors">
                                <X className="w-5 h-5" />
                            </button>
                        </div>

                        {error && (
                            <div className="mb-6 p-3 rounded-xl bg-accent-red/10 text-accent-red text-sm flex items-center gap-2">
                                <AlertCircle className="w-4 h-4 shrink-0" />
                                {error}
                            </div>
                        )}

                        {isLoading ? (
                            <div className="flex justify-center py-16">
                                <Loader2 className="w-6 h-6 animate-spin text-secondary-dim" />
                            </div>
                        ) : (
                            <div className="space-y-6">
                                {/* Provider */}
                                <div>
                                    <Label>Provider</Label>
                                    <div className="grid grid-cols-2 gap-3">
                                        {PROVIDERS.map(({ id, label, hint, icon: Icon }) => {
                                            const active = config.provider === id;
                                            return (
                                                <button
                                                    key={id}
                                                    onClick={() => switchProvider(id)}
                                                    aria-pressed={active}
                                                    className={`text-left p-4 rounded-xl border-2 transition-all ${active
                                                        ? 'border-secondary bg-secondary text-white shadow-sharp-sm'
                                                        : 'border-secondary/10 hover:border-secondary/40 bg-white'
                                                        }`}
                                                >
                                                    <Icon className={`w-5 h-5 mb-2 ${active ? 'text-primary-light' : 'text-primary'}`} />
                                                    <div className="font-medium text-sm leading-tight">{label}</div>
                                                    <div className={`text-xs mt-0.5 ${active ? 'text-white/60' : 'text-secondary-dim'}`}>{hint}</div>
                                                </button>
                                            );
                                        })}
                                    </div>
                                </div>

                                {/* Base URL */}
                                {config.provider === 'openai' && (
                                    <div>
                                        <Label>Base URL</Label>
                                        <input
                                            type="text"
                                            value={config.base_url}
                                            onChange={e => setConfig({ ...config, base_url: e.target.value })}
                                            onBlur={loadModels}
                                            placeholder="http://localhost:11434/v1"
                                            className={inputClass}
                                        />
                                    </div>
                                )}

                                {/* API key */}
                                <div>
                                    <Label>API key {config.provider === 'openai' && '(optional)'}</Label>
                                    <div className="relative">
                                        <KeyRound className="w-4 h-4 absolute left-4 top-1/2 -translate-y-1/2 text-secondary-dim" />
                                        <input
                                            type="password"
                                            value={config.api_key}
                                            onChange={e => setConfig({ ...config, api_key: e.target.value })}
                                            onBlur={() => config.api_key && loadModels()}
                                            placeholder={hasKey ? '•••••••• saved — leave blank to keep' : config.provider === 'anthropic' ? 'sk-ant-…' : 'Not needed for Ollama'}
                                            className={`${inputClass} pl-11`}
                                        />
                                    </div>
                                </div>

                                {/* Model */}
                                <div>
                                    <div className="flex items-center justify-between">
                                        <Label>Model</Label>
                                        <button
                                            onClick={loadModels}
                                            className="mb-2 text-[11px] font-mono uppercase tracking-wider text-secondary-dim hover:text-primary flex items-center gap-1"
                                        >
                                            <RefreshCw className={`w-3 h-3 ${modelsLoading ? 'animate-spin' : ''}`} /> Refresh
                                        </button>
                                    </div>

                                    {models.length > 0 ? (
                                        <div role="radiogroup" className="max-h-56 overflow-y-auto rounded-xl border-2 border-secondary/10 divide-y divide-secondary/5">
                                            {models.map(m => {
                                                const active = config.model === m;
                                                return (
                                                    <button
                                                        key={m}
                                                        role="radio"
                                                        aria-checked={active}
                                                        onClick={() => setConfig({ ...config, model: m })}
                                                        className={`w-full flex items-center justify-between px-4 py-2.5 font-mono text-sm text-left transition-colors ${active ? 'bg-primary/10 text-primary font-semibold' : 'hover:bg-background/60'
                                                            }`}
                                                    >
                                                        {m}
                                                        {active && <Check className="w-4 h-4" />}
                                                    </button>
                                                );
                                            })}
                                        </div>
                                    ) : (
                                        <>
                                            <input
                                                type="text"
                                                value={config.model}
                                                onChange={e => setConfig({ ...config, model: e.target.value })}
                                                placeholder={config.provider === 'anthropic' ? DEFAULT_ANTHROPIC_MODEL : 'llama3.2'}
                                                className={inputClass}
                                            />
                                            {(hasKey || config.api_key || config.provider === 'openai') && !modelsLoading && <p className="text-xs text-secondary-dim mt-2">
                                                Couldn't list models. Check the {config.provider === 'anthropic' ? 'API key' : 'base URL'}, or type a model ID.
                                            </p>}
                                        </>
                                    )}
                                    {models.length > 0 && config.model && !models.includes(config.model) && (
                                        <p className="text-xs text-accent-yellow mt-2">Current model “{config.model}” isn't in the list — pick one above.</p>
                                    )}
                                </div>

                                <div className="flex justify-end gap-3 pt-2">
                                    <button onClick={onClose} className="px-5 py-3 rounded-xl text-sm font-medium hover:bg-background transition-colors">
                                        Cancel
                                    </button>
                                    <button
                                        onClick={handleSave}
                                        disabled={isSaving || !config.model || (config.provider === 'anthropic' && !hasKey && !config.api_key.trim())}
                                        className="btn-accent px-6 py-3 text-sm gap-2 disabled:opacity-50 disabled:pointer-events-none"
                                    >
                                        {isSaving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Check className="w-4 h-4" />}
                                        Save
                                    </button>
                                </div>
                            </div>
                        )}
                    </motion.div>
                </div>
            )}
        </AnimatePresence>
    );
}
