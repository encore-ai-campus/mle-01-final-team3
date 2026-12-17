/** "법무 검토 필요" 표시: 작은 노란 아이콘과 글자. iconOnly면 아이콘만 두고 뜻은 마우스를 올리거나 화면 낭독기로 알 수 있다 */
export function LegalCheckMark({ iconOnly = false }: { iconOnly?: boolean }) {
  const icon = <svg viewBox="0 0 24 24" width={iconOnly ? 16 : 14} height={iconOnly ? 16 : 14} aria-hidden="true"><circle cx="12" cy="12" r="11" fill="#F2A900" /><path d="M12 6.5V13M12 17v.1" fill="none" stroke="#1A2233" strokeWidth="2.6" strokeLinecap="round" /></svg>;
  if (iconOnly) return <span className="legal-check-mark" role="img" aria-label="법무 검토 필요" title="법무 검토 필요">{icon}</span>;
  return <span className="legal-check-mark">{icon}법무 검토 필요</span>;
}
