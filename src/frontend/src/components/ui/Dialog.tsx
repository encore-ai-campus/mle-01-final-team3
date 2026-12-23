import { useLayoutEffect, useRef, type ReactNode } from "react";

interface DialogProps {
  open: boolean;
  title: string;
  description?: string;
  children: ReactNode;
  onClose: () => void;
  /** wide: 법령 원문처럼 넓은 팝업, side: 화면 오른쪽에서 열리는 창 */
  size?: "wide" | "side";
  /** 짧은 확인 창처럼 [취소] 버튼이 있으면 오른쪽 위 × 를 숨긴다 (Esc·바깥 클릭으로는 그대로 닫힘) */
  hideClose?: boolean;
}

export function Dialog({ open, title, description, children, onClose, size, hideClose = false }: DialogProps) {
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

  return (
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
          {hideClose ? null : <button type="button" className="icon-button" aria-label="닫기" onClick={onClose}>×</button>}
        </div>
        <div className="dialog__body">{children}</div>
      </div>
    </div>
  );
}
