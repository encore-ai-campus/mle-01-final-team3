/** 글에서 marks에 든 표현에 밑줄을 긋는다 */
export function MarkedText({ text, marks }: { text: string; marks: string[] }) {
  const words = [...new Set(marks.filter(Boolean))].sort((a, b) => b.length - a.length).map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!words.length) return <>{text}</>;
  return <>{text.split(new RegExp(`(${words.join("|")})`)).map((part, index) => index % 2 ? <mark key={index} className="rule-mark">{part}</mark> : part)}</>;
}
