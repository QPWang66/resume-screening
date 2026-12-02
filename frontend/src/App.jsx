import { useState, useEffect } from 'react';
import UploadZone from './components/upload/UploadZone';
import CriteriaChat from './components/criteria/CriteriaChat';
import ProgressTracker from './components/processing/ProgressTracker';
import ResultsDashboard from './components/results/ResultsDashboard';
import CandidateDetail from './components/results/CandidateDetail';
import { Loader2, Plus } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';



import ModelStatus from './components/ModelStatus';
import SettingsModal from './components/SettingsModal';
import RecentSessions from './components/RecentSessions';
import { API_BASE } from './config';
import { errorDetail } from './api';

const API_Base = API_BASE;

function App() {
  const [step, setStep] = useState('upload'); // upload, criteria, processing, results
  const [sessionId, setSessionId] = useState(null);
  const [criteria, setCriteria] = useState(null);
  const [results, setResults] = useState(null);
  const [selectedCandidate, setSelectedCandidate] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);

  // First run: no API key saved yet, so ask for one straight away
  useEffect(() => {
    fetch(`${API_Base}/config/llm`)
      .then(r => r.json())
      .then(c => { if (c.provider === 'anthropic' && !c.api_key) setIsSettingsOpen(true); })
      .catch(() => {});
  }, []);

  // 1. Start Screening -> Create Session & Get Initial Criteria
  const handleStart = async (data) => {
    setIsLoading(true);
    try {
      const res = await fetch(`${API_Base}/screening/start`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: data.title || null,
          job_description: data.jobDescription,
          keep_count: data.keepCount,
          hr_notes: data.notes,
          blind_mode: !!data.blindMode
        })
      });

      if (!res.ok) {
        throw new Error(await errorDetail(res, `Server error: ${res.status}`));
      }

      const session = await res.json();

      // Validate that we got criteria
      if (!session.criteria_human_readable) {
        console.error("Session response missing criteria:", session);
        throw new Error("Failed to generate criteria. Please try again.");
      }

      setSessionId(session.id);
      setCriteria({
        human_readable: session.criteria_human_readable,
        structured: session.criteria_json
      });

      // Upload files now
      if (data.files.length > 0) await uploadFiles(session.id, data.files);

      if (data.includePast) {
        // Import failure must not block the flow: the uploaded resumes are already in
        try {
          const r = await fetch(`${API_Base}/screening/${session.id}/import-past`, { method: 'POST' });
          if (!r.ok) throw new Error(`import-past ${r.status}`);
          const { imported = 0, skipped_duplicates = 0 } = await r.json();
          if (imported === 0) {
            alert("No new applicants found in past screenings.");
          } else {
            const dupes = skipped_duplicates > 0 ? ` (${skipped_duplicates} duplicates skipped)` : "";
            alert(`Added ${imported} applicant(s) from past screenings${dupes}`);
          }
        } catch (err) {
          console.error(err);
          alert("Couldn't add past applicants. You can continue with the uploaded resumes.");
        }
      }

      setStep('criteria');
    } catch (e) {
      console.error(e);
      alert("Failed to start session: " + e.message);
    } finally {
      setIsLoading(false);
    }
  };

  const uploadFiles = async (sid, files) => {
    const formData = new FormData();
    files.forEach(f => formData.append('files', f));
    const res = await fetch(`${API_Base}/screening/${sid}/upload`, {
      method: 'POST',
      body: formData
    });
    if (!res.ok) throw new Error(await errorDetail(res, `Upload failed: ${res.status}`));
    const body = await res.json().catch(() => ({}));
    if (body.failed_files?.length) {
      alert(`${body.failed_files.length} file(s) were not added:\n` +
        body.failed_files.map(f => `• ${f.filename}: ${f.error}`).join('\n'));
    }
  };

  // Reopen a past screening at the step it was left on
  const openSession = async (sid) => {
    try {
      const res = await fetch(`${API_Base}/screening/${sid}`);
      if (!res.ok) throw new Error(`Server error: ${res.status}`);
      const s = await res.json();
      setSessionId(s.id);
      setCriteria({ human_readable: s.criteria_human_readable, structured: s.criteria_json });
      setSelectedCandidate(null);
      if (['completed', 'criteria_updated', 'queued', 'processing', 'failed'].includes(s.status)) {
        const r = await fetch(`${API_Base}/screening/${sid}/results`);
        setResults(await r.json());
        setStep(['queued', 'processing'].includes(s.status) ? 'processing' : 'results');
      } else {
        setResults(null);
        setStep('criteria');
      }
    } catch (e) {
      alert("Could not open that screening: " + e.message);
    }
  };

  const startNew = () => {
    setStep('upload');
    setSessionId(null);
    setCriteria(null);
    setResults(null);
    setSelectedCandidate(null);
  };

  // Shortlist / maybe / reject and notes; patch = { decision } and/or { notes }
  const handleUpdateCandidate = async (cid, patch) => {
    const res = await fetch(`${API_Base}/screening/${sessionId}/candidate/${cid}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch)
    });
    if (!res.ok) {
      alert("Could not save. Please try again.");
      return;
    }
    const saved = await res.json();
    const apply = c => (c.id === cid ? { ...c, decision: saved.decision, notes: saved.notes } : c);
    setResults(prev => prev && { ...prev, candidates: prev.candidates.map(apply) });
    setSelectedCandidate(prev => prev && apply(prev));
  };

  // 2. Refine Criteria
  const handleRefineCriteria = async (feedback) => {
    setIsLoading(true);
    try {
      const res = await fetch(`${API_Base}/screening/${sessionId}/criteria/refine`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ feedback })
      });
      if (!res.ok) {
        alert(await errorDetail(res, "Failed to refine criteria"));
        return;
      }
      const newCriteria = await res.json();
      setCriteria({
        human_readable: newCriteria.criteria_human_readable,
        structured: newCriteria.criteria_json,
        changes_made: newCriteria.changes_made
      });
    } catch (e) {
      console.error(e);
      alert("Failed to refine criteria");
    } finally {
      setIsLoading(false);
    }
  };

  const handleConfirmCriteria = async () => {
    // Start processing
    try {
      const res = await fetch(`${API_Base}/screening/${sessionId}/process`, { method: 'POST' });
      if (!res.ok) {
        alert(await errorDetail(res, "Failed to start processing"));
        return;
      }
      setStep('processing');
    } catch {
      alert("Failed to start processing");
    }
  };

  // 3. Poll for Progress
  useEffect(() => {
    let interval;
    if (step === 'processing') {
      interval = setInterval(async () => {
        // While the server restarts (and resumes the run) a request can fail or return an
        // error: skip that tick and keep the last progress on screen
        try {
          const res = await fetch(`${API_Base}/screening/${sessionId}/results`);
          if (!res.ok) return;
          const data = await res.json();
          if (!data?.session) return;
          setResults(data); // data has session and candidates

          if (['completed', 'failed'].includes(data.session.status)) {
            clearInterval(interval);
          }
        } catch {
          // Server unreachable for a moment: try again on the next tick
        }
      }, 1000);
    }
    return () => clearInterval(interval);
  }, [step, sessionId]);

  const handleProcessingComplete = () => {
    setStep('results');
  };

  // 4. View Results & Details
  const handleSelectCandidate = async (cid) => {
    const res = await fetch(`${API_Base}/screening/${sessionId}/candidate/${cid}`);
    const detail = await res.json();
    setSelectedCandidate(detail);
  };

  const handleExport = () => {
    window.location.href = `${API_Base}/screening/${sessionId}/export`;
  };

  return (
    <div className="min-h-screen relative overflow-x-hidden p-6 md:p-12">
      {/* Background Elements */}
      <div className="fixed inset-0 pointer-events-none z-[-1] opacity-40">
        <div className="absolute top-0 right-0 w-[500px] h-[500px] bg-primary/5 rounded-full blur-3xl translate-x-1/2 -translate-y-1/2" />
        <div className="absolute bottom-0 left-0 w-[500px] h-[500px] bg-secondary-dim/5 rounded-full blur-3xl -translate-x-1/2 translate-y-1/2" />
      </div>

      {/* Global Header */}
      <header className="fixed top-0 left-0 right-0 p-6 z-40 bg-background/80 backdrop-blur-sm border-b border-secondary/5 flex justify-between items-center">
        <button onClick={startNew} className="flex items-center gap-2" title="Start a new screening">
          <div className="w-8 h-8 bg-secondary text-white flex items-center justify-center rounded-lg font-serif font-bold text-xl shadow-sharp-sm">R</div>
          <span className="font-serif font-semibold text-lg tracking-tight">Resume Screener</span>
        </button>

        <div className="flex items-center gap-4">
          <ModelStatus onOpenSettings={() => setIsSettingsOpen(true)} />
          {step !== 'upload' && (
            <button
              onClick={startNew}
              className="flex items-center gap-1 text-xs font-bold uppercase tracking-wider bg-white border border-secondary/20 px-3 py-1.5 rounded-full text-secondary hover:border-secondary transition-colors"
            >
              <Plus className="w-3 h-3" /> New screening
            </button>
          )}
        </div>
      </header>

      {/* Step Transition Wrapper */}
      <div className="pt-20 max-w-7xl mx-auto">
        <AnimatePresence mode="wait">
          <motion.div
            key={step}
            initial={{ opacity: 0, y: 20, filter: 'blur(10px)' }}
            animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
            exit={{ opacity: 0, y: -20, filter: 'blur(10px)' }}
            transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
          >
            {step === 'upload' && (
              <>
                <UploadZone onStart={handleStart} />
                <RecentSessions onOpen={openSession} />
              </>
            )}

            {step === 'criteria' && (
              <CriteriaChat
                criteria={criteria}
                onRefine={handleRefineCriteria}
                onConfirm={handleConfirmCriteria}
                isLoading={isLoading}
              />
            )}

            {step === 'processing' && results && (
              <ProgressTracker
                session={results.session}
                onComplete={handleProcessingComplete}
              />
            )}

            {step === 'results' && results && (
              <ResultsDashboard
                results={results}
                onExport={handleExport}
                onSelectCandidate={handleSelectCandidate}
                onUpdateCandidate={handleUpdateCandidate}
                sessionId={sessionId}
              />
            )}
          </motion.div>
        </AnimatePresence>
      </div>

      {/* Modal Overlay */}
      <AnimatePresence>
        {selectedCandidate && (
          <CandidateDetail
            key={selectedCandidate.id}
            candidate={selectedCandidate}
            sessionId={sessionId}
            onUpdate={handleUpdateCandidate}
            onClose={() => setSelectedCandidate(null)}
          />
        )}
      </AnimatePresence>

      {/* Loading Overlay */}
      <AnimatePresence>
        {isLoading && step === 'upload' && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 bg-background/90 z-50 flex flex-col items-center justify-center backdrop-blur-sm"
          >
            <div className="relative">
              <div className="w-16 h-16 border-4 border-secondary/10 border-t-secondary rounded-full animate-spin" />
              <Loader2 className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-6 h-6 text-secondary" />
            </div>
            <p className="mt-8 font-serif text-xl text-secondary animate-pulse">Analysing Job Requirements...</p>
          </motion.div>
        )}
      </AnimatePresence>

      <SettingsModal
        isOpen={isSettingsOpen}
        onClose={() => setIsSettingsOpen(false)}
      />
    </div >
  );
}

export default App;
