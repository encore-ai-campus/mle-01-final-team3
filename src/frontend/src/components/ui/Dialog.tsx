import { useLayoutEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";

interface DialogProps {
  open: boolean;
  title: string;
  description?: string;
  children: ReactNode;
  onClose: () => void;
  /** wide: 법령 원문처럼 넓은 팝업, side: 화면 오른쪽에서 열리는 창, confirm: 가운데 정렬한 작은 확인 창, guide: 서비스 안내서 */
  size?: "wide" | "side" | "confirm" | "guide";
}

export function Dialog({ open, title, description, children, onClose, size }: DialogProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);

  useLayoutEffect(() => {
    if (!open) return;
    returnFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const firstFocusable = dialogRef.current?.querySelector<HTMLElement>(".dialog__body button, .dialog__body [href], .dialog__body input, .dialog__body select, .dialog__body textarea, .dialog__body [tabindex]:not([tabindex='-1']), button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])");
    firstFocusable?.focus();
    return () => returnFocusRef.current?.focus();
  }, [open]);

  if (!open) return null;

  // body에 바로 그린다: 사이드바(position: sticky)처럼 층을 따로 만드는 곳 안에서 열면, 뒤에 오는 본문 아이콘이 어두운 배경 위로 비쳐 보였다 (12/23)
  return createPortal(
    <div className="dialog-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div
        ref={dialogRef}
        className={size ? `dialog dialog--${size}` : "dialog"}
        role="dialog"
        aria-modal="true"
        aria-labelledby="dialog-title"
        aria-describedby={description ? "dialog-description" : undefined}
        onKeyDown={(event) => { if (event.key === "Escape") onClose(); }}
      >
        <div className="dialog__header">
          <div>
            <h2 id="dialog-title">{title}</h2>
            {description ? <p id="dialog-description">{description}</p> : null}
          </div>
          <button type="button" className="icon-button" aria-label="닫기" onClick={onClose}>×</button>
        </div>
        <div className="dialog__body">{children}</div>
      </div>
    </div>,
    document.body,
  );
}
