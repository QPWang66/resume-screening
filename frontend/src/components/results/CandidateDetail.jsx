import React, { useState } from 'react';
import { X, Check, ArrowLeft, Download, Award, AlertTriangle } from 'lucide-react';
import { motion } from 'framer-motion';
import DecisionButtons from './DecisionButtons';
import { stripExt } from '../../format';
import { API_BASE } from '../../config';

export default function CandidateDetail({ candidate, sessionId, onClose, onUpdate }) {
    const [notes, setNotes] = useState(candidate?.notes || '');
    const [questions, setQuestions] = useState(candidate?.interview_questions || null);
    const [qLoading, setQLoading] = useState(false);
    const [qError, setQError] = useState('');

    if (!candidate) return null;

    const saveNotes = () => {
        if (notes !== (candidate.notes || '')) onUpdate(candidate.id, { notes });
    };

    const suggestQuestions = async () => {
        setQLoading(true);
        setQError('');
        try {
            const res = await fetch(`${API_BASE}/screening/${sessionId}/candidate/${candidate.id}/interview-questions`, { method: 'POST' });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not generate questions. Try again.');
            setQuestions(data.questions);
        } catch (e) {
            setQError(e.message || 'Could not generate questions. Try again.');
        } finally {
            setQLoading(false);
        }
    };

    return (
        <motion.div
            initial={{ opacity: 0, scale: 0.98 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 0.98 }}
            className="fixed inset-0 z-50 overflow-y-auto bg-background/95 backdrop-blur-md flex items-center justify-center p-4 md:p-8"
        >
            <div className="bg-white w-full max-w-6xl rounded-3xl border-2 border-secondary overflow-hidden shadow-sharp-lg flex flex-col max-h-[90vh]">
                {/* Header */}
                <div className="p-6 md:p-8 border-b-2 border-secondary/10 flex justify-between items-start bg-secondary/5">
                    <div>
                        <button
                            onClick={onClose}
                            className="flex items-center gap-2 text-secondary/60 hover:text-primary transition-colors font-mono text-xs uppercase tracking-wider mb-4"
                        >
                            <ArrowLeft className="w-3 h-3" /> Back to Dashboard
                        </button>
                        <h1 className="text-4xl md:text-5xl font-display font-semibold text-secondary mb-2">
                            {stripExt(candidate.filename)}
                        </h1>
                        <div className="flex items-center gap-4">
                            {candidate.passed_dealbreakers ? (
                                <span className="inline-flex items-center gap-2 px-3 py-1 bg-accent-green text-white rounded-full text-sm font-bold tracking-wide shadow-sm">
                                    <Check className="w-4 h-4" /> QUALIFIED CANDIDATE
                                </span>
                            ) : (
                                <span className="inline-flex items-center gap-2 px-3 py-1 bg-accent-red text-white rounded-full text-sm font-bold tracking-wide shadow-sm">
                                    <X className="w-4 h-4" /> REJECTED
                                </span>
                            )}
                            <div className="h-6 w-px bg-secondary/20" />
                            <span className="font-mono text-secondary/60">ID: {candidate.id.slice(0, 8)}</span>
                        </div>
                    </div>

                    <div className="text-right hidden md:block">
                        <div className="font-mono text-xs text-secondary/40 mb-1">FINAL SCORE</div>
                        <div className={`text-6xl font-bold ${candidate.final_score >= 80 ? 'text-accent-green' :
                                candidate.final_score >= 60 ? 'text-accent-yellow' : 'text-accent-red'
                            }`}>
                            {candidate.final_score || 0}
                        </div>
                    </div>
                </div>

                {/* Content Grid */}
                <div className="flex-1 overflow-y-auto p-8 grid grid-cols-1 md:grid-cols-12 gap-8 custom-scrollbar bg-white">
                    {/* Main Profil */}
                    <div className="md:col-span-8 space-y-10">
                        {candidate.rejection_reason && (
                            <div className="p-6 bg-accent-red/5 border-l-4 border-accent-red rounded-r-xl">
                                <h3 className="font-bold text-accent-red mb-1 uppercase tracking-wider flex items-center gap-2">
                                    <AlertTriangle className="w-5 h-5" /> Dealbreaker Detected
                                </h3>
                                <p className="text-secondary font-medium leading-relaxed">{candidate.rejection_reason}</p>
                            </div>
                        )}

                        <div className="prose prose-lg max-w-none">
                            <h3 className="font-serif text-2xl text-secondary mb-4">Executive Summary</h3>
                            <p className="text-secondary/80 leading-loose border-l-2 border-primary/30 pl-6 italic">
                                "{candidate.one_liner}"
                            </p>
                        </div>

                        <div className="space-y-6">
                            <h3 className="font-serif text-2xl text-secondary flex items-center gap-3">
                                <Award className="w-6 h-6 text-primary" /> Evaluation Breakdown
                            </h3>
                            <div className="grid gap-4">
                                {candidate.category_scores && Object.entries(candidate.category_scores).map(([key, val]) => (
                                    <div key={key} className="bg-background p-6 rounded-2xl border border-secondary/10 hover:border-secondary/30 transition-colors group">
                                        <div className="flex justify-between items-baseline mb-3">
                                            <span className="font-bold text-lg text-secondary capitalize">{key.replace(/_/g, ' ')}</span>
                                            <div className="flex items-center gap-2">
                                                <div className="h-2 w-24 bg-secondary/10 rounded-full overflow-hidden">
                                                    <div
                                                        className={`h-full rounded-full ${val.score > 70 ? 'bg-accent-green' : 'bg-accent-yellow'}`}
                                                        style={{ width: `${val.score}%` }}
                                                    />
                                                </div>
                                                <span className="font-mono font-bold text-lg w-8 text-right">{val.score}</span>
                                            </div>
                                        </div>
                                        <p className="text-sm text-secondary/70 leading-relaxed font-light">"{val.evidence}"</p>
                                    </div>
                                ))}
                            </div>
                            {candidate.unverified_evidence?.length > 0 && (
                                <div className="bg-accent-yellow/20 border border-accent-yellow p-5 rounded-2xl space-y-2">
                                    <p className="font-bold text-secondary text-sm">⚠ The AI quoted text that isn't in this resume. Check these points:</p>
                                    <ul className="list-disc pl-5 space-y-1 text-sm text-secondary/80">
                                        {candidate.unverified_evidence.map((q, i) => <li key={i}>"{q}"</li>)}
                                    </ul>
                                </div>
                            )}
                        </div>
                    </div>

                    {/* Sidebar */}
                    <div className="md:col-span-4 space-y-6">
                        <div className="bg-background p-6 rounded-2xl border-2 border-secondary shadow-sharp-sm space-y-4">
                            <h3 className="font-bold text-secondary font-mono text-sm uppercase tracking-wider border-b border-secondary/10 pb-2">Your Decision</h3>
                            <DecisionButtons size="lg" value={candidate.decision} onChange={(decision) => onUpdate(candidate.id, { decision })} />
                            <label htmlFor="candidate-notes" className="block text-xs font-mono text-secondary/60 uppercase tracking-wider">Notes</label>
                            <textarea
                                id="candidate-notes"
                                rows={4}
                                maxLength={5000}
                                value={notes}
                                onChange={(e) => setNotes(e.target.value)}
                                onBlur={saveNotes}
                                placeholder="Phone screen booked, salary expectations, referral…"
                                className="w-full p-3 bg-white rounded-xl border-2 border-secondary/10 focus:border-primary focus:outline-none text-sm resize-y"
                            />
                            <p className="text-xs text-secondary/40">Saved when you click away. Included in the CSV export.</p>
                        </div>
                        <div className="bg-background p-6 rounded-2xl border-2 border-secondary/10 shadow-sharp-sm space-y-4">
                            <h3 className="font-bold text-secondary font-mono text-sm uppercase tracking-wider border-b border-secondary/10 pb-2">Interview questions</h3>
                            <button
                                onClick={suggestQuestions}
                                disabled={qLoading}
                                className="px-4 py-2 bg-primary text-white rounded-xl text-sm font-bold disabled:opacity-50"
                            >
                                {qLoading ? 'Generating…' : questions?.length ? 'Regenerate' : 'Suggest interview questions'}
                            </button>
                            {qError && <p className="text-sm text-accent-red" role="alert">{qError}</p>}
                            {questions?.length > 0 && (
                                <ol className="list-decimal pl-5 space-y-3">
                                    {questions.map((q, i) => (
                                        <li key={i} className="text-sm">
                                            <span className="font-bold text-secondary">{q.question}</span>
                                            {q.why && <p className="text-secondary/60 mt-1">{q.why}</p>}
                                        </li>
                                    ))}
                                </ol>
                            )}
                        </div>
                        <div className="bg-background p-6 rounded-2xl border-2 border-secondary/10 shadow-sharp-sm">
                            <h3 className="font-bold text-secondary mb-6 font-mono text-sm uppercase tracking-wider border-b border-secondary/10 pb-2">Key Strengths</h3>
                            <ul className="space-y-4">
                                {candidate.highlights?.map((h, i) => (
                                    <li key={i} className="flex gap-3 text-sm text-secondary/80 leading-relaxed group">
                                        <Check className="w-4 h-4 text-accent-green shrink-0 mt-1" />
                                        <span>{h}</span>
                                    </li>
                                ))}
                            </ul>
                        </div>
                        <div className="bg-background p-6 rounded-2xl border-2 border-secondary/10 shadow-sharp-sm">
                            <h3 className="font-bold text-secondary mb-6 font-mono text-sm uppercase tracking-wider border-b border-secondary/10 pb-2">Areas of Concern</h3>
                            <ul className="space-y-4">
                                {candidate.concerns?.map((h, i) => (
                                    <li key={i} className="flex gap-3 text-sm text-secondary/80 leading-relaxed">
                                        <X className="w-4 h-4 text-accent-red shrink-0 mt-1" />
                                        <span>{h}</span>
                                    </li>
                                ))}
                            </ul>
                        </div>
                    </div>
                </div>
            </div>
        </motion.div>
    );
}
