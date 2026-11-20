import React from 'react';
import { ThumbsUp, HelpCircle, ThumbsDown } from 'lucide-react';

const OPTIONS = [
    { value: 'shortlist', label: 'Shortlist', Icon: ThumbsUp, on: 'bg-accent-green text-white border-accent-green' },
    { value: 'maybe', label: 'Maybe', Icon: HelpCircle, on: 'bg-accent-yellow text-white border-accent-yellow' },
    { value: 'reject', label: 'Reject', Icon: ThumbsDown, on: 'bg-accent-red text-white border-accent-red' },
];

// Clicking the active decision again clears it.
export default function DecisionButtons({ value, onChange, size = 'sm' }) {
    const pad = size === 'lg' ? 'px-4 py-2 text-sm' : 'px-2 py-1 text-xs';
    return (
        <div className="flex flex-wrap gap-1" role="group" aria-label="Your decision">
            {OPTIONS.map(({ value: v, label, Icon, on }) => {
                const active = value === v;
                return (
                    <button
                        key={v}
                        type="button"
                        aria-pressed={active}
                        onClick={(e) => { e.stopPropagation(); onChange(active ? null : v); }}
                        className={`inline-flex items-center gap-1 rounded-md border font-bold uppercase tracking-wider transition-colors ${pad} ${active ? on : 'border-secondary/10 text-secondary/50 hover:text-secondary hover:border-secondary/30'}`}
                    >
                        <Icon className="w-3 h-3" /> {label}
                    </button>
                );
            })}
        </div>
    );
}
