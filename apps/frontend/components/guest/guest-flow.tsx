// Praveen Kumar Jayswal
'use client';

/**
 * Guest flow: parse a resume, tailor it, score it, download the PDF — with
 * the resume, the tailored copies, and the BYOK key all living in this
 * browser (lib/guest-storage.ts). The server only does the work for each
 * request and stores nothing.
 *
 * Built from the house components (PageFrame, Button, Input, Textarea,
 * Alert) so it reads as part of the same app, not a bolted-on page.
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { PageFrame } from '@/components/ui/page-frame';
import { BackLink } from '@/components/ui/back-link';
import { Button, buttonClass } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Alert } from '@/components/ui/alert';
import { downloadBlobAsFile } from '@/lib/utils/download';
import {
  createGuestResume,
  createGuestTailored,
  deleteGuestResume,
  deleteGuestTailored,
  exportGuestData,
  getGuestLlmConfig,
  importGuestData,
  isGuestStorageEphemeral,
  listGuestResumes,
  listGuestTailored,
  updateGuestTailored,
  type GuestLlmConfig,
  type GuestResume,
  type GuestTailoredResume,
} from '@/lib/guest-storage';
import { guestAts, guestLlmTest, guestParseResume, guestPdf, guestTailor } from '@/lib/api/guest';

type Busy = 'test' | 'parse' | 'tailor' | 'ats' | 'pdf' | null;

function Section({
  step,
  title,
  children,
}: {
  step: string;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section className="space-y-4 border border-ink bg-paper p-6 shadow-sw-nested">
      <h2 className="font-serif text-2xl font-bold text-ink">
        <span className="font-mono text-xs uppercase tracking-wider text-steel">{step} </span>
        {title}
      </h2>
      {children}
    </section>
  );
}

export function GuestFlow() {
  const [config, setConfig] = useState<GuestLlmConfig | null>(null);
  const [resumes, setResumes] = useState<GuestResume[]>([]);
  const [tailored, setTailored] = useState<GuestTailoredResume[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [pasteText, setPasteText] = useState('');
  const [jobDescription, setJobDescription] = useState('');
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [atsScore, setAtsScore] = useState<number | null>(null);
  const [ephemeral, setEphemeral] = useState(false);
  const importRef = useRef<HTMLInputElement>(null);

  const refresh = useCallback(() => {
    setConfig(getGuestLlmConfig());
    const local = listGuestResumes();
    setResumes(local);
    setTailored(listGuestTailored());
    setEphemeral(isGuestStorageEphemeral());
    setSelectedId((current) =>
      current && local.some((r) => r.id === current) ? current : (local[0]?.id ?? null)
    );
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const selected = resumes.find((r) => r.id === selectedId) ?? null;
  const latestTailored = tailored[0] ?? null;

  async function run(kind: Exclude<Busy, null>, action: () => Promise<string>) {
    setBusy(kind);
    setError(null);
    setNotice(null);
    try {
      setNotice(await action());
      refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong.');
    } finally {
      setBusy(null);
    }
  }

  const handleTest = () =>
    run('test', async () => {
      const result = await guestLlmTest();
      if (!result.healthy) {
        throw new Error(result.error || 'The model did not answer. Check Settings.');
      }
      return `Connected to ${result.provider} (${result.response_model || result.model}).`;
    });

  const handleParseFile = (file: File | undefined) => {
    if (!file) return;
    void run('parse', async () => {
      const parsed = await guestParseResume(file);
      const saved = createGuestResume({
        title: parsed.title || file.name.replace(/\.[^.]+$/, ''),
        data: parsed.data,
        raw_text: parsed.rawText,
      });
      setSelectedId(saved.id);
      return `Parsed and saved “${saved.title}” in this browser.`;
    });
  };

  const handleParseText = () =>
    run('parse', async () => {
      const parsed = await guestParseResume({ text: pasteText });
      const saved = createGuestResume({
        title: parsed.title || 'Pasted resume',
        data: parsed.data,
        raw_text: parsed.rawText ?? pasteText,
      });
      setSelectedId(saved.id);
      setPasteText('');
      return `Parsed and saved “${saved.title}” in this browser.`;
    });

  const handleTailor = () =>
    run('tailor', async () => {
      if (!selected) throw new Error('Parse or import a resume first.');
      const result = await guestTailor({
        resumeData: selected.data,
        jobDescription,
      });
      const saved = createGuestTailored({
        resume_id: selected.id,
        title: `${selected.title} — tailored`,
        job_description: jobDescription,
        data: result.data,
        ats_score: result.atsScore ?? null,
      });
      if (result.atsScore !== undefined) setAtsScore(result.atsScore);
      return `Tailored copy saved in this browser as “${saved.title}”.`;
    });

  const handleAts = () =>
    run('ats', async () => {
      const target = latestTailored?.data ?? selected?.data;
      if (!target) throw new Error('Parse or import a resume first.');
      const result = await guestAts({ resumeData: target, jobDescription });
      setAtsScore(result.score);
      if (latestTailored && result.score !== null) {
        updateGuestTailored(latestTailored.id, {
          job_description: jobDescription,
          ats_score: result.score,
        });
      }
      return result.score === null
        ? 'ATS check finished; the endpoint returned no score.'
        : `ATS score: ${result.score}.`;
    });

  const handlePdf = () =>
    run('pdf', async () => {
      const target = latestTailored ?? selected;
      if (!target) throw new Error('Parse or import a resume first.');
      const blob = await guestPdf({ resumeData: target.data });
      downloadBlobAsFile(blob, `${target.title.replace(/[^\w-]+/g, '-') || 'resume'}.pdf`);
      return 'PDF downloaded.';
    });

  const handleExport = () => {
    const blob = new Blob([exportGuestData()], { type: 'application/json' });
    downloadBlobAsFile(blob, 'aurora-guest-export.json');
    setNotice('Exported resumes and settings. API keys are not included in the file.');
    setError(null);
  };

  const handleImport = (file: File | undefined) => {
    if (!file) return;
    void run('parse', async () => {
      importGuestData(await file.text());
      return 'Guest data imported into this browser.';
    });
  };

  return (
    <PageFrame width="narrow">
      <div className="space-y-8 p-6 md:p-8">
        <header className="space-y-3">
          <div className="flex items-center gap-3">
            <BackLink label="Back to dashboard" />
            <h1 className="font-serif text-4xl font-bold text-ink">Guest mode</h1>
          </div>
          <p className="text-sm text-ink-soft">
            Your resume, tailored copies, and API key stay in this browser. The server does the AI
            work for each request with your own key and stores nothing.
          </p>
          {ephemeral && (
            <Alert tone="warning" title="Browser storage is unavailable">
              Guest data is being kept in memory only and will be lost on reload. Export it before
              you leave.
            </Alert>
          )}
          {error && (
            <Alert tone="error" title="Guest mode">
              {error}
            </Alert>
          )}
          {notice && !error && (
            <Alert tone="success" title="Guest mode">
              {notice}
            </Alert>
          )}
        </header>

        <Section step="Step 1" title="Your model (BYOK)">
          {config ? (
            <p className="text-sm text-ink-soft">
              Configured in this browser: <strong className="text-ink">{config.provider}</strong>
              {config.model ? (
                <>
                  {' '}
                  · <strong className="text-ink">{config.model}</strong>
                </>
              ) : null}
              . The key is sent as a request header and never saved on the server.
            </p>
          ) : (
            <p className="text-sm text-ink-soft">
              No model configured yet. Add your provider and API key in Settings — they are saved
              only in this browser.
            </p>
          )}
          <div className="flex flex-wrap gap-3">
            <Link href="/settings" className={buttonClass({ variant: 'outline', size: 'sm' })}>
              Open Settings
            </Link>
            <Button
              type="button"
              size="sm"
              onClick={handleTest}
              disabled={busy !== null || !config}
            >
              {busy === 'test' ? 'Testing…' : 'Test connection'}
            </Button>
          </div>
        </Section>

        <Section step="Step 2" title="Your resume">
          <div className="space-y-2">
            <Label htmlFor="guest-resume-file">Upload a resume file</Label>
            <Input
              id="guest-resume-file"
              type="file"
              accept=".pdf,.docx,.txt"
              disabled={busy !== null}
              onChange={(event) => handleParseFile(event.target.files?.[0])}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="guest-resume-text">Or paste resume text</Label>
            <Textarea
              id="guest-resume-text"
              rows={6}
              value={pasteText}
              onChange={(event) => setPasteText(event.target.value)}
              placeholder="Paste the full text of your resume…"
            />
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={handleParseText}
              disabled={busy !== null || pasteText.trim().length < 50}
            >
              {busy === 'parse' ? 'Parsing…' : 'Parse pasted text'}
            </Button>
          </div>

          {resumes.length > 0 ? (
            <ul className="space-y-2">
              {resumes.map((resume) => (
                <li
                  key={resume.id}
                  className="flex flex-wrap items-center gap-3 border border-ink bg-canvas p-3"
                >
                  <label className="flex flex-1 items-center gap-2 text-sm text-ink">
                    <input
                      type="radio"
                      name="guest-resume"
                      checked={selectedId === resume.id}
                      onChange={() => setSelectedId(resume.id)}
                    />
                    {resume.title}
                  </label>
                  <span className="font-mono text-xs uppercase tracking-wider text-steel">
                    {new Date(resume.updated_at).toLocaleDateString()}
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      deleteGuestResume(resume.id);
                      refresh();
                    }}
                  >
                    Delete
                  </Button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-ink-soft">No resume saved in this browser yet.</p>
          )}

          <div className="flex flex-wrap gap-3">
            <Button type="button" size="sm" variant="outline" onClick={handleExport}>
              Export guest data
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => importRef.current?.click()}
            >
              Import guest data
            </Button>
            <input
              ref={importRef}
              type="file"
              accept="application/json"
              className="hidden"
              aria-label="Import guest data file"
              onChange={(event) => handleImport(event.target.files?.[0])}
            />
          </div>
        </Section>

        <Section step="Step 3" title="Tailor, score, download">
          <div className="space-y-2">
            <Label htmlFor="guest-job-description">Job description</Label>
            <Textarea
              id="guest-job-description"
              rows={8}
              value={jobDescription}
              onChange={(event) => setJobDescription(event.target.value)}
              placeholder="Paste the job description…"
            />
          </div>
          <div className="flex flex-wrap gap-3">
            <Button
              type="button"
              size="sm"
              onClick={handleTailor}
              disabled={busy !== null || !selected || jobDescription.trim().length < 50}
            >
              {busy === 'tailor' ? 'Tailoring…' : 'Tailor resume'}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={handleAts}
              disabled={busy !== null || !selected || jobDescription.trim().length < 50}
            >
              {busy === 'ats' ? 'Scoring…' : 'ATS score'}
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={handlePdf}
              disabled={busy !== null || (!selected && !latestTailored)}
            >
              {busy === 'pdf' ? 'Rendering…' : 'Download PDF'}
            </Button>
          </div>
          {atsScore !== null && (
            <p className="font-mono text-sm uppercase tracking-wider text-ink">
              ATS score: {atsScore}
            </p>
          )}

          {tailored.length > 0 && (
            <ul className="space-y-2">
              {tailored.map((item) => (
                <li
                  key={item.id}
                  className="flex flex-wrap items-center gap-3 border border-ink bg-canvas p-3"
                >
                  <span className="flex-1 text-sm text-ink">{item.title}</span>
                  {item.ats_score !== null && item.ats_score !== undefined && (
                    <span className="font-mono text-xs uppercase tracking-wider text-steel">
                      ATS {item.ats_score}
                    </span>
                  )}
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      deleteGuestTailored(item.id);
                      refresh();
                    }}
                  >
                    Delete
                  </Button>
                </li>
              ))}
            </ul>
          )}

          {(latestTailored ?? selected) && (
            <details className="border border-ink bg-canvas p-3">
              <summary className="cursor-pointer font-mono text-xs uppercase tracking-wider text-steel">
                {(latestTailored ?? selected)?.title} — stored data
              </summary>
              <pre className="mt-3 max-h-96 overflow-auto whitespace-pre-wrap text-xs text-ink-soft">
                {JSON.stringify((latestTailored ?? selected)?.data, null, 2).slice(0, 20000)}
              </pre>
            </details>
          )}
        </Section>
      </div>
    </PageFrame>
  );
}
