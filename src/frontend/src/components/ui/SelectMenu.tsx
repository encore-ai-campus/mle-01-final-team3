import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";

/** 펼친 목록 안에서는 "상태: 전체" → "전체"처럼 앞의 이름을 뗀다. 닫힌 버튼에는 그대로 둔다 (12/24) */
const listText = (text: string) => text.replace(/^[^:]+:\s*/, "");

export interface SelectMenuOption {
  value: string;
  label: string;
}

interface SelectMenuProps {
  /** 화면 읽기 프로그램이 읽는 이름 (예: "검토 단계") */
  label: string;
  value: string;
  options: SelectMenuOption[];
  onChange: (value: string) => void;
  /** field: 입력 양식용 (전체 폭·48px). 기본은 필터용 (12/24) */
  variant?: "filter" | "field";
  /** 값이 비었을 때 버튼에 흐리게 보이는 안내. 펼친 목록에는 넣지 않는다 */
  placeholder?: string;
  /** 바깥 <label htmlFor>가 가리킬 id (기본 목록에 붙는다) */
  id?: string;
  invalid?: boolean;
  describedBy?: string;
  required?: boolean;
}

/** 화면 디자인으로 뜨는 목록 상자 (12/24). 넓은 화면은 직접 그린 목록, 좁은 화면(휴대폰)은 기본 목록을 쓴다.
 *  기본 <select>는 CSS로 넓은 화면에서만 숨기므로, 휴대폰과 테스트에서는 그대로 쓸 수 있다 */
export function SelectMenu({ label, value, options, onChange, variant = "filter", placeholder, id, invalid, describedBy, required }: SelectMenuProps) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const listId = useId();
  const foundIndex = options.findIndex((option) => option.value === value);
  const selectedIndex = placeholder ? foundIndex : Math.max(0, foundIndex);
  const selected = selectedIndex >= 0 ? options[selectedIndex] : undefined;
  const buttonText = selected?.label ?? placeholder ?? "";

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => { if (!rootRef.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", close);
    listRef.current?.focus();
    return () => document.removeEventListener("mousedown", close);
  }, [open]);
  useEffect(() => {
    if (open) listRef.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView?.({ block: "nearest" });
  }, [open, active]);

  const show = () => { setActive(Math.max(0, selectedIndex)); setOpen(true); };
  const choose = (index: number) => {
    const option = options[index];
    setOpen(false);
    buttonRef.current?.focus();
    if (option && option.value !== value) onChange(option.value);
  };
  const onButtonKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") { event.preventDefault(); show(); }
  };
  const onListKey = (event: KeyboardEvent<HTMLUListElement>) => {
    if (event.key === "ArrowDown") { event.preventDefault(); setActive((index) => Math.min(options.length - 1, index + 1)); }
    else if (event.key === "ArrowUp") { event.preventDefault(); setActive((index) => Math.max(0, index - 1)); }
    else if (event.key === "Home") { event.preventDefault(); setActive(0); }
    else if (event.key === "End") { event.preventDefault(); setActive(options.length - 1); }
    else if (event.key === "Enter" || event.key === " ") { event.preventDefault(); choose(active); }
    else if (event.key === "Escape") { event.preventDefault(); setOpen(false); buttonRef.current?.focus(); }
    else if (event.key === "Tab") setOpen(false);
  };

  const classes = ["select-menu", `select-menu--${variant}`, value ? "select-menu--set" : "", !selected && placeholder ? "select-menu--placeholder" : "", invalid ? "select-menu--invalid" : ""].filter(Boolean).join(" ");
  return <div ref={rootRef} className={classes}>
    <select id={id} className="select-menu__native" aria-label={id ? undefined : label} value={value} onChange={(event) => onChange(event.target.value)}
      aria-invalid={invalid || undefined} aria-describedby={describedBy} aria-required={required || undefined}>
      {placeholder ? <option value="">{placeholder}</option> : null}
      {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
    </select>
    <button ref={buttonRef} type="button" className="select-menu__button" aria-label={`${label}: ${buttonText}`} aria-haspopup="listbox" aria-expanded={open} aria-controls={open ? listId : undefined}
      aria-invalid={invalid || undefined} aria-describedby={describedBy} onClick={() => (open ? setOpen(false) : show())} onKeyDown={onButtonKey}>
      <span>{buttonText}</span>
    </button>
    {open ? <ul ref={listRef} id={listId} className="select-menu__list" role="listbox" aria-label={label} tabIndex={-1} aria-activedescendant={`${listId}-${active}`} onKeyDown={onListKey}>
      {options.map((option, index) => <li key={option.value} id={`${listId}-${index}`} data-index={index} role="option" aria-selected={index === selectedIndex}
        className={index === active ? "is-active" : undefined} onMouseEnter={() => setActive(index)} onMouseDown={(event) => event.preventDefault()} onClick={() => choose(index)}>
        {listText(option.label)}
      </li>)}
    </ul> : null}
  </div>;
}
