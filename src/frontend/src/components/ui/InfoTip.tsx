import { useId } from "react";
import { Icon, type IconName } from "./Icon";

/** 제목 옆 ⓘ: 마우스를 올리거나 키보드로 가면 설명이 뜬다. 설명은 aria-describedby로만 이어서 제목 이름은 그대로 둔다 */
export function InfoTip({ text, icon = "info", side = "below", label }: { text: string; icon?: IconName; /** 표 안처럼 아래가 잘리는 곳은 right */ side?: "below" | "right"; /** 아이콘만으로 뜻을 알리는 곳에서 화면 읽기용 이름 */ label?: string }) {
  const id = useId();
  return <span className={`info-tip${side === "right" ? " info-tip--right" : ""}${icon !== "info" ? " info-tip--mark" : ""}`} tabIndex={0} aria-describedby={id} data-tip={text} {...(label ? { role: "img", "aria-label": label } : {})}>
    <Icon name={icon} size={14} />
    <span id={id} hidden>{text}</span>
  </span>;
}
