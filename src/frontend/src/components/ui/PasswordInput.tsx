import { useState, type InputHTMLAttributes, type KeyboardEvent } from "react";
import { Icon } from "./Icon";

// 비밀번호 칸 + 눈 아이콘. 아이콘을 누르고 있는 동안만 글자가 보이고, 떼거나 밖으로 나가면 다시 가린다 (12/24).
// 키보드는 스페이스나 엔터를 누르고 있는 동안 보인다.
export function PasswordInput({ className, ...props }: Omit<InputHTMLAttributes<HTMLInputElement>, "type">) {
  const [shown, setShown] = useState(false);
  const hide = () => setShown(false);
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key !== " " && event.key !== "Enter") return;
    event.preventDefault(); // 엔터로 폼이 제출되지 않게
    setShown(true);
  };
  const onKeyUp = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === " " || event.key === "Enter") hide();
  };
  return (
    <span className={["password-input", className].filter(Boolean).join(" ")}>
      <input {...props} type={shown ? "text" : "password"} />
      <button
        type="button"
        className="password-input__toggle"
        aria-label="비밀번호 보기"
        aria-pressed={shown}
        title="누르고 있는 동안 보기"
        disabled={props.disabled}
        // 누를 때 입력칸 포커스가 버튼으로 옮겨 가지 않게 한다
        onPointerDown={(event) => { event.preventDefault(); setShown(true); }}
        onPointerUp={hide}
        onPointerLeave={hide}
        onPointerCancel={hide}
        onKeyDown={onKeyDown}
        onKeyUp={onKeyUp}
        onBlur={hide}
        onContextMenu={(event) => event.preventDefault()}
      >
        <Icon name={shown ? "eyeOff" : "eye"} size={18} />
      </button>
    </span>
  );
}
