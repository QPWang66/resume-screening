import React, { useEffect, useState } from 'react';
import { History, Trash2, ChevronRight } from 'lucide-react';
import { API_BASE } from '../config';
import { errorDetail } from '../api';

const STATUS_LABEL = {
    draft: 'Criteria draft',
    queued: 'Queued',
    processing: 'Scoring…',
    completed: 'Done',
    criteria_updated: 'Criteria changed',
    failed: 'Failed',
};

export default function RecentSessions({ onOpen }) {
    const [sessions, setSessions] = useState(null);

    useEffect(() => {
        fetch(`${API_BASE}/screening/sessions`)
            .then(r => (r.ok ? r.json() : []))
            .then(setSessions)
            .catch(() => setSessions([]));
    }, []);

    const handleDelete = async (e, s) => {
        e.stopPropagation();
        if (!window.confirm(`Delete "${s.title}" and its ${s.total_resumes} uploaded resumes? This can't be undone.`)) return;
        const res = await fetch(`${API_BASE}/screening/${s.id}`, { method: 'DELETE' });
        if (res.ok) setSessions(prev => prev.filter(x => x.id !== s.id));
        else alert(await errorDetail(res, "Could not delete that screening."));
    };

    if (!sessions || sessions.length === 0) return null;

    return (
        <section className="max-w-5xl mx-auto mt-16 animate-enter" style={{ animationDelay: '0.3s' }}>
            <h2 className="flex items-center gap-2 text-xs font-mono text-secondary/60 uppercase tracking-wider mb-4">
                <History className="w-4 h-4" /> Recent screenings
            </h2>
            <ul className="bg-white border-2 border-secondary/10 rounded-2xl divide-y divide-secondary/5 overflow-hidden">
                {sessions.map(s => (
                    <li key={s.id} className="flex items-center hover:bg-secondary/5 transition-colors">
                        <button
                            onClick={() => onOpen(s.id)}
                            className="flex-1 min-w-0 flex items-center gap-4 pl-5 py-4 text-left group"
                        >
                            <div className="flex-1 min-w-0">
                                <p className="font-serif font-semibold text-secondary truncate group-hover:text-primary transition-colors">{s.title}</p>
                                <p className="text-xs text-secondary/50 font-mono mt-0.5">
                                    {new Date(s.created_at).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })}
                                    {' · '}{s.total_resumes} resumes
                                    {' · '}{s.qualified_count} qualified
                                    {s.shortlisted_count > 0 && <span className="text-accent-green"> · {s.shortlisted_count} shortlisted</span>}
                                </p>
                            </div>
                            <span className="text-xs font-bold uppercase tracking-wider text-secondary/50 hidden sm:inline">
                                {STATUS_LABEL[s.status] || s.status}
                            </span>
                            <ChevronRight className="w-4 h-4 text-secondary/30" />
                        </button>
                        <button
                            aria-label={`Delete ${s.title}`}
                            title="Delete screening and its resumes"
                            onClick={(e) => handleDelete(e, s)}
                            className="mx-3 p-2 rounded-lg text-secondary/30 hover:text-accent-red hover:bg-accent-red/10 transition-colors"
                        >
                            <Trash2 className="w-4 h-4" />
                        </button>
                    </li>
                ))}
            </ul>
        </section>
    );
}
