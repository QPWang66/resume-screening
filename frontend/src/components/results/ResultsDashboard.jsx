import React, { useState } from 'react';
import { FileText, Download, Filter, Search, BarChart3, SlidersHorizontal, AlertTriangle, Zap, DollarSign, Hash, EyeOff } from 'lucide-react';
import CandidateCard from './CandidateCard';
import { API_BASE } from '../../config';

function calculateCost(session) {
    const inputTokens = session.total_input_tokens || 0;
    const outputTokens = session.total_output_tokens || 0;
    const cacheCreationTokens = session.total_cache_creation_tokens || 0;
    const cacheReadTokens = session.total_cache_read_tokens || 0;

    const pricing = session.pricing;
    const tokens = {
        input: inputTokens,
        output: outputTokens,
        cacheCreation: cacheCreationTokens,
        cacheRead: cacheReadTokens,
    };
    if (!pricing) {
        return { priced: false, totalTokens: inputTokens + outputTokens + cacheCreationTokens + cacheReadTokens, savings: 0, tokens };
    }

    // Missing cache prices count as 0 cost for that bucket
    const inputCost = (inputTokens / 1_000_000) * pricing.input;
    const outputCost = (outputTokens / 1_000_000) * pricing.output;
    const cacheWriteCost = (cacheCreationTokens / 1_000_000) * (pricing.cache_write ?? 0);
    const cacheReadCost = (cacheReadTokens / 1_000_000) * (pricing.cache_read ?? 0);

    // What we would have paid without caching (cache reads would have been full input price)
    const costWithoutCache = inputCost + outputCost + ((cacheReadTokens / 1_000_000) * pricing.input);
    const actualCost = inputCost + outputCost + cacheWriteCost + cacheReadCost;
    const savings = pricing.cache_read != null ? costWithoutCache - actualCost : 0;

    return {
        priced: true,
        total: actualCost,
        savings: savings > 0 ? savings : 0,
        breakdown: {
            input: inputCost,
            output: outputCost,
            cacheWrite: cacheWriteCost,
            cacheRead: cacheReadCost,
        },
        tokens: {
            input: inputTokens,
            output: outputTokens,
            cacheCreation: cacheCreationTokens,
            cacheRead: cacheReadTokens,
        }
    };
}

export default function ResultsDashboard({ results, onExport, onSelectCandidate, onUpdateCandidate, sessionId }) {
    const { candidates, session } = results;
    const [filterMode, setFilterMode] = useState('all'); // all, qualified, rejected, skipped
    const [showCostDetails, setShowCostDetails] = useState(false);

    // Count skipped candidates
    const skippedCount = candidates.filter(c => c.skipped).length;
    const processedCount = candidates.filter(c => !c.skipped).length;
    const rejectedCount = processedCount - session.qualified_count;
    // Rank is the position in the full ranking, so it doesn't change when a filter is applied
    const rankOf = new Map(candidates.filter(c => !c.skipped).map((c, i) => [c.id, i + 1]));
    const shortlistedCount = candidates.filter(c => c.decision === 'shortlist').length;

    // Calculate costs
    const cost = calculateCost(session);
    const hasCacheSavings = cost.savings > 0.001;

    const filteredCandidates = candidates.filter(c => {
        if (filterMode === 'qualified') return c.passed_dealbreakers && !c.skipped;
        if (filterMode === 'rejected') return !c.passed_dealbreakers && !c.skipped;
        if (filterMode === 'skipped') return c.skipped;
        if (filterMode === 'shortlisted') return c.decision === 'shortlist';
        return true;
    });

    return (
        <div className="max-w-7xl mx-auto space-y-8 pb-32 animate-enter">
            {/* Header */}
            <div className="flex flex-col md:flex-row md:items-end justify-between gap-6 border-b-2 border-secondary/10 pb-8">
                <div>
                    <p className="font-mono text-sm text-secondary/50 uppercase tracking-widest mb-2 flex items-center gap-2">
                        {session.title || 'Screening Complete'}
                        {session.blind_mode && (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border border-secondary/20 text-xs normal-case tracking-normal">
                                <EyeOff className="w-3 h-3" /> Blind
                            </span>
                        )}
                    </p>
                    <h1 className="text-5xl font-display font-semibold text-secondary">
                        Found <span className="text-primary">{session.qualified_count}</span> <br />
                        Matches
                    </h1>
                    {skippedCount > 0 && (
                        <p className="text-sm text-accent-yellow mt-2 flex items-center gap-1">
                            <AlertTriangle className="w-4 h-4" />
                            {skippedCount} resume{skippedCount > 1 ? 's' : ''} could not be processed
                        </p>
                    )}
                </div>

                <div className="flex gap-4 items-start">
                    {/* Cost Summary Badge */}
                    <div
                        className="bg-white border border-secondary/20 rounded-xl p-3 shadow-sm cursor-pointer hover:shadow-md transition-shadow"
                        onClick={() => setShowCostDetails(!showCostDetails)}
                    >
                        <div className="flex items-center gap-2 text-sm">
                            {cost.priced
                                ? <DollarSign className="w-4 h-4 text-secondary/60" />
                                : <Hash className="w-4 h-4 text-secondary/60" />}
                            <span className="font-mono font-bold text-secondary">
                                {cost.priced ? `$${cost.total.toFixed(4)}` : `${cost.totalTokens.toLocaleString()} tokens`}
                            </span>
                            {hasCacheSavings && (
                                <span className="text-xs text-accent-green flex items-center gap-1">
                                    <Zap className="w-3 h-3" />
                                    saved ${cost.savings.toFixed(4)}
                                </span>
                            )}
                        </div>
                        {showCostDetails && (
                            <div className="mt-2 pt-2 border-t border-secondary/10 text-xs text-secondary/60 space-y-1">
                                <div className="flex justify-between gap-4">
                                    <span>Input tokens:</span>
                                    <span className="font-mono">{cost.tokens.input.toLocaleString()}</span>
                                </div>
                                <div className="flex justify-between gap-4">
                                    <span>Output tokens:</span>
                                    <span className="font-mono">{cost.tokens.output.toLocaleString()}</span>
                                </div>
                                {cost.tokens.cacheCreation > 0 && (
                                    <div className="flex justify-between gap-4">
                                        <span>Cache write:</span>
                                        <span className="font-mono">{cost.tokens.cacheCreation.toLocaleString()}</span>
                                    </div>
                                )}
                                {cost.tokens.cacheRead > 0 && (
                                    <div className="flex justify-between gap-4 text-accent-green">
                                        <span>Cache hits:</span>
                                        <span className="font-mono">{cost.tokens.cacheRead.toLocaleString()}</span>
                                    </div>
                                )}
                            </div>
                        )}
                    </div>

                    <button
                        onClick={() => window.open(`${API_BASE}/screening/${sessionId}/report`, '_blank')}
                        className="py-2 px-6 text-sm font-medium rounded-xl bg-white text-secondary border-2 border-secondary transition-all duration-200 hover:-translate-y-1 hover:shadow-sharp flex items-center gap-2"
                    >
                        <FileText className="w-4 h-4" />
                        <span>Shortlist report</span>
                    </button>

                    <button
                        onClick={onExport}
                        className="btn-primary py-2 px-6 text-sm shadow-sharp hover:shadow-sharp-lg flex items-center gap-2"
                    >
                        <Download className="w-4 h-4" />
                        <span>EXPORT CSV</span>
                    </button>
                </div>
            </div>

            {/* Main Content */}
            <div className="space-y-8">
                {/* Pool summary */}
                {results.insights?.summary && (
                    <div className="bg-white rounded-xl border border-secondary/20 p-5 shadow-sm space-y-3">
                        <h3 className="text-sm font-bold uppercase tracking-wide text-secondary/60">Pool summary</h3>
                        <p className="text-secondary">{results.insights.summary}</p>
                        {results.insights.common_gaps?.length > 0 && (
                            <div className="flex flex-wrap items-center gap-2">
                                <span className="text-xs font-bold text-secondary/60">Common gaps:</span>
                                {results.insights.common_gaps.map((gap, i) => (
                                    <span key={i} className="px-2 py-0.5 rounded-full text-xs bg-secondary/10 text-secondary">{gap}</span>
                                ))}
                            </div>
                        )}
                        {results.insights.standouts?.length > 0 && (
                            <ul className="list-disc pl-5 text-sm text-secondary/80 space-y-1">
                                {results.insights.standouts.map((s, i) => <li key={i}>{s}</li>)}
                            </ul>
                        )}
                    </div>
                )}

                {/* Filter Bar */}
                <div className="flex flex-wrap items-center gap-2">
                    <div className="bg-white rounded-full border border-secondary/20 p-1 flex items-center shadow-sm flex-wrap">
                        <button
                            onClick={() => setFilterMode('all')}
                            className={`px-4 py-2 rounded-full text-sm font-bold transition-all ${filterMode === 'all' ? 'bg-secondary text-white' : 'text-secondary/60 hover:text-secondary'}`}
                        >
                            ALL <span className="text-xs opacity-60 ml-1 font-mono">({candidates.length})</span>
                        </button>
                        <button
                            onClick={() => setFilterMode('qualified')}
                            className={`px-4 py-2 rounded-full text-sm font-bold transition-all ${filterMode === 'qualified' ? 'bg-accent-green text-white' : 'text-secondary/60 hover:text-accent-green'}`}
                        >
                            QUALIFIED <span className="text-xs opacity-60 ml-1 font-mono">({session.qualified_count})</span>
                        </button>
                        <button
                            onClick={() => setFilterMode('rejected')}
                            className={`px-4 py-2 rounded-full text-sm font-bold transition-all ${filterMode === 'rejected' ? 'bg-accent-red text-white' : 'text-secondary/60 hover:text-accent-red'}`}
                        >
                            REJECTED <span className="text-xs opacity-60 ml-1 font-mono">({rejectedCount})</span>
                        </button>
                        <button
                            onClick={() => setFilterMode('shortlisted')}
                            className={`px-4 py-2 rounded-full text-sm font-bold transition-all ${filterMode === 'shortlisted' ? 'bg-primary text-white' : 'text-secondary/60 hover:text-primary'}`}
                        >
                            MY SHORTLIST <span className="text-xs opacity-60 ml-1 font-mono">({shortlistedCount})</span>
                        </button>
                        {skippedCount > 0 && (
                            <button
                                onClick={() => setFilterMode('skipped')}
                                className={`px-4 py-2 rounded-full text-sm font-bold transition-all ${filterMode === 'skipped' ? 'bg-accent-yellow text-white' : 'text-secondary/60 hover:text-accent-yellow'}`}
                            >
                                SKIPPED <span className="text-xs opacity-60 ml-1 font-mono">({skippedCount})</span>
                            </button>
                        )}
                    </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-3 gap-6">
                    {filteredCandidates.map((c) => (
                        <CandidateCard
                            key={c.id}
                            candidate={c}
                            rank={c.skipped ? null : rankOf.get(c.id)}
                            onClick={() => !c.skipped && onSelectCandidate(c.id)}
                            onDecide={(decision) => onUpdateCandidate(c.id, { decision })}
                            sessionId={sessionId}
                        />
                    ))}
                </div>

                {filteredCandidates.length === 0 && (
                    <div className="py-32 flex flex-col items-center justify-center border-2 border-dashed border-secondary/10 rounded-3xl bg-white/30 text-center">
                        <SlidersHorizontal className="w-12 h-12 text-secondary/20 mb-4" />
                        <p className="font-serif text-xl text-secondary">No candidates match this filter.</p>
                        <p className="text-secondary/50 mt-1">Try adjusting criteria or viewing all.</p>
                    </div>
                )}
            </div>
        </div>
    );
}
