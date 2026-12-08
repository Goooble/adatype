import type { BounceProfile } from './bounce';
import { resolveThreshold } from './bounce';

type Keycap = { code: string; label: string };
const key = (code: string, label: string): Keycap => ({ code, label });
const letters = (row: string) => [...row].map(label => key('Key' + label, label));
const digits = [...'1234567890'].map(label => key('Digit' + label, label));
const keyboard = [
  [key('Backquote', '`'), ...digits, key('Minus', '-'), key('Equal', '=')],
  [...letters('QWERTYUIOP'), key('BracketLeft', '['), key('BracketRight', ']'), key('Backslash', '\\')],
  [...letters('ASDFGHJKL'), key('Semicolon', ';'), key('Quote', "'")],
  [...letters('ZXCVBNM'), key('Comma', ','), key('Period', '.'), key('Slash', '/')],
  [key('Space', 'Space')],
];
const numpad = [
  key('NumpadDivide', '/'), key('NumpadMultiply', '×'), key('NumpadSubtract', '−'),
  key('Numpad7', '7'), key('Numpad8', '8'), key('Numpad9', '9'), key('NumpadAdd', '+'),
  key('Numpad4', '4'), key('Numpad5', '5'), key('Numpad6', '6'),
  key('Numpad1', '1'), key('Numpad2', '2'), key('Numpad3', '3'),
  key('Numpad0', '0'), key('NumpadDecimal', '.'),
];

const sources = { global: 'Global default', personal: 'Personal global', key: 'Per-key calibration' };
const shortSource = { global: 'Global', personal: 'Profile', key: 'Per-key' };

export function BounceMap({ profile, hasProfile, recording }: {
  profile: BounceProfile;
  hasProfile: boolean;
  recording: boolean;
}) {
  const status = !profile.enabled ? 'Filtering off'
    : !hasProfile ? 'Enable a local profile to calibrate'
    : !recording ? 'Practice recording is off'
    : profile.recent === 'updated' ? 'Thresholds updated for the next attempt'
    : profile.recent === 'kept' ? 'Calibration kept the current thresholds' : 'Collecting calibration evidence';

  function renderKey({ code, label }: Keycap) {
    const { ms, source } = resolveThreshold(profile, code);
    const description = (profile.enabled ? '' : 'Off, configured ') + ms + ' ms, ' + sources[source];
    return <li className={'keycap ' + source} key={code} data-code={code}
      style={{ gridArea: code }} title={description}>
      <span className="sr-only">{label}, {description}</span>
      <span aria-hidden="true" className="key-label">{label}</span>
      <span aria-hidden="true" className="key-value">{ms}<small> ms</small></span>
      <span aria-hidden="true" className="key-source">{shortSource[source]}</span>
    </li>;
  }

  const global = resolveThreshold(profile, '');
  return <section className="panel bounce-map" aria-labelledby="bounce-map-title">
    <div className="bounce-map-heading">
      <div><h2 id="bounce-map-title">Bounce Keys</h2><p className="muted">Printable US QWERTY keys</p></div>
      <div role="status" className="bounce-status">
        <p><strong>{global.ms} ms</strong> {sources[global.source]}</p>
        <p className="muted">{status}</p>
      </div>
    </div>
    <div className="bounce-meta">
      <ul className="bounce-legend" aria-label="Threshold sources">
        {Object.entries(sources).map(([source, name]) => <li className={source} key={source}>{name}</li>)}
      </ul>
      <p className="muted">{profile.filtered} filtered in saved practice</p>
    </div>
    <div className="keyboard-layout">
      <div className="keyboard-group">
        <div className="keyboard-group-heading">
          <h3 id="bounce-main-keys">Main keys</h3>
          <span className="keyboard-scroll-hint muted">Scroll for more keys</span>
        </div>
        <div className="keyboard-scroll" role="region" aria-labelledby="bounce-main-keys" tabIndex={0}>
          <div className="keyboard-main">
            {keyboard.map(row => <ul className="key-row" key={row[0].code}>{row.map(renderKey)}</ul>)}
          </div>
        </div>
      </div>
      <div className="keyboard-group">
        <h3 id="bounce-numpad">Numeric keypad</h3>
        <ul className="keyboard-numpad" aria-labelledby="bounce-numpad">{numpad.map(renderKey)}</ul>
      </div>
    </div>
  </section>;
}
