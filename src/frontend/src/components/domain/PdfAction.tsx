import { useState } from "react";
import { Button } from "../ui/Button";
import { Icon } from "../ui/Icon";

export function PdfAction({ pdfUrl, download, filename = "review-report.pdf" }: { pdfUrl: string | null; download?: () => Promise<Blob>; filename?: string }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    if (!download) return;
    setPending(true);
    setError(null);
    try {
      const blob = await download();
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 0);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "PDF를 저장하지 못했습니다.");
    } finally {
      setPending(false);
    }
  };

  if (download) return <span><Button variant="secondary" className="pdf-button" disabled={pending} onClick={() => { void save(); }}><Icon name="pdf" color="#C0392B" />{pending ? "PDF 저장 중" : "PDF 저장"}</Button>{error ? <span className="inline-error" role="alert">{error}</span> : null}</span>;
  return pdfUrl ? <a className="button button--secondary pdf-button" href={pdfUrl} target="_blank" rel="noreferrer"><Icon name="pdf" color="#C0392B" />PDF 저장</a> : <Button variant="secondary" disabled title="검증된 PDF 기능이 연결되지 않았습니다.">PDF 저장 불가</Button>;
}
