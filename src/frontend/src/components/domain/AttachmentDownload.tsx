import { useState } from "react";

export function AttachmentDownload({ name, href, download }: { name: string; href?: string; download?: () => Promise<Blob> }) {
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
      link.download = name;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 0);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "첨부 파일을 저장하지 못했습니다.");
    } finally {
      setPending(false);
    }
  };

  return <>
    {download ? <button className="button button--ghost" type="button" disabled={pending} onClick={() => { void save(); }}>{name}</button> : href ? <a href={href}>{name}</a> : name}
    {error ? <span className="inline-error" role="alert">{error}</span> : null}
  </>;
}
