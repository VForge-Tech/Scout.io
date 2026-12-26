import React, { useId, useLayoutEffect, useRef } from 'react';

/**
 * A modal dialog. The browser's own element keeps the focus inside, closes on Escape
 * and gives the focus back to what opened it.
 */
export default function Dialog({ title, wide, onClose, children }: {
  title: string;
  wide?: boolean;
  onClose: () => void;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();

  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);

  return (
    <dialog
      ref={ref}
      aria-labelledby={id}
      onCancel={(event) => {
        event.preventDefault(); // the parent decides, so that both agree
        onClose();
      }}
      className={`m-auto w-[calc(100%-2rem)] ${wide ? 'max-w-2xl' : 'max-w-md'} max-h-[90vh] overflow-y-auto rounded-xl border bg-white p-6 text-gray-900`}
    >
      <h2 id={id} className="mb-4 text-lg font-bold">{title}</h2>
      {children}
    </dialog>
  );
}
