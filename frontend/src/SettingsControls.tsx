import { useId, useState } from 'react';

const glyphs = {
  practice: <><circle cx="12" cy="12" r="8.5" /><circle cx="12" cy="12" r="4.5" /><path d="M12 12h.01" /></>,
  keyboard: <><rect x="2.5" y="5.5" width="19" height="13" rx="2" /><path d="M6 9h.01m4 0h.01m4 0h.01m4 0h.01M6 12.5h.01m4 0h.01m4 0h.01m4 0h.01M8 15.5h8" /></>,
  progress: <path d="M5 19v-5m7 5V9m7 10V4" />,
  profile: <><circle cx="12" cy="7.5" r="3.3" /><path d="M5 20v-2a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v2" /></>,
  settings: <><path d="M4 7h16M4 17h16" /><circle cx="9" cy="7" r="2.5" fill="var(--icon-surface, var(--paper))" /><circle cx="15" cy="17" r="2.5" fill="var(--icon-surface, var(--paper))" /></>,
  contrast: <><circle cx="12" cy="12" r="8.5" /><path fill="currentColor" stroke="none" d="M12 3.5a8.5 8.5 0 0 1 0 17Z" /></>,
  edit: <><path d="m4 16-1 5 5-1L20.5 7.5a2.8 2.8 0 0 0-4-4L4 16Zm10.5-10.5 4 4" /></>,
  chevron: <path d="m6 9 6 6 6-6" />,
  reset: <path d="M4 11a8 8 0 1 1 1.5 6M4 5v6h6" />,
} as const;

export function Icon({ name }: { name: keyof typeof glyphs }) {
  return <svg className="ui-icon" aria-hidden="true" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">{glyphs[name]}</svg>;
}

export function AidSwitch({ label, checked, disabled, onChange, description }: {
  label: string;
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
  description: string;
}) {
  const infoId = useId();
  const [open, setOpen] = useState(false);
  return <div className="aid-control">
    <label className="aid-label">
      <input className="sr-only" type="checkbox" role="switch" checked={checked} disabled={disabled}
        aria-describedby={infoId} onChange={event => onChange(event.target.checked)} />
      <span className="switch-track" aria-hidden="true" />
      {label}
    </label>
    <button className="info-button" type="button" aria-label={`About ${label}`} aria-expanded={open}
      aria-controls={infoId} onClick={() => setOpen(value => !value)}
      onKeyDown={event => { if (event.key === 'Escape') setOpen(false); }}>i</button>
    <p className="aid-description" id={infoId} hidden={!open}>{description}</p>
  </div>;
}

export function LetterTokens({ value, onChange }: { value: string; onChange: (letters: string) => void }) {
  const inputId = useId();
  const helpId = useId();
  return <>
    <label htmlFor={inputId}>Letters to avoid</label>
    <div className="letter-tokens">
      {[...value].map(letter => <button type="button" key={letter} className="letter-chip"
        aria-label={`Remove ${letter.toUpperCase()} from excluded letters`}
        onClick={() => {
          document.getElementById(inputId)?.focus();
          onChange(value.replace(letter, ''));
        }}>{letter} <span aria-hidden="true">×</span></button>)}
      <input id={inputId} aria-describedby={helpId} placeholder={value ? 'Add letters' : 'Exclude from prompts'}
        autoComplete="off" autoCapitalize="none" spellCheck={false} value=""
        onChange={event => onChange([...new Set(value + event.target.value.toLowerCase().replace(/[^a-z]/g, ''))].join(''))}
        onKeyDown={event => { if (event.key === 'Backspace' && value) onChange(value.slice(0, -1)); }} />
    </div>
    <p id={helpId} className="settings-note">Type or paste letters to exclude from future prompts.</p>
  </>;
}
