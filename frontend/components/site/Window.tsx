'use client';

import { useEffect, useId, useRef, type ReactNode } from 'react';

import { CloseIcon } from './Icons';

/**
 * A window over the page, on the browser's own dialog: it keeps the focus
 * inside, closes with Escape or a press outside, and gives the focus back.
 * Mount it to open it. While `busy`, it cannot be closed by accident.
 */
export function Window({ title, onClose, busy = false, children }: { title: string; onClose: () => void; busy?: boolean; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const dialog = ref.current!;
    if (!dialog.open) dialog.showModal();
  }, []);
  const close = () => {
    if (!busy) ref.current?.close();
  };
  return (
    <dialog
      ref={ref}
      className="win"
      aria-labelledby={id}
      onCancel={event => {
        if (busy) event.preventDefault();
      }}
      onClose={onClose}
      onPointerDown={event => {
        if (event.target === ref.current) close();
      }}
    >
      <div className="wh">
        <h2 id={id}>{title}</h2>
        <button type="button" className="fx" aria-label="Close" onClick={close}>
          <CloseIcon />
        </button>
      </div>
      <div className="wb">{children}</div>
    </dialog>
  );
}
