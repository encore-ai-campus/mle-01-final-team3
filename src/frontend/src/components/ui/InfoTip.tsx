import { useId } from "react";
import { Icon } from "./Icon";

/** 제목 옆 ⓘ: 마우스를 올리거나 키보드로 가면 설명이 뜬다. 설명은 aria-describedby로만 이어서 제목 이름은 그대로 둔다 */
export function InfoTip({ text }: { text: string }) {
  const id = useId();
  return <span className="info-tip" tabIndex={0} aria-describedby={id} data-tip={text}>
    <Icon name="info" size={14} />
    <span id={id} hidden>{text}</span>
  </span>;
}
