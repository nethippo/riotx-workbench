import React, {useEffect, useRef, useState} from 'react';
import {flushSync} from 'react-dom';
import {CaretDown, CaretRight, DotsSixVertical} from '@phosphor-icons/react';
import {t} from './i18n.js';

const STORAGE_KEY = 'riotx-inspector-position';
const corners = {
  'top-left': [0, 0, '왼쪽 위'],
  'top-right': [1, 0, '오른쪽 위'],
  'bottom-left': [0, 1, '왼쪽 아래'],
  'bottom-right': [1, 1, '오른쪽 아래'],
};
const clamp = value => Math.max(0, Math.min(1, value));
function readPosition() {
  try {
    const point = JSON.parse(localStorage.getItem(STORAGE_KEY));
    if (Number.isFinite(point?.x) && Number.isFinite(point?.y))
      return {x: clamp(point.x), y: clamp(point.y)};
  } catch {}
  return null;
}

export function Inspector({open, tab, title, jobName, close, children}) {
  const [position, setPosition] = useState(readPosition);
  const bounds = useRef(null), panel = useRef(null), gesture = useRef(null);
  useEffect(() => {
    if (!open && gesture.current) {
      setPosition(gesture.current.original);
      gesture.current = null;
    }
  }, [open]);
  // Save only settled positions so pointer movement does not write to storage per frame.
  function save(point) {
    setPosition(point);
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(point)); } catch {}
  }
  function start(event) {
    if (gesture.current || !event.isPrimary || event.button !== 0) return;
    const rect = panel.current.getBoundingClientRect();
    gesture.current = {
      pointerId: event.pointerId, x: event.clientX, y: event.clientY, grabX: (event.clientX - rect.left) / rect.width,
      grabY: event.clientY - rect.top, original: position, point: null,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
  }
  function move(event) {
    const drag = gesture.current;
    if (drag?.pointerId !== event.pointerId) return;
    if (!drag.point) {
      if (Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 4) return;
      if (!position) flushSync(() => setPosition({x: 1, y: 0}));
    }
    const area = bounds.current.getBoundingClientRect(), rect = panel.current.getBoundingClientRect();
    drag.point = {
      x: clamp((event.clientX - area.left - drag.grabX * rect.width) / Math.max(1, area.width - rect.width)),
      y: clamp((event.clientY - area.top - drag.grabY) / Math.max(1, area.height - rect.height)),
    };
    setPosition(drag.point);
  }
  function finish(event, cancelled = false) {
    const drag = gesture.current;
    if (drag?.pointerId !== event.pointerId) return;
    gesture.current = null;
    if (drag.point) save(cancelled ? drag.original : drag.point);
  }
  function choosePreset(key) {
    const corner = corners[key];
    save(corner ? {x: corner[0], y: corner[1]} : null);
  }
  const preset = !position ? 'dock' : Object.keys(corners).find(key =>
    corners[key][0] === position.x && corners[key][1] === position.y) || 'custom';
  const style = position && {'--panel-x': position.x * 100 + '%', '--panel-y': position.y * 100 + '%'};
  return <div ref={bounds} className="inspector-bounds">
    <aside ref={panel} id="workbench-inspector" className={['inspector drawer-panel', open && 'open', position && 'floating'].filter(Boolean).join(' ')}
      style={style || undefined} aria-label={t('작업 서랍 패널')} aria-hidden={!open} inert={!open}>
      <div className="drawer-heading">
        <div className="panel-grip" title={t('제목줄을 끌어 패널 이동')}
          onPointerDown={start} onPointerMove={move} onPointerUp={finish}
          onPointerCancel={event => finish(event, true)} onLostPointerCapture={event => finish(event, true)}>
          <DotsSixVertical aria-hidden="true" size={20}/><div><b>{title}</b><small title={jobName}>{jobName}</small></div>
        </div>
        <label className="panel-placement">
          {t('패널 위치')}<CaretDown aria-hidden="true" size={12}/>
          <select aria-label={t('패널 위치')} value={preset} onChange={event => choosePreset(event.target.value)}
            onKeyDown={event => {
              if (event.key !== 'Home' && event.key !== 'End') return;
              event.preventDefault();
              choosePreset(event.key === 'Home' ? 'dock' : 'bottom-right');
            }}>
            <option value="dock">{t('오른쪽에 고정')}</option>
            {Object.entries(corners).map(([key, [, , label]]) => <option key={key} value={key}>{t(label)}</option>)}
            {preset === 'custom' && <option value="custom" disabled>{t('사용자 지정 위치')}</option>}
          </select>
        </label>
        <button className="icon" aria-label={t('패널 접기')} title={t('패널 접기 · Esc')} onClick={close}><CaretRight size={20}/></button>
      </div>
      <div key={tab} className="drawer-content" role="region" aria-label={t('패널 내용')} tabIndex={open ? 0 : -1}>{children}</div>
    </aside>
  </div>;
}
