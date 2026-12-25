import { useCallback, useId, useRef, useState } from 'react';
import { Pause, Play, Settings2, SkipBack, SkipForward, Square } from 'lucide-react';
import { useFocusTrap } from '../lib/a11y/useFocusTrap';
import { useT } from '../lib/i18n';
import { SPEEDS, type ReadAloud } from '../lib/reader/useReadAloud';
import styles from './ReadAloudPlayer.module.css';

const MINUTES = [0, 15, 30, 60];

/** The controls in the reader's bar while the book is read aloud (#325). */
export function ReadAloudPlayer({ aloud }: { aloud: ReadAloud }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const playing = aloud.state === 'playing';
  const button = (label: string, Icon: typeof Play, onClick: () => void, fill = 'none') => (
    <button type="button" className={styles.button} onClick={onClick} aria-label={label} title={label}>
      <Icon size={19} fill={fill} aria-hidden="true" focusable={false} />
    </button>
  );
  return (
    <div className={styles.player} role="group" aria-label={t('Read aloud')}>
      {/* First, because the last place is where the pointer rests after starting. */}
      {button(t('Stop reading aloud'), Square, aloud.stop, 'currentColor')}
      {button(t('Previous sentence'), SkipBack, () => aloud.skip(-1))}
      {button(playing ? t('Pause') : t('Play'), playing ? Pause : Play, playing ? aloud.pause : aloud.play, 'currentColor')}
      {button(t('Next sentence'), SkipForward, () => aloud.skip(1))}
      <button type="button" className={styles.button} onClick={() => setOpen((was) => !was)}
        aria-expanded={open} aria-label={t('Voice and speed')} title={t('Voice and speed')}>
        <Settings2 size={19} aria-hidden="true" focusable={false} />
      </button>
      {open && <Choices aloud={aloud} onClose={() => setOpen(false)} />}
    </div>
  );
}

function Choices({ aloud, onClose }: { aloud: ReadAloud; onClose: () => void }) {
  const t = useT();
  const id = useId();
  const ref = useRef<HTMLDivElement>(null);
  const close = useCallback(onClose, [onClose]);
  useFocusTrap(ref, { onClose: close, active: true });
  return (
    <>
      <div className={styles.scrim} onClick={onClose} aria-hidden="true" />
      <div ref={ref} className={styles.choices} role="dialog" aria-modal="true" aria-label={t('Voice and speed')}
        tabIndex={-1}>
        <label htmlFor={`${id}-rate`}>{t('Speed')}</label>
        <select id={`${id}-rate`} value={aloud.rate} onChange={(e) => aloud.choose({ rate: Number(e.target.value) })}>
          {SPEEDS.map((speed) => <option key={speed} value={speed}>{`${speed.toLocaleString()}×`}</option>)}
        </select>
        {aloud.voices.length > 0 && (
          <>
            <label htmlFor={`${id}-voice`}>{t('Voice')}</label>
            <select id={`${id}-voice`} value={aloud.voice} onChange={(e) => aloud.choose({ voice: e.target.value })}>
              {aloud.voices.map((voice) => (
                <option key={voice.voiceURI} value={voice.voiceURI}>
                  {[voice.name.includes('(') ? voice.name : `${voice.name} (${voice.lang.replace('_', '-')})`,
                    !voice.localService && t('online')].filter(Boolean).join(' · ')}
                </option>
              ))}
            </select>
            {aloud.voices.some((voice) => !voice.localService) && (
              <p className={styles.hint}>{t('An online voice sends the text it reads to the company behind your browser.')}</p>
            )}
          </>
        )}
        <label htmlFor={`${id}-stop`}>{t('Stop after')}</label>
        <select id={`${id}-stop`} value={aloud.stopAfter} onChange={(e) => aloud.stopIn(Number(e.target.value))}>
          {MINUTES.map((minutes) => (
            <option key={minutes} value={minutes}>
              {minutes ? t('{count} minutes', { count: minutes }) : t('Never')}
            </option>
          ))}
        </select>
      </div>
    </>
  );
}
