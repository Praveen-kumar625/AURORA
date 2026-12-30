// Praveen Kumar Jayswal
import React from 'react';
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { GuestFlow } from '@/components/guest/guest-flow';
import {
  clearGuestData,
  createGuestResume,
  saveGuestLlmConfig,
  setGuestApiKey,
} from '@/lib/guest-storage';

beforeEach(() => {
  localStorage.clear();
  clearGuestData();
});

describe('guest flow page', () => {
  it('shows the three steps and points at Settings when unconfigured', async () => {
    render(<GuestFlow />);
    expect(screen.getByRole('heading', { level: 1, name: 'Guest mode' })).toBeInTheDocument();
    expect(await screen.findByText(/No model configured yet/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open Settings' })).toHaveAttribute(
      'href',
      '/settings'
    );
    expect(screen.getByLabelText('Upload a resume file')).toBeInTheDocument();
    expect(screen.getByLabelText('Job description')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Tailor resume' })).toBeDisabled();
  });

  it('shows the browser-saved config and local resumes', async () => {
    saveGuestLlmConfig({
      provider: 'openai',
      model: 'gpt-4o',
      api_base: null,
      reasoning_effort: null,
    });
    setGuestApiKey('openai', 'sk-browser');
    createGuestResume({ title: 'Asha master', data: { personalInfo: { name: 'Asha' } } });

    render(<GuestFlow />);
    expect(await screen.findByText(/Configured in this browser/)).toBeInTheDocument();
    expect(screen.getByText('Asha master')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Test connection' })).toBeEnabled();
    // The key itself is never rendered.
    expect(document.body.textContent).not.toContain('sk-browser');
  });
});
